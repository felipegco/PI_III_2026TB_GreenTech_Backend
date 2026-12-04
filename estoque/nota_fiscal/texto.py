import re
from datetime import datetime

from .comum import NotaFiscalErro, conferir_itens, nota_vazia

UNIDADES_CONHECIDAS = (
    "kg", "g", "l", "ml", "un", "und", "unid", "unidade",
    "cx", "caixa", "pct", "pacote", "sc", "saco", "dz", "duzia", "dúzia",
)


def _extrair_numero(texto: str) -> str | None:
    padroes = [
        r"N[º°o]\.?\s*(?:da\s*)?(?:NF-?e?|Nota\s*Fiscal)?\s*[:\-]?\s*([\d.\-]{3,20})",
        r"N[uú]mero\s*[:\-]?\s*([\d.\-]{3,20})",
        r"NF-?e?\s*n?[º°o]?\s*[:\-]?\s*([\d.\-]{3,20})",
    ]
    for padrao in padroes:
        m = re.search(padrao, texto, re.IGNORECASE)
        if m:
            return m.group(1).strip(" .-")
    return None


def _extrair_data_emissao(texto: str) -> str | None:
    m = re.search(
        r"(?:Data\s*(?:de\s*)?Emiss[ãa]o|Emitida\s*em)\s*[:\-]?\s*(\d{2}/\d{2}/\d{4})",
        texto, re.IGNORECASE,
    )
    if not m:
        m = re.search(r"(\d{2}/\d{2}/\d{4})", texto)
    if not m:
        return None
    try:
        return datetime.strptime(m.group(1), "%d/%m/%Y").date().isoformat()
    except ValueError:
        return None


def _extrair_fornecedor(texto: str) -> str | None:
    m = re.search(r"(?:Fornecedor|Emitente)\s*[:\-]?\s*([^\n]{3,150})", texto, re.IGNORECASE)
    if m:
        return m.group(1).strip()

    cabecalho = re.split(r"DESTINAT[ÁA]RIO|REMETENTE", texto, maxsplit=1, flags=re.IGNORECASE)[0]

    m = re.search(r"(?:Raz[ãa]o\s*Social)\s*[:\-]?\s*([^\n]{3,150})", cabecalho, re.IGNORECASE)
    if m:
        return m.group(1).strip()

    for linha in cabecalho.splitlines():
        linha = linha.strip()
        if len(linha) < 4:
            continue
        if re.match(r"^(rua|av\.|avenida|cnpj|ie[:\s]|fone|tel\b)", linha, re.IGNORECASE):
            continue
        return linha
    return None


UNIDADES_TOKEN = r"[A-Za-zÀ-ÿ]{1,6}"

PADRAO_ITEM_DANFE = re.compile(
    r"\b\d{1,8}\s+"
    r"(?P<descricao>[A-Za-zÀ-ÿ0-9][A-Za-zÀ-ÿ0-9\s.,\-/]{1,60}?)\s+"
    r"\d{4}\.\d{2}\.\d{2}\s+"
    r"\d{2,4}\s+"
    r"(?P<unidade>" + UNIDADES_TOKEN + r")\s+"
    r"(?P<quantidade>\d+(?:[.,]\d+)?)\s+"
    r"(?P<vunit>\d+(?:[.,]\d+)?)\s+"
    r"(?P<vtotal>\d+(?:[.,]\d+)?)\s+"
    r"\d+(?:[.,]\d+)?\s+"
    r"\d+(?:[.,]\d+)?%",
)

UNIDADES_CONHECIDAS_REGEX = "|".join(UNIDADES_CONHECIDAS)
PADRAO_ITEM_SIMPLES = re.compile(
    r"^(?P<descricao>[A-Za-zÀ-ÿ][A-Za-zÀ-ÿ\s\-]{2,60}?)\s+"
    r"(?P<quantidade>\d+(?:[.,]\d+)?)\s*"
    r"(?P<unidade>" + UNIDADES_CONHECIDAS_REGEX + r")\b"
    r"[^\d]{0,15}"
    r"(?P<valor>\d+[.,]\d{2})?",
    re.IGNORECASE,
)


def _para_float(valor: str) -> float:
    valor = valor.strip()
    if "," in valor:
        valor = valor.replace(".", "").replace(",", ".")
    return float(valor)


def _extrair_itens_danfe(texto: str) -> list[dict]:
    texto_achatado = re.sub(r"\s+", " ", texto)

    secao = re.search(
        r"DADOS\s+DOS\s+PRODUTOS.*?(?=DADOS\s+ADICIONAIS|C[ÁA]LCULO\s+DO\s+ISSQN|$)",
        texto_achatado, re.IGNORECASE,
    )
    texto_secao = secao.group(0) if secao else texto_achatado

    itens = []
    for m in PADRAO_ITEM_DANFE.finditer(texto_secao):
        itens.append({
            "descricao": m.group("descricao").strip(" .-"),
            "quantidade": _para_float(m.group("quantidade")),
            "unidade": m.group("unidade").lower(),
            "valor": _para_float(m.group("vtotal")),
        })
    return itens


def _extrair_itens_simples(texto: str) -> list[dict]:
    itens = []
    for linha in texto.splitlines():
        linha = linha.strip()
        if not linha:
            continue
        m = PADRAO_ITEM_SIMPLES.match(linha)
        if not m:
            continue

        valor_bruto = m.group("valor")
        itens.append({
            "descricao": m.group("descricao").strip(),
            "quantidade": _para_float(m.group("quantidade")),
            "unidade": m.group("unidade").lower(),
            "valor": _para_float(valor_bruto) if valor_bruto else None,
        })
    return itens


def _extrair_itens(texto: str) -> list[dict]:
    return _extrair_itens_danfe(texto) or _extrair_itens_simples(texto)


def ler(texto: str) -> dict:
    itens = _extrair_itens(texto)
    if not itens:
        raise NotaFiscalErro(
            "Não foi possível identificar os itens da nota. Envie o XML da NF-e "
            "ou preencha os itens manualmente."
        )
    nota = nota_vazia()
    nota.update(
        origem="texto",
        numero=_extrair_numero(texto),
        dataEmissao=_extrair_data_emissao(texto),
        fornecedor=_extrair_fornecedor(texto),
        itens=itens,
    )
    nota["avisos"].append("Leitura aproximada: o layout da nota não foi reconhecido. Revise todos os campos.")
    conferir_itens(nota)
    return nota
