"""Importação de NF-e: lê o XML (exato) ou o PDF do DANFE (por posição, com regex de reserva).

Uso: `ler_nota(arquivo_enviado)` devolve o dicionário de `comum.nota_vazia()` preenchido,
com "origem" dizendo qual leitura foi usada: "xml", "danfe" ou "texto".
"""
from . import danfe, nfe_xml, texto
from .comum import NotaFiscalErro

__all__ = ["NotaFiscalErro", "ler_nota"]

TAMANHO_MAXIMO = 10 * 1024 * 1024  # 10 MB: DANFE e XML têm poucos KB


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
