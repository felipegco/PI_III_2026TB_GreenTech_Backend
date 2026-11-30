"""ColheitaService: ordem de colheita com colheitas parciais, conversão para a embalagem de venda, entrada no
estoque do produto e perda calculada no encerramento (esperado pela ficha menos a soma colhida)."""
from decimal import ROUND_FLOOR, Decimal

from django.db import transaction
from django.db.models import Sum
from django.utils import timezone

from auditoria import services as auditoria
from estoque import services as produto_estoque
from funcionarios.models import Funcionario
from GrennTech_backend.regras import RegraDeNegocio
from insumo.services import decimal, formatar
from lotePlantio.models import STATUS_EM_CULTIVO, LotePlantio
from .models import Colheita, OrdemColheita

Status = OrdemColheita.Status
TRES_CASAS = Decimal('0.001')


@transaction.atomic
def abrir_ordem(lote: LotePlantio, *, usuario, data_prevista=None) -> OrdemColheita:
    """Abre a ordem do lote (ou devolve a que já está aberta: nunca duas pendentes)."""
    lote = LotePlantio.objects.select_for_update().get(pk=lote.pk)
    aberta = lote.ordens_colheita.filter(status=Status.PENDENTE).first()
    if aberta:
        return aberta
    if lote.status not in STATUS_EM_CULTIVO:
        raise RegraDeNegocio(f'O lote {lote.codigo} não está em cultivo ({lote.get_status_display()}).')
    ordem = OrdemColheita.objects.create(lote=lote, data_prevista=data_prevista or lote.data_prevista_colheita)
    auditoria.registrar(auditoria.Tipo.COLHEITA, usuario, ordem,
                        f'Abriu a ordem de colheita do lote {lote.codigo} para {ordem.data_prevista:%d/%m/%Y}',
                        detalhes={'lote': lote.codigo, 'acao': 'abriu'})
    return ordem


def colhido_na_ordem(ordem: OrdemColheita) -> Decimal:
    return ordem.colheitas.aggregate(total=Sum('quantidade_colhida'))['total'] or Decimal(0)


def por_embalagem(unidade_venda) -> Decimal:
    return decimal(unidade_venda.quantidade_base, 'quantidade por embalagem')


def converter(unidade_venda, *, quantidade_base=None, quantidade_unidades=None) -> tuple[Decimal, Decimal | None]:
    """(quantidade na unidade base, quantidade de embalagens). Informe um dos dois; o outro é calculado."""
    if quantidade_unidades is not None:
        if unidade_venda is None:
            raise RegraDeNegocio('Escolha a embalagem para informar a colheita em unidades comerciais.')
        unidades = decimal(quantidade_unidades)
        return (unidades * por_embalagem(unidade_venda)).quantize(TRES_CASAS), unidades
    if quantidade_base is None:
        raise RegraDeNegocio('Informe quanto foi colhido.')
    base = decimal(quantidade_base)
    if unidade_venda is None:
        return base, None
    return base, (base / por_embalagem(unidade_venda)).quantize(TRES_CASAS)


