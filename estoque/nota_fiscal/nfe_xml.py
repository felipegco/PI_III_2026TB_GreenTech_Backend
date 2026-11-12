"""Leitura do XML da NF-e (modelo 55/65), o arquivo oficial que o fornecedor envia junto com a nota.

Os campos têm nome fixo no leiaute da SEFAZ, então a leitura é exata para qualquer emissor.
Usa defusedxml porque o arquivo vem do usuário (evita XML com entidades maliciosas).
"""
from defusedxml import ElementTree
from defusedxml.common import DefusedXmlException

from . import chave as chave_nfe
from .comum import NotaFiscalErro, conferir_itens, nota_vazia, numero_br, so_digitos

OUTROS_DOCUMENTOS = {
    "cteProc": "CT-e (conhecimento de transporte)",
    "CTe": "CT-e (conhecimento de transporte)",
    "CompNfse": "NFS-e (nota de serviço)",
    "Nfse": "NFS-e (nota de serviço)",
    "mdfeProc": "MDF-e (manifesto de carga)",
    "MDFe": "MDF-e (manifesto de carga)",
}


def _local(tag: str) -> str:
    """'{http://www.portalfiscal.inf.br/nfe}nNF' -> 'nNF'."""
    return tag.rsplit("}", 1)[-1]


def _filho(no, *caminho):
    """Desce pelos nomes ignorando o namespace; None se algum nível não existir."""
    for nome in caminho:
        if no is None:
            return None
        no = next((f for f in no if _local(f.tag) == nome), None)
    return no


def _texto(no, *caminho) -> str | None:
    alvo = _filho(no, *caminho)
    return alvo.text.strip() if alvo is not None and alvo.text else None


def ler(conteudo: bytes) -> dict:
    try:
        raiz = ElementTree.fromstring(conteudo)
    except DefusedXmlException:
        raise NotaFiscalErro("O XML enviado tem construções não permitidas e não foi lido.")
    except ElementTree.ParseError:
        raise NotaFiscalErro("O arquivo não é um XML válido.")

    tipo = _local(raiz.tag)
    if tipo in OUTROS_DOCUMENTOS:
        raise NotaFiscalErro(f"Este XML é de um {OUTROS_DOCUMENTOS[tipo]}, não de uma NF-e de produtos.")

    nfe = raiz if tipo == "NFe" else _filho(raiz, "NFe")
    inf = _filho(nfe, "infNFe")
    if inf is None:
        raise NotaFiscalErro("O XML não tem os dados de uma NF-e (grupo infNFe não encontrado).")

    nota = nota_vazia()
    nota["origem"] = "xml"

    chave = so_digitos(inf.get("Id")) or so_digitos(_texto(raiz, "protNFe", "infProt", "chNFe"))
    if len(chave) == 44:
        nota["chaveAcesso"] = chave
        if not chave_nfe.Chave(chave).valida:
            nota["avisos"].append("A chave de acesso do XML tem dígito verificador inválido.")

    nota["numero"] = _texto(inf, "ide", "nNF")
    nota["serie"] = _texto(inf, "ide", "serie")
    emissao = _texto(inf, "ide", "dhEmi") or _texto(inf, "ide", "dEmi")  # dEmi: leiaute 2.0
    nota["dataEmissao"] = emissao[:10] if emissao else None

    nota["fornecedor"] = _texto(inf, "emit", "xNome") or _texto(inf, "emit", "xFant")
    nota["cnpjFornecedor"] = _texto(inf, "emit", "CNPJ") or _texto(inf, "emit", "CPF")
    nota["valorTotal"] = numero_br(_texto(inf, "total", "ICMSTot", "vNF"))

    for det in (f for f in inf if _local(f.tag) == "det"):
        prod = _filho(det, "prod")
        nota["itens"].append({
            "codigo": _texto(prod, "cProd"),
            "descricao": _texto(prod, "xProd") or "",
            "ncm": _texto(prod, "NCM"),
            "unidade": _texto(prod, "uCom") or "un",
            "quantidade": numero_br(_texto(prod, "qCom")),
            "valorUnitario": numero_br(_texto(prod, "vUnCom")),
            "valor": numero_br(_texto(prod, "vProd")),
        })

    if not nota["itens"]:
        raise NotaFiscalErro("O XML da NF-e não tem itens de produto.")

    conferir_itens(nota, numero_br(_texto(inf, "total", "ICMSTot", "vProd")))
    return nota
