"""Leitura do DANFE (PDF da NF-e) pela posição das palavras na página.

O DANFE segue o leiaute da SEFAZ: os campos ficam em caixas com o rótulo em cima ("DATA DE EMISSAO")
e o valor logo abaixo, e os produtos numa tabela com títulos de coluna. Em vez de achatar o PDF em
texto e casar regex (que quebra quando um emissor muda a ordem ou o número de colunas), aqui:

- o valor de um campo é o texto logo abaixo do seu rótulo, dentro da mesma faixa horizontal;
- as colunas da tabela saem da posição dos títulos, e cada palavra vai para a coluna onde está o seu centro;
- uma linha com código novo começa um item; sem código, continua a descrição do item anterior.

Só funciona em PDF com texto (gerado pelo emissor). PDF escaneado não tem palavras para posicionar.
"""
import io
import re
from datetime import datetime

import pdfplumber

from . import chave as chave_nfe
from .comum import CNPJ, NotaFiscalErro, compacto, conferir_itens, nota_vazia, numero_br, so_digitos

ESPACO_ENTRE_CELULAS = 6.0  # pt: espaço maior que isso entre títulos separa colunas

FIM_DA_TABELA = ("DADOSADICIONAIS", "CALCULODOISSQN", "DADOSDOISSQN", "INFORMACOESCOMPLEMENTARES",
                 "RESERVADOAOFISCO")


# ---------------------------------------------------------------- palavras e linhas

def _linhas(palavras):
    """Agrupa as palavras em linhas, da esquerda para a direita. Palavras que se sobrepõem na vertical
    estão na mesma linha, mesmo um pouco acima ou abaixo (título de coluna quebrado: "CSOS" / "N")."""
    linhas = []  # [topo, base, palavras]
    for p in sorted(palavras, key=lambda w: (w["top"], w["x0"])):
        atual = linhas[-1] if linhas else None
        if atual and p["top"] < atual[1] - 1 and p["bottom"] > atual[0] + 1:
            atual[1] = max(atual[1], p["bottom"])
            atual[2].append(p)
        else:
            linhas.append([p["top"], p["bottom"], [p]])
    return [sorted(l[2], key=lambda w: w["x0"]) for l in linhas]


def _texto_linha(linha) -> str:
    return " ".join(p["text"] for p in linha)


def _celulas(linha):
    """Junta palavras vizinhas da mesma linha em células ("VALOR" + "TOTAL" -> "VALOR TOTAL")."""
    celulas = []
    for p in linha:
        if celulas and p["x0"] - celulas[-1]["x1"] <= ESPACO_ENTRE_CELULAS:
            ultima = celulas[-1]
            ultima.update(text=f"{ultima['text']} {p['text']}", x1=p["x1"], bottom=max(ultima["bottom"], p["bottom"]))
        else:
            celulas.append(dict(p))
    return celulas


# ---------------------------------------------------------------- campos do cabeçalho

def _abaixo_do_rotulo(palavras, rotulos):
    """Texto logo abaixo do primeiro rótulo encontrado (ex.: 'DATA DE EMISSAO' -> '15/09/2026')."""
    alvos = [compacto(r) for r in rotulos]
    for linha in _linhas(palavras):
        for celula in _celulas(linha):
            if compacto(celula["text"]) not in alvos:
                continue
            # A caixa do valor vai do início do rótulo até o próximo rótulo da mesma linha
            vizinhos = [c["x0"] for c in _celulas(linha) if c["x0"] > celula["x1"]]
            limite = min(vizinhos) if vizinhos else float("inf")
            abaixo = [p for p in palavras
                      if celula["bottom"] <= p["top"] <= celula["bottom"] + 16
                      and celula["x0"] - 3 <= p["x0"] < limite]
            if abaixo:
                return _texto_linha(_linhas(abaixo)[0])
    return None


def _emitente(palavras):
    """Bloco do emitente: canto superior esquerdo, à esquerda da palavra 'DANFE'.
    O nome é a linha de maior fonte (em negrito no DANFE); o CNPJ, o primeiro do bloco."""
    danfe = next((p for p in palavras if compacto(p["text"]) == "DANFE"), None)
    natureza = next((p for p in palavras if compacto(p["text"]) == "NATUREZA"), None)
    if danfe is None:
        return None, None
    fundo = natureza["top"] if natureza else danfe["top"] + 120
    bloco = [p for p in palavras if p["x1"] <= danfe["x0"] and p["top"] < fundo]
    linhas = [l for l in _linhas(bloco) if not re.match(r"(?i)^(identifica|rua|av|cnpj|ie\b|fone|tel|cep)", _texto_linha(l))]
    nome = None
    if linhas:
        maior = max(max(p.get("size", 0) for p in l) for l in linhas)
        nome = next(_texto_linha(l) for l in linhas if max(p.get("size", 0) for p in l) == maior)
    cnpj = CNPJ.search(" ".join(p["text"] for p in bloco))
    return nome, (so_digitos(cnpj.group(0)) if cnpj else None)


