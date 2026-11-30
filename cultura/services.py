"""Regras da ficha técnica: gravar a cultura com os insumos padrão e estimar o consumo de uma área."""
from decimal import ROUND_FLOOR, Decimal

from django.db import transaction

from GrennTech_backend.regras import RegraDeNegocio
from insumo import services as estoque
from .models import Cultura, CulturaInsumoPadrao

TRES_CASAS = Decimal('0.001')


@transaction.atomic
def salvar_ficha(dados: dict, insumos_padrao: list | None, instancia: Cultura | None = None) -> Cultura:
    """Cria ou edita a cultura e substitui a lista de insumos padrão (None mantém a lista atual)."""
    cultura = instancia or Cultura()
    for campo, valor in dados.items():
        setattr(cultura, campo, valor)
    cultura.full_clean()
    cultura.save()
    if insumos_padrao is not None:
        cultura.insumos_padrao.all().delete()
        for item in insumos_padrao:
            padrao = CulturaInsumoPadrao(cultura=cultura, **item)
            padrao.full_clean()
            padrao.save()
    return cultura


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
