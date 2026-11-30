"""Regras da ficha técnica: gravar a cultura com os insumos padrão e estimar o consumo de uma área."""
from decimal import ROUND_FLOOR, Decimal

from django.db import transaction

from GrennTech_backend.regras import RegraDeNegocio
from insumo import services as estoque
from .models import Cultura, CulturaInsumoPadrao, UnidadeVenda

TRES_CASAS = Decimal('0.001')


@transaction.atomic
def salvar_ficha(dados: dict, insumos_padrao: list | None, instancia: Cultura | None = None,
                 unidades_venda: list | None = None) -> Cultura:
    """Cria ou edita a cultura e substitui as listas de insumos padrão e de embalagens de venda
    (None mantém a lista atual)."""
    cultura = instancia or Cultura()
    for campo, valor in dados.items():
        setattr(cultura, campo, valor)
    cultura.full_clean()
    cultura.save()
    if insumos_padrao is not None:
        salvar_insumos_padrao(cultura, insumos_padrao)
    if unidades_venda is not None:
        salvar_unidades_venda(cultura, unidades_venda)
    return cultura


def salvar_insumos_padrao(cultura: Cultura, itens: list[dict]):
    """Atualiza cada item no lugar (a chave é insumo + fase, única na ficha). Item que saiu da lista e já
    foi aplicado no manejo fica desativado: o histórico das aplicações aponta para ele."""
    existentes = {(p.insumo_id, p.fase): p for p in cultura.insumos_padrao.all()}
    mantidos = set()
    for item in itens:
        padrao = existentes.get((item['insumo'].pk, item['fase'])) or CulturaInsumoPadrao(cultura=cultura)
        for campo, valor in item.items():
            setattr(padrao, campo, valor)
        padrao.ativo = item.get('ativo', True)
        padrao.full_clean()
        padrao.save()
        mantidos.add(padrao.pk)
    for padrao in existentes.values():
        if padrao.pk in mantidos:
            continue
        if padrao.execucoes.exists():
            CulturaInsumoPadrao.objects.filter(pk=padrao.pk).update(ativo=False)
        else:
            padrao.delete()


def salvar_unidades_venda(cultura: Cultura, itens: list[dict]):
    """Atualiza pelo id, cria as novas e tira as que saíram da lista. Embalagem já usada em colheita ou
    estoque não some do histórico: fica desativada."""
    if sum(1 for item in itens if item.get('padrao')) > 1:
        raise RegraDeNegocio('Marque só uma embalagem como padrão.')
    existentes = {u.pk: u for u in cultura.unidades_venda.all()}
    mantidas = set()
    # Padrão desmarcado primeiro: a regra "uma padrão por cultura" vale a cada gravação
    cultura.unidades_venda.update(padrao=False)
    for item in itens:
        unidade = existentes.get(item.get('id')) or UnidadeVenda(cultura=cultura)
        for campo in ('nome', 'quantidade_base', 'padrao'):
            setattr(unidade, campo, item.get(campo, getattr(unidade, campo)))
        unidade.ativa = True
        unidade.full_clean()
        unidade.save()
        mantidas.add(unidade.pk)
    for pk, unidade in existentes.items():
        if pk in mantidas:
            continue
        if unidade.colheita_set.exists() or unidade.produtoestoque_set.exists():
            UnidadeVenda.objects.filter(pk=pk).update(ativa=False, padrao=False)
        else:
            unidade.delete()


def aplicacoes_no_ciclo(cultura: Cultura, padrao: CulturaInsumoPadrao) -> int:
    """Plantio: uma vez. Manejo: a cada `periodicidade_dias`, sem contar o dia da colheita."""
    if padrao.fase == CulturaInsumoPadrao.Fase.PLANTIO:
        return 1
    return (cultura.tempo_medio_colheita - 1) // padrao.periodicidade_dias


def plantas_estimadas(cultura: Cultura, area_m2: Decimal) -> int:
    return int((area_m2 * cultura.plantas_por_m2).to_integral_value(ROUND_FLOOR))


def consumo_estimado(cultura: Cultura, area_m2) -> dict:
    """Para uma área: plantas, produção esperada e o que cada insumo padrão vai consumir no ciclo."""
    area_m2 = estoque.decimal(area_m2, 'área')
    if area_m2 <= 0:
        raise RegraDeNegocio('Informe uma área maior que zero.')

    itens, necessidades = [], []
    for padrao in cultura.insumos_padrao.filter(ativo=True).select_related('insumo'):
        por_aplicacao = (padrao.quantidade_por_m2 * area_m2).quantize(TRES_CASAS)
        aplicacoes = aplicacoes_no_ciclo(cultura, padrao)
        total = por_aplicacao * aplicacoes
        necessidades.append((padrao.insumo, total))
        itens.append({
            'insumo_id': padrao.insumo_id, 'insumo': padrao.insumo.nome, 'unidade': padrao.insumo.unidade,
            'mistura': padrao.insumo.eh_mistura, 'fase': padrao.fase, 'periodicidade_dias': padrao.periodicidade_dias,
            'quantidade_por_m2': padrao.quantidade_por_m2, 'por_aplicacao': por_aplicacao,
            'aplicacoes_no_ciclo': aplicacoes, 'total_no_ciclo': total,
        })
    return {
        'cultura_id': cultura.pk,
        'area_m2': area_m2,
        'plantas_estimadas': plantas_estimadas(cultura, area_m2),
        'producao_esperada_kg': (area_m2 * cultura.produtividade_media_kg_m2).quantize(TRES_CASAS),
        'itens': itens,
        # Compara com o saldo de hoje (misturas pelos componentes)
        'faltantes': estoque.faltantes(necessidades),
    }
