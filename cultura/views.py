from decimal import Decimal, InvalidOperation

from rest_framework import status, viewsets
from rest_framework.decorators import action
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response

from auditoria.mixins import AuditoriaCadastroMixin
from funcionarios.permissoes import GestorEscreveTodosLeem
from GrennTech_backend.regras import RegraDeNegocio
from . import services
from .models import Cultura
from .serializers import CulturaSerializer

ORDENACOES = {'nome': 'nome_cultura', '-nome': '-nome_cultura', 'ciclo': 'tempo_medio_colheita',
              '-ciclo': '-tempo_medio_colheita'}


def _numero(params, nome):
    valor = params.get(nome)
    if valor in (None, ''):
        return None
    try:
        return Decimal(valor.replace(',', '.'))
    except InvalidOperation:
        raise RegraDeNegocio(f'Filtro {nome} precisa ser um número.')


class CulturaViewSet(AuditoriaCadastroMixin, viewsets.ModelViewSet):
    """
    Catálogo. Filtros: ?busca=nome &categoria= &tolera_temp_acima_de=28 (máxima >= 28)
    &tolera_umidade_acima_de=70 (umidade máxima >= 70) &ordering=nome|-nome|ciclo|-ciclo
    """
    serializer_class = CulturaSerializer
    permission_classes = [IsAuthenticated, GestorEscreveTodosLeem]

    def get_queryset(self):
        params = self.request.query_params
        queryset = Cultura.objects.prefetch_related('insumos_padrao__insumo', 'unidades_venda')
        if params.get('busca'):
            queryset = queryset.filter(nome_cultura__icontains=params['busca'])
        if params.get('categoria'):
            queryset = queryset.filter(categoria=params['categoria'])
        temperatura = _numero(params, 'tolera_temp_acima_de')
        if temperatura is not None:
            queryset = queryset.filter(temperatura_maxima__gte=temperatura)
        umidade = _numero(params, 'tolera_umidade_acima_de')
        if umidade is not None:
            queryset = queryset.filter(umidade_maxima__gte=umidade)
        return queryset.order_by(ORDENACOES.get(params.get('ordering'), 'nome_cultura'))

    @action(detail=False)
    def aproveitamento(self, request):
        """GET /api/cultura/aproveitamento/ — por cultura com colheitas encerradas: quanto entrega do esperado
        pela ficha (média das últimas 10) e quanto a ficha prevê (100% − perda padrão), para comparar."""
        from lotePlantio.previsao import aproveitamento_por_cultura  # lotePlantio importa cultura

        reais = aproveitamento_por_cultura()
        culturas = Cultura.objects.filter(pk__in=reais).order_by('nome_cultura')
        return Response([{'cultura_id': c.pk, 'cultura_nome': c.nome_cultura, **reais[c.pk],
                          'esperado_pela_ficha': round(1 - float(c.fator_perda_padrao_pct) / 100, 4)}
                         for c in culturas])

    @action(detail=True, url_path='consumo-estimado')
    def consumo_estimado(self, request, pk=None):
        """GET /api/cultura/{id}/consumo-estimado/?area_m2=100"""
        return Response(services.consumo_estimado(self.get_object(), request.query_params.get('area_m2')))

    def destroy(self, request, *args, **kwargs):
        cultura = self.get_object()
        total = cultura.lotes_plantio.count()
        if total:
            return Response(
                {"error": f'"{cultura}" tem {total} lote(s) registrados. Excluir apagaria colheitas e '
                          f'movimentações do histórico; edite a cultura em vez de excluir.'},
                status=status.HTTP_400_BAD_REQUEST,
            )
        return super().destroy(request, *args, **kwargs)
