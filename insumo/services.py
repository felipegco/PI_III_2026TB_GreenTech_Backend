"""EstoqueService: o único caminho que altera o saldo de um insumo.

Cada chamada trava a linha do insumo (select_for_update), grava a movimentação com o saldo
resultante e registra a auditoria, tudo na mesma transação. Saldo negativo é bloqueado.
"""
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation

from django.db import transaction

from auditoria import services as auditoria
from funcionarios.models import Funcionario
from GrennTech_backend.regras import RegraDeNegocio
from .models import Insumo, MovimentacaoInsumo

Tipo = MovimentacaoInsumo.Tipo

ENTRADAS = (Tipo.ENTRADA_NOTA, Tipo.ENTRADA_MANUAL)
SAIDAS = (Tipo.SAIDA_PLANTIO, Tipo.SAIDA_MANUTENCAO, Tipo.SAIDA_MANUAL, Tipo.PERDA)
# Saídas que o sistema faz sozinho (consumo de verdade, usado também pela previsão de estoque)
CONSUMO = (Tipo.SAIDA_PLANTIO, Tipo.SAIDA_MANUTENCAO, Tipo.SAIDA_MANUAL, Tipo.PERDA)
EXIGEM_JUSTIFICATIVA = (Tipo.SAIDA_MANUAL, Tipo.PERDA, Tipo.AJUSTE, Tipo.ESTORNO)

AUDITORIA_POR_TIPO = {
    Tipo.ENTRADA_NOTA: auditoria.Tipo.ENTRADA_NOTA,
    Tipo.ENTRADA_MANUAL: auditoria.Tipo.ENTRADA_MANUAL,
    Tipo.SAIDA_PLANTIO: auditoria.Tipo.BAIXA_AUTOMATICA,
    Tipo.SAIDA_MANUTENCAO: auditoria.Tipo.BAIXA_AUTOMATICA,
    Tipo.SAIDA_MANUAL: auditoria.Tipo.SAIDA_MANUAL,
    Tipo.PERDA: auditoria.Tipo.PERDA_INSUMO,
    Tipo.AJUSTE: auditoria.Tipo.AJUSTE,
    Tipo.ESTORNO: auditoria.Tipo.ESTORNO,
}


@dataclass(frozen=True)
class Origem:
    """O que causou a movimentação, para chegar nela a partir do lote ou da nota."""
    tipo: str
    id: int


def decimal(valor, campo='quantidade') -> Decimal:
    try:
        numero = Decimal(str(valor).replace(',', '.'))
    except (InvalidOperation, TypeError, ValueError):
        raise RegraDeNegocio(f'{campo.capitalize()} inválida: {valor!r}.')
    if not numero.is_finite():
        raise RegraDeNegocio(f'{campo.capitalize()} inválida: {valor!r}.')
    return numero


def formatar(quantidade: Decimal, unidade='') -> str:
    texto = f'{quantidade.normalize():f}'.replace('.', ',')
    return f'{texto} {unidade}'.strip()


def _movimentar(insumo, tipo, delta, *, usuario, motivo='', observacoes=None, origem=None, estorno_de=None,
                momento=None):
    motivo = (motivo or '').strip()
    if tipo in EXIGEM_JUSTIFICATIVA and not motivo:
        raise RegraDeNegocio(f'{Tipo(tipo).label} exige uma justificativa.')

    insumo = Insumo.objects.select_for_update().get(pk=insumo.pk)
    novo_saldo = insumo.quantidade_atual + delta
    if novo_saldo < 0:
        raise RegraDeNegocio(
            f'Saldo insuficiente de {insumo.nome}: há {formatar(insumo.quantidade_atual, insumo.unidade)} '
            f'e a operação precisa de {formatar(-delta, insumo.unidade)}.'
        )
    # update() direto: o saldo não passa pelo save() do cadastro nem pela auditoria de cadastro
    Insumo.objects.filter(pk=insumo.pk).update(quantidade_atual=novo_saldo)
    insumo.quantidade_atual = novo_saldo

    extras = {'data_movimentacao': momento} if momento else {}
    movimento = MovimentacaoInsumo.objects.create(
        insumo_id=insumo,
        funcionario_id=Funcionario.do_usuario(usuario) if usuario is not None else None,
        tipo_movimentacao=tipo,
        quantidade=delta,
        saldo_apos=novo_saldo,
        origem_tipo=origem.tipo if origem else '',
        origem_id=origem.id if origem else None,
        estorno_de=estorno_de,
        motivo=motivo or None,
        observacoes=observacoes,
        **extras,
    )
    auditoria.registrar(
        AUDITORIA_POR_TIPO[tipo], usuario, movimento,
        f'{Tipo(tipo).label}: {formatar(delta, insumo.unidade)} de {insumo.nome}'
        + (f' ({motivo})' if motivo else ''),
        detalhes={'insumo_id': insumo.pk, 'insumo': insumo.nome, 'quantidade': delta, 'saldo_apos': novo_saldo,
                  'origem': {'tipo': origem.tipo, 'id': origem.id} if origem else None},
        momento=momento,
    )
    return movimento


def _positiva(quantidade) -> Decimal:
    quantidade = decimal(quantidade)
    if quantidade <= 0:
        raise RegraDeNegocio('A quantidade deve ser maior que zero.')
    return quantidade


