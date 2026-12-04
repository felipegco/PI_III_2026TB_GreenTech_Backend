from . import danfe, nfe_xml, texto
from .comum import NotaFiscalErro

__all__ = ["NotaFiscalErro", "ler_nota"]

TAMANHO_MAXIMO = 10 * 1024 * 1024


def ler_nota(arquivo) -> dict:
    conteudo = arquivo.read()
    if len(conteudo) > TAMANHO_MAXIMO:
        raise NotaFiscalErro("Arquivo grande demais para uma nota fiscal (máximo de 10 MB).")

    inicio = conteudo.lstrip()[:5]
    if inicio.startswith(b"<"):
        return nfe_xml.ler(conteudo)
    if not inicio.startswith(b"%PDF"):
        raise NotaFiscalErro("Envie o XML da NF-e ou o PDF do DANFE.")

    paginas, texto_pdf = danfe.palavras_do_pdf(conteudo)
    try:
        return danfe.ler(paginas, texto_pdf)
    except NotaFiscalErro:
        return texto.ler(texto_pdf)
