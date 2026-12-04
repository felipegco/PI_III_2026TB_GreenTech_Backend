import re
import unicodedata


class NotaFiscalErro(Exception):
    pass


CNPJ = re.compile(r"\d{2}\.?\d{3}\.?\d{3}/?\d{4}-?\d{2}")


def normalizar(texto: str) -> str:
    texto = unicodedata.normalize("NFKD", texto or "")
    return "".join(c for c in texto if not unicodedata.combining(c)).upper().strip()


def compacto(texto: str) -> str:
    return re.sub(r"[^A-Z0-9]", "", normalizar(texto))


def numero_br(valor) -> float | None:
    if valor is None:
        return None
    texto = re.sub(r"[^\d,.\-]", "", str(valor))
    if not re.search(r"\d", texto):
        return None
    if "," in texto:
        texto = texto.replace(".", "").replace(",", ".")
    elif texto.count(".") > 1:
        texto = texto.replace(".", "")
    try:
        return float(texto)
    except ValueError:
        return None


def so_digitos(texto) -> str:
    return re.sub(r"\D", "", str(texto or ""))


def nota_vazia() -> dict:
    return {
        "origem": None,
        "chaveAcesso": None,
        "numero": None,
        "serie": None,
        "dataEmissao": None,
        "fornecedor": None,
        "cnpjFornecedor": None,
        "valorTotal": None,
        "itens": [],
        "avisos": [],
    }


def conferir_itens(nota: dict, total_produtos: float | None = None) -> None:
    for i, item in enumerate(nota["itens"], start=1):
        q, vu, vt = item.get("quantidade"), item.get("valorUnitario"), item.get("valor")
        if q is None or vu is None or vt is None:
            continue
        if abs(q * vu - vt) > max(0.05, vt * 0.005):
            item["conferir"] = True
            nota["avisos"].append(
                f"Item {i} ({item['descricao'][:40]}): {q:g} × {vu:.2f} não dá {vt:.2f}. Confira quantidade e valores."
            )
    soma = sum(item.get("valor") or 0 for item in nota["itens"])
    if total_produtos and abs(soma - total_produtos) > max(0.05, total_produtos * 0.005):
        nota["avisos"].append(
            f"A soma dos itens (R$ {soma:.2f}) não bate com o total de produtos da nota (R$ {total_produtos:.2f}). "
            "Pode haver item faltando ou lido errado."
        )