@transaction.atomic
def registrar_entrada(insumo, quantidade, *, usuario, tipo=Tipo.ENTRADA_MANUAL, motivo='', observacoes=None,
                      origem=None, momento=None):
    if insumo.eh_mistura:
        raise RegraDeNegocio(f'"{insumo.nome}" é uma mistura: dê entrada nos componentes.')
    if tipo not in ENTRADAS:
        raise RegraDeNegocio(f'{tipo} não é um tipo de entrada.')
    return _movimentar(insumo, tipo, _positiva(quantidade), usuario=usuario, motivo=motivo,
                       observacoes=observacoes, origem=origem, momento=momento)


def expandir(insumo, quantidade) -> list[tuple[Insumo, Decimal]]:
    """Insumo simples -> ele mesmo; mistura -> cada componente na proporção da receita."""
    quantidade = decimal(quantidade)
    if not insumo.eh_mistura:
        return [(insumo, quantidade)]
    receita = list(insumo.componentes.select_related('componente'))
    if not receita:
        raise RegraDeNegocio(f'A mistura "{insumo.nome}" não tem componentes cadastrados.')
    return [(linha.componente, (linha.quantidade_por_unidade * quantidade).quantize(Decimal('0.001')))
            for linha in receita]


@transaction.atomic
def registrar_saida(insumo, quantidade, *, usuario, tipo=Tipo.SAIDA_MANUAL, motivo='', observacoes=None,
                    origem=None, momento=None):
    """Baixa do insumo. Numa mistura, baixa cada componente; devolve a lista de movimentações."""
    if tipo not in SAIDAS:
        raise RegraDeNegocio(f'{tipo} não é um tipo de saída.')
    quantidade = _positiva(quantidade)
    if not insumo.eh_mistura:
        return _movimentar(insumo, tipo, -quantidade, usuario=usuario, motivo=motivo, observacoes=observacoes,
                           origem=origem, momento=momento)
    faltando = faltantes([(insumo, quantidade)])
    if faltando:
        raise RegraDeNegocio(f'Saldo insuficiente para {formatar(quantidade, insumo.unidade)} de {insumo.nome}: '
                             + descrever_faltantes(faltando))
    nota = f'{formatar(quantidade, insumo.unidade)} de {insumo.nome}'
    return [
        _movimentar(componente, tipo, -parte, usuario=usuario, motivo=motivo, origem=origem, momento=momento,
                    observacoes='; '.join(filter(None, [f'Componente de {nota}', observacoes])))
        for componente, parte in expandir(insumo, quantidade) if parte > 0
    ]


@transaction.atomic
def ajustar(insumo, diferenca, *, usuario, motivo, observacoes=None):
    """Acerto de inventário: diferença com sinal entre o contado e o saldo do sistema."""
    diferenca = decimal(diferenca)
    if insumo.eh_mistura:
        raise RegraDeNegocio(f'"{insumo.nome}" é uma mistura e não tem saldo próprio para ajustar.')
    if diferenca == 0:
        raise RegraDeNegocio('O ajuste não altera o saldo (diferença zero).')
    return _movimentar(insumo, Tipo.AJUSTE, diferenca, usuario=usuario, motivo=motivo, observacoes=observacoes)


@transaction.atomic
def estornar(movimento, *, usuario, motivo):
    """Desfaz uma movimentação com outra de sinal contrário; a original continua no histórico."""
    movimento = MovimentacaoInsumo.objects.select_for_update().get(pk=movimento.pk)
    if movimento.tipo_movimentacao == Tipo.ESTORNO:
        raise RegraDeNegocio('Um estorno não pode ser estornado; lance uma nova movimentação.')
    if MovimentacaoInsumo.objects.filter(estorno_de=movimento).exists():
        raise RegraDeNegocio(f'A movimentação #{movimento.pk} já foi estornada.')
    return _movimentar(movimento.insumo_id, Tipo.ESTORNO, -movimento.quantidade, usuario=usuario, motivo=motivo,
                       origem=Origem('movimentacao_insumo', movimento.pk), estorno_de=movimento)


def faltantes(necessidades) -> list[dict]:
    """[(insumo, quantidade)] -> o que não tem saldo, para avisar antes (prévia) ou recusar tudo de uma vez.
    Misturas entram pelos componentes."""
    total = {}
    for insumo, quantidade in necessidades:
        for componente, parte in expandir(insumo, quantidade):
            total[componente.pk] = total.get(componente.pk, Decimal(0)) + parte
    resultado = []
    for insumo in Insumo.objects.filter(pk__in=total).order_by('nome'):
        if insumo.quantidade_atual < total[insumo.pk]:
            resultado.append({'insumo_id': insumo.pk, 'insumo': insumo.nome, 'unidade': insumo.unidade,
                              'necessario': total[insumo.pk], 'saldo': insumo.quantidade_atual,
                              'falta': total[insumo.pk] - insumo.quantidade_atual})
    return resultado


def descrever_faltantes(faltando) -> str:
    return '; '.join(f"falta {formatar(f['falta'], f['unidade'])} de {f['insumo']}" for f in faltando) + '.'
