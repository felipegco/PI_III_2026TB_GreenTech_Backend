from django.utils.dateparse import parse_date
from rest_framework import mixins, status, viewsets
from rest_framework.decorators import action
from rest_framework.response import Response

from . import services
from .models import Colheita, OrdemColheita
from .serializers import ColheitaSerializer, OrdemColheitaSerializer, RegistrarColheitaSerializer

ORDENACOES = {'prevista': 'data_prevista', '-prevista': '-data_prevista', 'encerrada': 'encerrada_em',
              '-encerrada': '-encerrada_em'}


def filtrar_periodo(queryset, params, campo):
    if parse_date(params.get('inicio') or ''):
        queryset = queryset.filter(**{f'{campo}__gte': params['inicio']})
    if parse_date(params.get('fim') or ''):
        queryset = queryset.filter(**{f'{campo}__lte': params['fim']})
    return queryset


class OrdemColheitaViewSet(mixins.CreateModelMixin, viewsets.ReadOnlyModelViewSet):
    """
    Ordens de colheita. ?status=PENDENTE,REALIZADA &cultura= &lote= &inicio= &fim= (data prevista)
    &ordering=prevista|-prevista|encerrada|-encerrada. POST {lote, data_prevista?} abre a ordem;
    POST {id}/encerrar/ calcula a perda e fecha o lote; POST {id}/cancelar/ só sem colheitas.
    """
    serializer_class = OrdemColheitaSerializer
    queryset = OrdemColheita.objects.all()

    def get_queryset(self):
        p = self.request.query_params
        queryset = OrdemColheita.objects.select_related('lote__cultura_id', 'lote__mesa_id__estufa').prefetch_related(
            'colheitas__unidade_venda', 'colheitas__funcionario_id', 'colheitas__lote_id__cultura_id',
            'colheitas__lote_id__mesa_id')
        if p.get('status'):
            queryset = queryset.filter(status__in=p['status'].split(','))
        if p.get('cultura'):
            queryset = queryset.filter(lote__cultura_id=p['cultura'])
        if p.get('lote'):
            queryset = queryset.filter(lote=p['lote'])
        queryset = filtrar_periodo(queryset, p, 'data_prevista')
        return queryset.order_by(ORDENACOES.get(p.get('ordering'), 'data_prevista'), 'id')

    def create(self, request, *args, **kwargs):
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        ordem = services.abrir_ordem(serializer.validated_data['lote'], usuario=request.user,
                                     data_prevista=serializer.validated_data.get('data_prevista'))
        return Response(self.get_serializer(ordem).data, status=status.HTTP_201_CREATED)

    @action(detail=True, methods=['post'])
    def encerrar(self, request, pk=None):
        ordem = services.encerrar_ordem(self.get_object(), usuario=request.user,
                                        observacao=request.data.get('observacao', ''))
        return Response(self.get_serializer(self.get_queryset().get(pk=ordem.pk)).data)

    @action(detail=True, methods=['post'])
    def cancelar(self, request, pk=None):
        ordem = services.cancelar_ordem(self.get_object(), usuario=request.user, motivo=request.data.get('motivo', ''))
        return Response(self.get_serializer(self.get_queryset().get(pk=ordem.pk)).data)


class ColheitaViewSet(mixins.CreateModelMixin, viewsets.ReadOnlyModelViewSet):
    """Lançamentos de colheita (?lote=&cultura=&ordem=&inicio=&fim=). Sem edição nem exclusão."""
    serializer_class = ColheitaSerializer
    queryset = Colheita.objects.all()

    def get_queryset(self):
        p = self.request.query_params
        queryset = Colheita.objects.select_related('lote_id__cultura_id', 'lote_id__mesa_id', 'funcionario_id',
                                                   'unidade_venda')
        for parametro, campo in (('lote', 'lote_id'), ('cultura', 'lote_id__cultura_id'), ('ordem', 'ordem')):
            if p.get(parametro):
                queryset = queryset.filter(**{campo: p[parametro]})
        return filtrar_periodo(queryset, p, 'data_colheita')

    def create(self, request, *args, **kwargs):
        entrada = RegistrarColheitaSerializer(data=request.data)
        entrada.is_valid(raise_exception=True)
        d = entrada.validated_data
        ordem = d.get('ordem') or services.abrir_ordem(d['lote_id'], usuario=request.user)
        colheita = services.registrar_colheita(
            ordem, usuario=request.user, quantidade_colhida=d.get('quantidade_colhida'),
            unidade_venda=d.get('unidade_venda'), quantidade_unidades=d.get('quantidade_unidades'),
            data=d.get('data_colheita'), observacao=d.get('observacao', ''), encerrar=d['encerrar'],
        )
        return Response(self.get_serializer(colheita).data, status=status.HTTP_201_CREATED)
