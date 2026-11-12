"""Peças comuns às leituras de nota fiscal (XML, DANFE e texto)."""
import re
import unicodedata


class NotaFiscalErro(Exception):
    """Erro esperado ao ler a nota (arquivo inválido, sem dados reconhecíveis...)."""


CNPJ = re.compile(r"\d{2}\.?\d{3}\.?\d{3}/?\d{4}-?\d{2}")


def normalizar(texto: str) -> str:
    """Maiúsculas e sem acento, para comparar rótulos ("Descrição" == "DESCRICAO")."""
    texto = unicodedata.normalize("NFKD", texto or "")
    return "".join(c for c in texto if not unicodedata.combining(c)).upper().strip()


def compacto(texto: str) -> str:
    """Só letras e dígitos: "V. UNIT." vira "VUNIT"."""
    return re.sub(r"[^A-Z0-9]", "", normalizar(texto))


def numero_br(valor) -> float | None:
    """'1.234,56' / '1234,56' / '1234.56' / 'R$ 10,00' viram float; o que não for número vira None."""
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
    """Formato devolvido pela rota de leitura, preenchido por cada leitor."""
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
    """Quantidade × valor unitário tem que dar o total do item; a soma dos itens, o total de produtos.
    Não corrige nada: marca o item e adiciona um aviso para o usuário conferir."""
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
