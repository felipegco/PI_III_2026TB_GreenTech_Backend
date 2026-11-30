from django.db import transaction
from django.utils.dateparse import parse_date
from rest_framework import mixins, status, viewsets
from rest_framework.decorators import action
from rest_framework.response import Response
from rest_framework.views import APIView

from auditoria.mixins import AuditoriaCadastroMixin
from funcionarios.permissoes import eh_gestor
from GrennTech_backend.regras import RegraDeNegocio
from . import services as estoque
from .models import Insumo, MovimentacaoInsumo
from .previsao import previsoes
from .serializers import InsumoSerializer, MovimentacaoInsumoSerializer, PrevisaoEstoqueSerializer

Tipo = MovimentacaoInsumo.Tipo


class PrevisaoEstoqueView(APIView):
    """
    GET /api/estoque/previsao-prophet/ — quando cada insumo deve acabar, mais críticos primeiro.
    ?recalcular=1 força um novo ajuste; ?limite=N devolve só os N mais críticos.
    """

    def get(self, request):
        recalcular = request.query_params.get('recalcular') in ('1', 'true')
        limite = request.query_params.get('limite')
        if limite is not None and (not limite.isdigit() or int(limite) < 1):
            return Response({'error': 'limite deve ser um número inteiro positivo.'},
                            status=status.HTTP_400_BAD_REQUEST)
        resultado = previsoes(recalcular=recalcular)
        if limite:
            resultado = resultado[:int(limite)]
        return Response(PrevisaoEstoqueSerializer(resultado, many=True).data)


class InsumoViewSet(AuditoriaCadastroMixin, viewsets.ModelViewSet):
    queryset = Insumo.objects.all().order_by('nome')
    serializer_class = InsumoSerializer

    def get_queryset(self):
        return Insumo.objects.prefetch_related('componentes__componente').order_by('nome')

    @transaction.atomic
    def perform_create(self, serializer):
        saldo_inicial = serializer.validated_data.pop('saldo_inicial', None)
        super().perform_create(serializer)
        if saldo_inicial:
            estoque.registrar_entrada(serializer.instance, saldo_inicial, usuario=self.request.user,
                                      motivo='Saldo inicial do cadastro')

    def perform_update(self, serializer):
        serializer.validated_data.pop('saldo_inicial', None)
        super().perform_update(serializer)

    def destroy(self, request, *args, **kwargs):
        if not eh_gestor(request.user):
            raise RegraDeNegocio('Apenas gerentes e administradores podem excluir insumos.', status.HTTP_403_FORBIDDEN)
        insumo = self.get_object()
        if insumo.movimentacoes.exists():
            raise RegraDeNegocio(f'"{insumo.nome}" já tem movimentações no histórico e não pode ser excluído.')
        return super().destroy(request, *args, **kwargs)


class MovimentacaoInsumoViewSet(mixins.CreateModelMixin, viewsets.ReadOnlyModelViewSet):
    """
    Histórico imutável. GET com ?insumo=&tipo=A,B&funcionario=&inicio=AAAA-MM-DD&fim=AAAA-MM-DD.
    POST lança entrada, saída, perda ou ajuste manual; POST {id}/estornar/ desfaz um lançamento.
    """
    queryset = MovimentacaoInsumo.objects.all()
    serializer_class = MovimentacaoInsumoSerializer
    # Sem cargo de gestor, o funcionário só lança o que consumiu ou perdeu
    TIPOS_DE_QUALQUER_UM = (Tipo.SAIDA_MANUAL, Tipo.PERDA)

    def get_queryset(self):
        filtros = self.request.query_params
        queryset = MovimentacaoInsumo.objects.select_related('insumo_id', 'funcionario_id', 'estornada_por')
        if filtros.get('insumo'):
            queryset = queryset.filter(insumo_id=filtros['insumo'])
        if filtros.get('tipo'):
            queryset = queryset.filter(tipo_movimentacao__in=filtros['tipo'].split(','))
        if filtros.get('funcionario'):
            queryset = queryset.filter(funcionario_id=filtros['funcionario'])
        if parse_date(filtros.get('inicio') or ''):
            queryset = queryset.filter(data_movimentacao__date__gte=filtros['inicio'])
        if parse_date(filtros.get('fim') or ''):
            queryset = queryset.filter(data_movimentacao__date__lte=filtros['fim'])
        return queryset

    def create(self, request, *args, **kwargs):
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        dados = serializer.validated_data
        tipo = dados['tipo_movimentacao']
        if tipo not in self.TIPOS_DE_QUALQUER_UM and not eh_gestor(request.user):
            raise RegraDeNegocio('Apenas gerentes e administradores lançam entradas e ajustes. '
                                 'Os demais usuários registram saídas e perdas.', status.HTTP_403_FORBIDDEN)

        comum = dict(usuario=request.user, motivo=dados.get('motivo') or '')
        if tipo == Tipo.AJUSTE:
            movimento = estoque.ajustar(dados['insumo_id'], dados['quantidade'], **comum,
                                        observacoes=dados.get('observacoes'))
        elif tipo in estoque.ENTRADAS:
            movimento = estoque.registrar_entrada(dados['insumo_id'], dados['quantidade'], tipo=tipo, **comum,
                                                  observacoes=dados.get('observacoes'))
        else:
            movimento = estoque.registrar_saida(dados['insumo_id'], dados['quantidade'], tipo=tipo, **comum,
                                                observacoes=dados.get('observacoes'))
        # Saída de mistura vira uma movimentação por componente
        muitos = isinstance(movimento, list)
        return Response(self.get_serializer(movimento, many=muitos).data, status=status.HTTP_201_CREATED)

    @action(detail=True, methods=['post'])
    def estornar(self, request, pk=None):
        if not eh_gestor(request.user):
            raise RegraDeNegocio('Apenas gerentes e administradores estornam movimentações.',
                                 status.HTTP_403_FORBIDDEN)
        estorno = estoque.estornar(self.get_object(), usuario=request.user, motivo=request.data.get('motivo', ''))
        return Response(self.get_serializer(estorno).data, status=status.HTTP_201_CREATED)
