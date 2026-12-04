import difflib
import re
from dataclasses import dataclass, field

from insumo.models import Insumo
from .models import NotaFiscalImportada
from .nota_fiscal.comum import normalizar

CAMPOS_DO_CABECALHO = ('origem', 'chaveAcesso', 'numero', 'serie', 'dataEmissao', 'fornecedor', 'cnpjFornecedor',
                       'valorTotal')
UNIDADES_DE_EMBALAGEM = {'SC', 'SACO', 'CX', 'CAIXA', 'FD', 'FARDO', 'PCT', 'PC', 'PACOTE', 'GL', 'GALAO', 'BD',
                         'BALDE', 'BB', 'BOMBONA', 'EMB', 'UN', 'UND', 'UNID'}
CONTEUDO = re.compile(r'(\d+(?:[.,]\d+)?)\s*(KG|G|LTS|LT|L|ML)\b')
EM_UNIDADE_BASE = {'KG': (1, 'kg'), 'G': (0.001, 'kg'), 'L': (1, 'L'), 'LT': (1, 'L'), 'LTS': (1, 'L'),
                   'ML': (0.001, 'L')}
CORTE_PADRAO = 0.6


def conteudo_da_embalagem(descricao):
    achado = CONTEUDO.search(normalizar(descricao))
    if not achado:
        return None
    fator, unidade = EM_UNIDADE_BASE[achado.group(2)]
    return float(achado.group(1).replace(',', '.')) * fator, unidade


def nome_comparavel(texto):
    texto = CONTEUDO.sub(' ', normalizar(texto))
    palavras = [p for p in re.split(r'[^A-Z0-9]+', texto) if p and p not in UNIDADES_DE_EMBALAGEM]
    return ' '.join(palavras)


@dataclass
class ItemRascunho:
    descricao: str
    descricao_nota: str = ''
    quantidade: float | None = None
    unidade: str | None = None
    extras: dict = field(default_factory=dict)
    insumo_sugerido: Insumo | None = None
    similaridade: float | None = None
    quantidade_convertida: float | None = None
    unidade_convertida: str | None = None

    @classmethod
    def da_leitura(cls, item):
        dados = dict(item)
        descricao = dados.pop('descricao', '') or ''
        return cls(descricao=descricao, descricao_nota=descricao, quantidade=dados.pop('quantidade', None),
                    unidade=dados.pop('unidade', None), extras=dados)

    def para_resposta(self):
        convertida = self.quantidade_convertida is not None
        resposta = {**self.extras, 'descricao': self.descricao,
                    'quantidade': self.quantidade_convertida if convertida else self.quantidade,
                    'unidade': self.unidade_convertida if convertida else self.unidade, 'insumoSugerido': None}
        if self.descricao != self.descricao_nota:
            resposta['descricaoNota'] = self.descricao_nota
        if self.insumo_sugerido is not None:
            resposta['insumoSugerido'] = {'id': self.insumo_sugerido.pk, 'nome': self.insumo_sugerido.nome,
                                          'unidade': self.insumo_sugerido.unidade,
                                          'similaridade': round(self.similaridade, 2)}
            resposta['tipo'] = 'muda' if self.insumo_sugerido.tipo == Insumo.TipoInsumo.MUDA else 'insumo'
        if convertida:
            resposta['quantidadeNota'] = self.quantidade
            resposta['unidadeNota'] = self.unidade
        return resposta


@dataclass
class RascunhoNota:
    cabecalho: dict
    itens: list
    avisos: list
    ja_importada: NotaFiscalImportada | None

    def para_resposta(self):
        return {**self.cabecalho, 'itens': [item.para_resposta() for item in self.itens], 'avisos': self.avisos}


class RascunhoNotaBuilder:
    def __init__(self, insumos=None):
        self._cabecalho = {}
        self._itens = []
        self._avisos = []
        self._insumos = list(insumos if insumos is not None
                             else Insumo.objects.exclude(tipo=Insumo.TipoInsumo.MISTURA))

    def com_cabecalho(self, nota):
        self._cabecalho = {campo: nota.get(campo) for campo in CAMPOS_DO_CABECALHO}
        self._avisos = list(nota.get('avisos') or [])
        return self

    def com_itens(self, itens):
        self._itens = [ItemRascunho.da_leitura(item) for item in itens or []]
        return self

    def sugerir_insumos(self, corte=CORTE_PADRAO):
        por_nome = {}
        for insumo in self._insumos:
            por_nome.setdefault(nome_comparavel(insumo.nome), insumo)
        for indice, item in enumerate(self._itens, start=1):
            descricao = nome_comparavel(item.descricao)
            if not descricao or not por_nome:
                continue
            contidos = [nome for nome in por_nome if nome and re.search(rf'\b{re.escape(nome)}\b', descricao)]
            achados = [max(contidos, key=len)] if contidos else difflib.get_close_matches(descricao, por_nome, n=1,
                                                                                          cutoff=corte)
            if not achados:
                continue
            insumo = por_nome[achados[0]]
            item.similaridade = difflib.SequenceMatcher(None, achados[0], descricao).ratio()
            item.insumo_sugerido = insumo
            if normalizar(item.descricao) != normalizar(insumo.nome):
                self._avisos.append(
                    f'Item {indice} ("{item.descricao_nota[:40]}") foi associado ao insumo cadastrado "{insumo.nome}" '
                    f'({item.similaridade:.0%} parecido). Troque a descrição se não for o mesmo produto.')
                item.descricao = insumo.nome
        return self

    def converter_embalagens(self):
        for indice, item in enumerate(self._itens, start=1):
            unidade = normalizar(item.unidade or '')
            if item.quantidade is None or unidade not in UNIDADES_DE_EMBALAGEM:
                continue
            conteudo = conteudo_da_embalagem(item.descricao_nota)
            if conteudo is None:
                continue
            por_embalagem, unidade_base = conteudo
            item.quantidade_convertida = round(item.quantidade * por_embalagem, 3)
            item.unidade_convertida = unidade_base
            self._avisos.append(
                f'Item {indice}: {item.quantidade:g} {item.unidade} de {por_embalagem:g} {unidade_base} '
                f'convertidos para {item.quantidade_convertida:g} {unidade_base}.')
        return self

    def construir(self):
        ja_importada = NotaFiscalImportada.ja_importada(
            self._cabecalho.get('chaveAcesso'), self._cabecalho.get('cnpjFornecedor'),
            self._cabecalho.get('numero'), self._cabecalho.get('serie'))
        return RascunhoNota(cabecalho=self._cabecalho, itens=self._itens, avisos=self._avisos,
                            ja_importada=ja_importada)