def _data(valor):
    m = re.search(r"\d{2}/\d{2}/\d{4}", valor or "")
    if not m:
        return None
    try:
        return datetime.strptime(m.group(0), "%d/%m/%Y").date().isoformat()
    except ValueError:
        return None


# ---------------------------------------------------------------- tabela de produtos

def _tipo_coluna(titulo: str) -> str | None:
    t = compacto(titulo)
    if "ICMS" in t or "IPI" in t or t.startswith("BC") or t.startswith("ALIQ"):
        return None
    if t.startswith("COD"):
        return "codigo"
    if t.startswith("DESCRI") or t.startswith("PRODUTO"):
        return "descricao"
    if t.startswith("NCM"):
        return "ncm"
    if t in ("UN", "UND", "UNID", "UNIDADE", "UNIDCOM", "UCOM"):
        return "unidade"
    if t.startswith("QT") or t.startswith("QUANT"):
        return "quantidade"
    if "UNIT" in t:
        return "valorUnitario"
    if "TOTAL" in t or t in ("VPROD", "VLIQ", "VALORLIQUIDO"):
        return "valor"
    return None


def _cabecalho_tabela(linha, verticais):
    """Se a linha for o título da tabela de produtos, devolve as colunas [(tipo, x_inicio, x_fim)].

    Fronteiras: as linhas verticais da tabela quando o PDF as desenha (o DANFE desenha); sem elas,
    logo antes do próximo título, já que texto fica alinhado à esquerda da coluna."""
    celulas = _celulas(linha)
    tipos = [_tipo_coluna(c["text"]) for c in celulas]
    if not {"descricao", "quantidade"} <= set(tipos) or not {"valor", "valorUnitario"} & set(tipos):
        return None
    topo, base = min(c["top"] for c in celulas), max(c["bottom"] for c in celulas)
    xs = sorted({round(v["x0"], 1) for v in verticais if v["top"] <= base and v["bottom"] >= topo})
    colunas = []
    for i, (celula, tipo) in enumerate(zip(celulas, tipos)):
        centro = (celula["x0"] + celula["x1"]) / 2
        esquerda = [x for x in xs if x <= centro]
        direita = [x for x in xs if x > centro]
        if esquerda and direita:
            inicio, fim = esquerda[-1], direita[0]
        else:
            inicio = celula["x0"] - 2 if i else float("-inf")
            fim = celulas[i + 1]["x0"] - 2 if i + 1 < len(celulas) else float("inf")
        colunas.append((tipo, inicio, fim))
    return colunas


def _distribuir(linha, colunas):
    """Cada palavra vai para a coluna que contém o seu centro."""
    valores = {}
    for p in linha:
        centro = (p["x0"] + p["x1"]) / 2
        tipo = next((t for t, inicio, fim in colunas if inicio <= centro < fim), None)
        if tipo:
            valores[tipo] = f"{valores[tipo]} {p['text']}" if tipo in valores else p["text"]
    return valores


def _itens(paginas):
    itens = []
    for palavras, verticais in paginas:
        colunas = None
        for linha in _linhas(palavras):
            texto = compacto(_texto_linha(linha))
            if colunas is None:
                colunas = _cabecalho_tabela(linha, verticais)
                continue
            if any(texto.startswith(fim) for fim in FIM_DA_TABELA):
                break
            if _cabecalho_tabela(linha, verticais):  # título repetido (ex.: continuação na mesma página)
                continue
            valores = _distribuir(linha, colunas)
            quantidade = numero_br(valores.get("quantidade"))
            novo_item = bool(valores.get("codigo")) if any(t == "codigo" for t, *_ in colunas) else quantidade is not None
            if novo_item:
                itens.append({
                    "codigo": valores.get("codigo"),
                    "descricao": valores.get("descricao", ""),
                    "ncm": valores.get("ncm"),
                    "unidade": valores.get("unidade") or "un",
                    "quantidade": quantidade,
                    "valorUnitario": numero_br(valores.get("valorUnitario")),
                    "valor": numero_br(valores.get("valor")),
                })
            elif itens and valores.get("descricao"):
                # Descrição que quebrou em mais de uma linha
                itens[-1]["descricao"] = f"{itens[-1]['descricao']} {valores['descricao']}".strip()
    return [i for i in itens if i["descricao"] and i["quantidade"] is not None]


