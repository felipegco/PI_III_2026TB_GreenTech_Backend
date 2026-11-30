"""Lotes prontos para testes: mesma estimativa do LoteService, sem baixar insumos nem auditar."""
from datetime import date
from decimal import Decimal

from . import services
from .models import LotePlantio


def lote_de_teste(cultura, mesa, *, area_m2='1', data_plantio=None, status=LotePlantio.StatusPlantio.ATIVO):
    data_plantio = data_plantio or date.today()
    area_m2 = Decimal(str(area_m2))
    estimativa = services.estimar(cultura, area_m2, data_plantio)
    return LotePlantio.objects.create(
        codigo=services.gerar_codigo(cultura, data_plantio), cultura_id=cultura, mesa_id=mesa, area_m2=area_m2,
        data_plantio=data_plantio, data_prevista_colheita=estimativa.data_prevista,
        quantidade_plantas_estimada=estimativa.plantas, expectativa_producao=estimativa.expectativa,
        unidade_producao=estimativa.unidade, status=status,
    )
