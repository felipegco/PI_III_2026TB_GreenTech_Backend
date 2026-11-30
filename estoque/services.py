"""ProdutoEstoqueService: único caminho que altera o saldo do produto colhido (mesmo esquema dos insumos:
trava a linha, grava o movimento com o saldo resultante, bloqueia saldo negativo e audita as saídas)."""

from django.db import transaction

from auditoria import services as auditoria
from funcionarios.models import Funcionario
from GrennTech_backend.regras import RegraDeNegocio
from insumo.services import decimal, formatar
from .models import MovimentoProduto, ProdutoEstoque

Tipo = MovimentoProduto.Tipo
SAIDAS = (Tipo.SAIDA_VENDA, Tipo.SAIDA_PERDA)
AUDITORIA = {Tipo.SAIDA_VENDA: auditoria.Tipo.CONVERSAO_VENDA, Tipo.SAIDA_PERDA: auditoria.Tipo.PERDA,
             Tipo.ESTORNO: auditoria.Tipo.ESTORNO}


def descrever(produto: ProdutoEstoque) -> str:
    if produto.unidade_venda_id:
        return f'{produto.cultura} em {produto.unidade_venda.nome}'
    return f'{produto.cultura} a granel ({produto.cultura.get_unidade_base_display().lower()})'


def produto_de(cultura, unidade_venda=None) -> ProdutoEstoque:
    produto, _ = ProdutoEstoque.objects.get_or_create(cultura=cultura, unidade_venda=unidade_venda)
    return produto


def _movimentar(produto, tipo, delta, *, usuario, colheita=None, justificativa='', estorno_de=None):
    # of=('self',): trava só a linha do produto (a embalagem é um join opcional)
    produto = ProdutoEstoque.objects.select_for_update(of=('self',)).select_related('cultura', 'unidade_venda').get(pk=produto.pk)
    novo = produto.saldo + delta
    if novo < 0:
        raise RegraDeNegocio(f'Saldo insuficiente de {descrever(produto)}: há {formatar(produto.saldo)} '
                             f'e a saída pede {formatar(-delta)}.')
    ProdutoEstoque.objects.filter(pk=produto.pk).update(saldo=novo)
    movimento = MovimentoProduto.objects.create(
        produto=produto, tipo=tipo, quantidade=delta, saldo_apos=novo, colheita=colheita,
        justificativa=justificativa or '', estorno_de=estorno_de,
        funcionario=Funcionario.do_usuario(usuario) if usuario is not None else None,
    )
    if tipo in AUDITORIA:
        auditoria.registrar(AUDITORIA[tipo], usuario, movimento,
                            f'{Tipo(tipo).label}: {formatar(delta)} de {descrever(produto)}'
                            + (f' ({justificativa})' if justificativa else ''),
                            detalhes={'produto_id': produto.pk, 'quantidade': delta, 'saldo_apos': novo})
    return movimento


@transaction.atomic
def entrada_da_colheita(cultura, quantidade, *, colheita, usuario, unidade_venda=None):
    quantidade = decimal(quantidade)
    if quantidade <= 0:
        raise RegraDeNegocio('A entrada da colheita precisa ser maior que zero.')
    return _movimentar(produto_de(cultura, unidade_venda), Tipo.ENTRADA_COLHEITA, quantidade, usuario=usuario,
                       colheita=colheita)


@transaction.atomic
def registrar_saida(produto, quantidade, *, tipo, usuario, justificativa=''):
    """Venda ou perda pós-colheita (esta exige justificativa)."""
    if tipo not in SAIDAS:
        raise RegraDeNegocio(f'{tipo} não é uma saída de produto.')
    quantidade = decimal(quantidade)
    if quantidade <= 0:
        raise RegraDeNegocio('A quantidade deve ser maior que zero.')
    if tipo == Tipo.SAIDA_PERDA and not (justificativa or '').strip():
        raise RegraDeNegocio('A perda pós-colheita exige uma justificativa.')
    return _movimentar(produto, tipo, -quantidade, usuario=usuario, justificativa=justificativa)


@transaction.atomic
def estornar(movimento, *, usuario, motivo):
    movimento = MovimentoProduto.objects.select_for_update().get(pk=movimento.pk)
    if movimento.tipo == Tipo.ESTORNO or movimento.colheita_id:
        raise RegraDeNegocio('Só vendas e perdas podem ser estornadas; a entrada vem da colheita.')
    if MovimentoProduto.objects.filter(estorno_de=movimento).exists():
        raise RegraDeNegocio('Este movimento já foi estornado.')
    if not (motivo or '').strip():
        raise RegraDeNegocio('Informe o motivo do estorno.')
    return _movimentar(movimento.produto, Tipo.ESTORNO, -movimento.quantidade, usuario=usuario,
                       justificativa=motivo, estorno_de=movimento)