# ---------------------------------------------------------------- leitura

def _verticais(pagina):
    """Bordas verticais (linhas e lados de retângulos) que separam colunas."""
    return [e for e in pagina.edges if e.get("orientation") == "v"]


def _chave_por_posicao(palavras):
    """Dígitos logo abaixo do rótulo 'CHAVE DE ACESSO'. No texto corrido, as duas linhas da chave
    costumam vir misturadas com textos da mesma altura em outras caixas."""
    for linha in _linhas(palavras):
        for celula in _celulas(linha):
            if compacto(celula["text"]) != "CHAVEDEACESSO":
                continue
            abaixo = [p for p in palavras if celula["bottom"] <= p["top"] <= celula["bottom"] + 40
                      and p["x0"] >= celula["x0"] - 20 and re.fullmatch(r"\d{4}|\d{44}", p["text"])]
            digitos = "".join(p["text"] for l in _linhas(abaixo) for p in l)
            if len(digitos) >= 44:
                return chave_nfe.Chave(digitos[:44])
    return None


def palavras_do_pdf(conteudo: bytes):
    try:
        with pdfplumber.open(io.BytesIO(conteudo)) as pdf:
            paginas = [(p.extract_words(extra_attrs=["size"]), _verticais(p)) for p in pdf.pages]
            texto = "\n".join(p.extract_text() or "" for p in pdf.pages)
    except Exception as exc:
        raise NotaFiscalErro(f"Não foi possível ler o PDF enviado: {exc}")
    if not texto.strip():
        raise NotaFiscalErro(
            "O PDF não tem texto selecionável (provavelmente é um escaneamento ou foto). "
            "Envie o XML da nota ou o PDF gerado pelo emissor."
        )
    return paginas, texto


def ler(paginas, texto) -> dict:
    """Lê os campos e os itens; levanta NotaFiscalErro se não encontrar a tabela de produtos."""
    nota = nota_vazia()
    nota["origem"] = "danfe"
    primeira = paginas[0][0]

    nota["itens"] = _itens(paginas)
    if not nota["itens"]:
        raise NotaFiscalErro("Tabela de produtos do DANFE não encontrada.")

    nome, cnpj = _emitente(primeira)
    nota["fornecedor"], nota["cnpjFornecedor"] = nome, cnpj
    nota["dataEmissao"] = _data(_abaixo_do_rotulo(primeira, ["DATA DE EMISSAO", "DATA DA EMISSAO", "DATA EMISSAO"]))
    nota["valorTotal"] = numero_br(_abaixo_do_rotulo(primeira, ["VALOR TOTAL DA NOTA", "V. TOTAL DA NOTA"]))
    numero = re.search(r"N[º°o]\.?\s*:?\s*(\d[\d.]*)", texto)
    serie = re.search(r"S[ÉE]RIE\s*:?\s*(\d+)", texto, re.IGNORECASE)
    nota["numero"] = (so_digitos(numero.group(1)).lstrip("0") or None) if numero else None
    nota["serie"] = (serie.group(1).lstrip("0") or "0") if serie else None

    chave = _chave_por_posicao(primeira) or chave_nfe.encontrar(texto)
    if chave:
        nota["chaveAcesso"] = chave.numero
        if chave.valida:
            # Impresso vence; a chave preenche o que faltou
            nota["numero"] = nota["numero"] or chave.numero_nota
            nota["serie"] = nota["serie"] or chave.serie
            nota["cnpjFornecedor"] = nota["cnpjFornecedor"] or chave.cnpj
            if nota["numero"] != chave.numero_nota or (cnpj and cnpj != chave.cnpj):
                nota["avisos"].append("Número ou CNPJ impressos não batem com a chave de acesso. Confira os dados.")
        else:
            nota["avisos"].append("A chave de acesso impressa tem dígito verificador inválido. Confira se é uma nota real.")

    conferir_itens(nota, numero_br(_abaixo_do_rotulo(
        primeira, ["VALOR TOTAL PRODUTOS", "VALOR TOTAL DOS PRODUTOS", "V. TOTAL PRODUTOS"])))
    return nota
