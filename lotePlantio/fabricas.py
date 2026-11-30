"""Lotes prontos para testes: mesma estimativa do LoteService, sem baixar insumos nem auditar."""
from datetime import date, timedelta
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


def colheita_encerrada(cultura, mesa, data_plantio, colhido, *, area_m2='1', atraso=0, janela=0):
    """Lote já colhido com a ordem realizada, como no histórico: colhido em uma ou duas datas."""
    from colheita.models import Colheita, OrdemColheita  # colheita importa lotePlantio

    lote = lote_de_teste(cultura, mesa, area_m2=area_m2, data_plantio=data_plantio,
                         status=LotePlantio.StatusPlantio.COLHIDO)
    colhido = Decimal(str(colhido))
    primeira = lote.data_prevista_colheita + timedelta(days=atraso)
    ordem = OrdemColheita.objects.create(lote=lote, data_prevista=lote.data_prevista_colheita, status='REALIZADA',
                                         esperado=lote.expectativa_producao, colhido=colhido,
                                         perda=lote.expectativa_producao - colhido)
    datas = [primeira] if not janela else [primeira, primeira + timedelta(days=janela)]
    for dia in datas:
        Colheita.objects.create(ordem=ordem, lote_id=lote, data_colheita=dia, quantidade_colhida=colhido / len(datas))
    return lote