@transaction.atomic
def registrar_colheita(ordem: OrdemColheita, *, usuario, quantidade_colhida=None, unidade_venda=None,
                       quantidade_unidades=None, data=None, observacao='', encerrar=False) -> Colheita:
    ordem = OrdemColheita.objects.select_for_update().select_related('lote__cultura_id').get(pk=ordem.pk)
    if ordem.status != Status.PENDENTE:
        raise RegraDeNegocio(f'A ordem de colheita está {ordem.get_status_display().lower()}.')
    lote = ordem.lote
    if unidade_venda is not None and unidade_venda.cultura_id != lote.cultura_id_id:
        raise RegraDeNegocio(f'A embalagem "{unidade_venda.nome}" não é de {lote.cultura_id}.')
    base, unidades = converter(unidade_venda, quantidade_base=quantidade_colhida, quantidade_unidades=quantidade_unidades)
    if base <= 0:
        raise RegraDeNegocio('A quantidade colhida deve ser maior que zero.')
    data = data or timezone.localdate()
    if data < lote.data_plantio or data > timezone.localdate():
        raise RegraDeNegocio('A data da colheita precisa estar entre o plantio e hoje.')

    colheita = Colheita.objects.create(
        ordem=ordem, lote_id=lote, funcionario_id=Funcionario.do_usuario(usuario) if usuario else None,
        data_colheita=data, quantidade_colhida=base, unidade_venda=unidade_venda, quantidade_unidades=unidades,
        observacao=observacao or '',
    )
    # Estoque do produto: embalagens inteiras na embalagem escolhida; o que sobra entra a granel
    cultura = lote.cultura_id
    a_granel = base
    if unidade_venda is not None:
        inteiras = unidades.to_integral_value(ROUND_FLOOR)
        if inteiras > 0:
            produto_estoque.entrada_da_colheita(cultura, inteiras, colheita=colheita, usuario=usuario,
                                                unidade_venda=unidade_venda)
        a_granel = base - inteiras * por_embalagem(unidade_venda)
    if a_granel > 0:
        produto_estoque.entrada_da_colheita(cultura, a_granel, colheita=colheita, usuario=usuario)

    unidade = lote.get_unidade_producao_display().lower()
    embalagem = f' ({formatar(unidades)} × {unidade_venda.nome})' if unidade_venda else ''
    auditoria.registrar(auditoria.Tipo.COLHEITA, usuario, colheita,
                        f'Colheu {formatar(base)} ({unidade}){embalagem} do lote {lote.codigo}',
                        detalhes={'ordem_id': ordem.pk, 'lote': lote.codigo, 'quantidade': base,
                                  'unidade_venda': unidade_venda.nome if unidade_venda else None,
                                  'quantidade_unidades': unidades})
    if encerrar:
        encerrar_ordem(ordem, usuario=usuario)
    return colheita


@transaction.atomic
def encerrar_ordem(ordem: OrdemColheita, *, usuario, observacao='') -> OrdemColheita:
    """Fecha a ordem: perda = esperado pela ficha − soma colhida (inclui as perdas do cultivo). Lote colhido."""
    ordem = OrdemColheita.objects.select_for_update().select_related('lote').get(pk=ordem.pk)
    if ordem.status != Status.PENDENTE:
        raise RegraDeNegocio(f'A ordem de colheita já está {ordem.get_status_display().lower()}.')
    colhido = colhido_na_ordem(ordem)
    if colhido <= 0:
        raise RegraDeNegocio('Registre ao menos uma colheita antes de encerrar (ou cancele a ordem).')
    lote = LotePlantio.objects.select_for_update().get(pk=ordem.lote_id)
    esperado = lote.expectativa_producao
    perda = max(esperado - colhido, Decimal(0))
    ordem.esperado, ordem.colhido, ordem.perda = esperado, colhido, perda
    ordem.perda_pct = (perda * 100 / esperado).quantize(Decimal('0.01')) if esperado else Decimal(0)
    ordem.status, ordem.encerrada_em = Status.REALIZADA, timezone.now()
    if observacao:
        ordem.observacao = observacao
    ordem.save()
    lote.status = LotePlantio.StatusPlantio.COLHIDO
    lote.save(update_fields=['status'])
    unidade = lote.get_unidade_producao_display().lower()
    auditoria.registrar(
        auditoria.Tipo.COLHEITA, usuario, ordem,
        f'Encerrou a colheita do lote {lote.codigo}: {formatar(colhido)} de {formatar(esperado)} ({unidade}) '
        f'esperados, perda de {formatar(ordem.perda_pct)}%',
        detalhes={'lote': lote.codigo, 'esperado': esperado, 'colhido': colhido, 'perda': perda,
                  'perda_pct': ordem.perda_pct, 'perda_no_cultivo': lote.perda_acumulada, 'acao': 'encerrou'},
    )
    return ordem


@transaction.atomic
def cancelar_ordem(ordem: OrdemColheita, *, usuario, motivo='') -> OrdemColheita:
    ordem = OrdemColheita.objects.select_for_update().get(pk=ordem.pk)
    if ordem.status != Status.PENDENTE:
        raise RegraDeNegocio(f'A ordem de colheita já está {ordem.get_status_display().lower()}.')
    if ordem.colheitas.exists():
        raise RegraDeNegocio('A ordem já tem colheitas registradas: encerre em vez de cancelar.')
    ordem.status, ordem.encerrada_em, ordem.observacao = Status.CANCELADA, timezone.now(), motivo or ''
    ordem.save()
    auditoria.registrar(auditoria.Tipo.COLHEITA, usuario, ordem,
                        f'Cancelou a ordem de colheita do lote {ordem.lote.codigo}' + (f': {motivo}' if motivo else ''),
                        detalhes={'acao': 'cancelou'})
    return ordem
