"""
Previsão de safra: quanto cada lote em cultivo vai render e em que dias a colheita deve acontecer.

Aprende com as ordens de colheita encerradas. Para cada uma, o sistema compara:
- aproveitamento: colhido / esperado pela ficha (já sem as perdas registradas no cultivo);
- atraso: dias entre a data prevista pela ficha e a primeira colheita (negativo = adiantou);
- janela: dias entre a primeira e a última colheita (morango e tomate colhem por semanas).

Modelos, do mais ao menos informado:
- floresta aleatória (scikit-learn) para o aproveitamento e outra para o atraso, quando há histórico suficiente
  e a do aproveitamento erra menos que a média da cultura numa validação cruzada. Características: a cultura,
  a faixa de temperatura da ficha (assim culturas de clima ameno aprendem juntas que o verão rende menos), a
  época do plantio (dia do ano em seno e cosseno, para dezembro ficar perto de janeiro) e a área. A faixa
  provável vem dos erros que a floresta cometeu na validação cruzada (percentis 10 e 90 do erro);
- média histórica da cultura (últimos lotes encerrados), com pouco histórico;
- perda padrão da ficha técnica, sem nenhum histórico.
A janela de colheita é da cultura (morango colhe por semanas, alface num dia): mediana do histórico dela.

O modelo é treinado na primeira consulta e reaproveitado até uma ordem nova ser encerrada.
"""
import logging
import math
import threading
from collections import defaultdict
from dataclasses import asdict, dataclass
from datetime import date, timedelta
from decimal import Decimal

from django.db.models import Count, Max, Min, Sum
from django.utils import timezone

from cultura.models import Cultura
from GrennTech_backend.regras import RegraDeNegocio
from .models import STATUS_EM_CULTIVO, LotePlantio

logger = logging.getLogger(__name__)

MIN_AMOSTRAS_MODELO = 20      # colheitas encerradas (todas as culturas) para treinar a floresta
MIN_AMOSTRAS_CULTURA = 3      # a cultura precisa aparecer pelo menos isso no treino para usar a floresta
LOTES_NA_MEDIA = 10           # a média histórica usa os últimos lotes encerrados da cultura
APROVEITAMENTO_MIN, APROVEITAMENTO_MAX = 0.3, 1.3
FAIXA_SEM_HISTORICO = 0.10    # sem histórico, a faixa é a estimativa da ficha ± 10 pontos
PERCENTIS_FAIXA = (10, 90)
HORIZONTE_DIAS = 365


class Origem:
    MODELO = 'modelo'
    HISTORICO = 'historico'
    FICHA = 'ficha'


NOMES_ORIGEM = {
    Origem.MODELO: 'Floresta aleatória',
    Origem.HISTORICO: 'Média histórica da cultura',
    Origem.FICHA: 'Perda padrão da ficha técnica',
}


@dataclass
class Amostra:
    cultura_id: int
    temperatura_minima: float
    temperatura_maxima: float
    data_plantio: date
    area_m2: float
    aproveitamento: float
    atraso_dias: int
    janela_dias: int


@dataclass
class Rendimento:
    """Previsão para um plantio: frações do esperado pela ficha e deslocamento das datas."""
    aproveitamento: float
    minimo: float
    maximo: float
    atraso_dias: int
    janela_dias: int
    origem: str
    amostras: int           # colheitas da cultura que embasam a previsão

    def como_dict(self):
        return asdict(self)


def _limitar(valor):
    return min(max(float(valor), APROVEITAMENTO_MIN), APROVEITAMENTO_MAX)


def _percentil(valores, p):
    ordenados = sorted(valores)
    if len(ordenados) == 1:
        return ordenados[0]
    posicao = (len(ordenados) - 1) * p / 100
    baixo = math.floor(posicao)
    alto = min(baixo + 1, len(ordenados) - 1)
    return ordenados[baixo] + (ordenados[alto] - ordenados[baixo]) * (posicao - baixo)


def _mediana(valores):
    return _percentil(valores, 50) if valores else 0


def historico() -> list[Amostra]:
    """Uma amostra por ordem de colheita encerrada (mais antigas primeiro)."""
    from colheita.models import OrdemColheita  # colheita importa lotePlantio

    ordens = (OrdemColheita.objects.filter(status=OrdemColheita.Status.REALIZADA)
              .select_related('lote__cultura_id')
              .annotate(total=Sum('colheitas__quantidade_colhida'), primeira=Min('colheitas__data_colheita'),
                        ultima=Max('colheitas__data_colheita'))
              .order_by('encerrada_em', 'id'))
    amostras = []
    for ordem in ordens:
        lote = ordem.lote
        esperado = lote.expectativa_producao - lote.perda_acumulada
        colhido = ordem.colhido if ordem.colhido is not None else ordem.total
        if esperado <= 0 or not colhido or ordem.primeira is None:
            continue
        cultura = lote.cultura_id
        amostras.append(Amostra(
            cultura_id=cultura.pk, temperatura_minima=float(cultura.temperatura_minima),
            temperatura_maxima=float(cultura.temperatura_maxima), data_plantio=lote.data_plantio, area_m2=float(lote.area_m2),
            aproveitamento=_limitar(colhido / esperado),
            atraso_dias=(ordem.primeira - lote.data_prevista_colheita).days,
            janela_dias=(ordem.ultima - ordem.primeira).days,
        ))
    return amostras


def _caracteristicas(culturas, cultura_id, temp_min, temp_max, data_plantio, area_m2):
    """Cultura (one-hot), faixa de temperatura da ficha, época do plantio (seno e cosseno do dia do ano)
    e área (log)."""
    angulo = 2 * math.pi * data_plantio.timetuple().tm_yday / 365.25
    return ([1.0 if c == cultura_id else 0.0 for c in culturas]
            + [float(temp_min), float(temp_max), math.sin(angulo), math.cos(angulo), math.log1p(float(area_m2))])


def _media_da_cultura(amostras):
    """Aproveitamento ponderado dos últimos lotes (o mesmo critério de antes da floresta)."""
    recentes = amostras[-LOTES_NA_MEDIA:]
    return sum(a.aproveitamento for a in recentes) / len(recentes)


def aproveitamento_por_cultura() -> dict[int, dict]:
    """Quanto cada cultura entrega do que a ficha promete (colhido ÷ esperado), nas últimas colheitas
    encerradas: a mesma média que a previsão usa quando ainda não há floresta. Compara culturas de peso e
    unidade diferentes na mesma régua."""
    por_cultura = defaultdict(list)
    for amostra in historico():
        por_cultura[amostra.cultura_id].append(amostra)
    return {cultura_id: {'aproveitamento': round(_media_da_cultura(amostras), 4),
                         'colheitas': min(len(amostras), LOTES_NA_MEDIA),
                         'total_colheitas': len(amostras)}
            for cultura_id, amostras in por_cultura.items()}


class Preditor:
    def __init__(self, amostras: list[Amostra]):
        self.amostras = amostras
        self.por_cultura = defaultdict(list)
        for amostra in amostras:
            self.por_cultura[amostra.cultura_id].append(amostra)
        self.culturas = sorted(self.por_cultura)
        self.floresta = None          # aproveitamento
        self.floresta_atraso = None
        self.residuos = []            # real - previsto na validação cruzada (calibra a faixa)
        self.metricas = {'amostras': len(amostras), 'culturas_com_historico': len(self.culturas),
                         'mae_modelo': None, 'mae_media': None, 'treinado_em': timezone.now(),
                         'motivo': ''}
        if len(amostras) < MIN_AMOSTRAS_MODELO:
            self.metricas['motivo'] = (f'Histórico curto ({len(amostras)} colheitas encerradas); a floresta é '
                                       f'treinada a partir de {MIN_AMOSTRAS_MODELO}.')
            return
        try:
            self._treinar()
        except Exception as erro:  # scikit-learn ausente ou ajuste que falha: segue com a média
            logger.warning('Previsão de safra sem floresta: %s', erro)
            self.metricas['motivo'] = 'Não foi possível treinar a floresta; usando a média da cultura.'

    def _matrizes(self, amostras):
        import numpy as np
        X = np.array([_caracteristicas(self.culturas, a.cultura_id, a.temperatura_minima, a.temperatura_maxima,
                                       a.data_plantio, a.area_m2) for a in amostras])
        return X, np.array([a.aproveitamento for a in amostras]), np.array([a.atraso_dias for a in amostras], dtype=float)

    @staticmethod
    def _nova_floresta():
        from sklearn.ensemble import RandomForestRegressor
        # Folhas com pelo menos 3 colheitas: com pouco dado, árvores rasas generalizam melhor
        return RandomForestRegressor(n_estimators=200, min_samples_leaf=3, random_state=2026)

    def _treinar(self):
        import numpy as np
        from sklearn.model_selection import KFold

        X, y, atrasos = self._matrizes(self.amostras)
        culturas = np.array([a.cultura_id for a in self.amostras])
        residuos, erros_media = [], []
        # Validação cruzada: a floresta só é usada se errar menos que a média da cultura em dados que não viu
        for treino, teste in KFold(n_splits=5, shuffle=True, random_state=2026).split(X):
            floresta = self._nova_floresta().fit(X[treino], y[treino])
            residuos += list(y[teste] - floresta.predict(X[teste]))
            geral = y[treino].mean()
            for i in teste:
                da_cultura = y[treino][culturas[treino] == culturas[i]]
                erros_media.append(abs((da_cultura.mean() if len(da_cultura) else geral) - y[i]))
        mae_modelo, mae_media = float(np.mean(np.abs(residuos))), float(np.mean(erros_media))
        self.metricas.update(mae_modelo=round(mae_modelo, 4), mae_media=round(mae_media, 4))
        if mae_modelo >= mae_media:
            self.metricas['motivo'] = 'A floresta não errou menos que a média da cultura na validação; usando a média.'
            return
        self.residuos = [float(r) for r in residuos]
        self.floresta = self._nova_floresta().fit(X, y)
        self.floresta_atraso = self._nova_floresta().fit(X, atrasos)

    def _pela_ficha(self, cultura: Cultura) -> Rendimento:
        fator = 1 - float(cultura.fator_perda_padrao_pct or 0) / 100
        return Rendimento(_limitar(fator), _limitar(fator - FAIXA_SEM_HISTORICO), _limitar(min(fator + FAIXA_SEM_HISTORICO, 1)),
                          0, 0, Origem.FICHA, 0)

    def _pela_media(self, amostras) -> Rendimento:
        valores = [a.aproveitamento for a in amostras]
        media = _media_da_cultura(amostras)
        if len(valores) >= MIN_AMOSTRAS_CULTURA:
            minimo, maximo = (_percentil(valores, p) for p in PERCENTIS_FAIXA)
        else:
            minimo, maximo = media - FAIXA_SEM_HISTORICO, media + FAIXA_SEM_HISTORICO
        return Rendimento(_limitar(media), _limitar(min(minimo, media)), _limitar(max(maximo, media)),
                          round(_mediana([a.atraso_dias for a in amostras])),
                          max(round(_mediana([a.janela_dias for a in amostras])), 0), Origem.HISTORICO, len(amostras))

    def prever(self, cultura: Cultura, data_plantio: date, area_m2) -> Rendimento:
        amostras = self.por_cultura.get(cultura.pk, [])
        if not amostras:
            return self._pela_ficha(cultura)
        if self.floresta is None or len(amostras) < MIN_AMOSTRAS_CULTURA:
            return self._pela_media(amostras)
        import numpy as np
        x = np.array([_caracteristicas(self.culturas, cultura.pk, cultura.temperatura_minima,
                                       cultura.temperatura_maxima, data_plantio, area_m2)])
        aproveitamento = float(self.floresta.predict(x)[0])
        minimo, maximo = (aproveitamento + _percentil(self.residuos, p) for p in PERCENTIS_FAIXA)
        return Rendimento(_limitar(aproveitamento), _limitar(min(minimo, aproveitamento)),
                          _limitar(max(maximo, aproveitamento)), round(float(self.floresta_atraso.predict(x)[0])),
                          max(round(_mediana([a.janela_dias for a in amostras])), 0), Origem.MODELO, len(amostras))

    def descricao(self) -> dict:
        origem = Origem.MODELO if self.floresta is not None else (Origem.HISTORICO if self.amostras else Origem.FICHA)
        return {**self.metricas, 'origem': origem, 'origem_nome': NOMES_ORIGEM[origem]}


_cache = {'assinatura': None, 'preditor': None}
_trava = threading.Lock()


def _assinatura():
    from colheita.models import OrdemColheita
    return tuple(OrdemColheita.objects.filter(status=OrdemColheita.Status.REALIZADA)
                 .aggregate(n=Count('id'), ultima=Max('id'), quando=Max('encerrada_em')).values())


def preditor() -> Preditor:
    """Preditor treinado com o histórico atual (refeito quando uma ordem é encerrada)."""
    assinatura = _assinatura()
    with _trava:
        if _cache['assinatura'] != assinatura:
            _cache.update(assinatura=assinatura, preditor=Preditor(historico()))
        return _cache['preditor']


# ---------------------------------------------------------------- previsão por lote e por período

def colhido_em_andamento(lotes) -> dict[int, Decimal]:
    """{lote_id: total já colhido na ordem pendente} (colheita parcial em andamento)."""
    from colheita.models import Colheita
    linhas = (Colheita.objects.filter(lote_id__in=[lote.pk for lote in lotes], ordem__status='PENDENTE')
              .values('lote_id').annotate(total=Sum('quantidade_colhida')))
    return {linha['lote_id']: linha['total'] for linha in linhas}


def _arredondar(valor, unidade):
    return round(valor) if unidade == Cultura.UnidadeBase.UN else round(valor, 3)


def previsao_do_lote(lote: LotePlantio, preditor_: Preditor, hoje: date, colhido=Decimal(0)) -> dict:
    """Total previsto (com faixa), o que ainda falta colher e os dias em que a colheita deve acontecer."""
    rendimento = preditor_.prever(lote.cultura_id, lote.data_plantio, lote.area_m2)
    esperado = float(max(lote.expectativa_producao - lote.perda_acumulada, Decimal(0)))
    colhido = float(colhido or 0)
    inicio = lote.data_prevista_colheita + timedelta(days=rendimento.atraso_dias)
    fim = inicio + timedelta(days=rendimento.janela_dias)
    # O que falta colher se distribui do dia de hoje (se a colheita já devia ter começado) até o fim da janela
    inicio_restante = max(inicio, hoje)
    fim_restante = max(fim, inicio_restante)
    unidade = lote.unidade_producao

    def restante(fracao):
        return max(esperado * fracao - colhido, 0.0)

    return {
        'lote_id': lote.pk, 'codigo': lote.codigo, 'cultura_id': lote.cultura_id_id,
        'cultura_nome': lote.cultura_id.nome_cultura, 'mesa': lote.mesa_id.identificacao, 'unidade': unidade,
        'status': lote.status, 'data_prevista_ficha': lote.data_prevista_colheita,
        'inicio': inicio, 'fim': fim, 'inicio_restante': inicio_restante, 'fim_restante': fim_restante,
        'total': _arredondar(esperado * rendimento.aproveitamento, unidade),
        'total_minimo': _arredondar(esperado * rendimento.minimo, unidade),
        'total_maximo': _arredondar(esperado * rendimento.maximo, unidade),
        'colhido': _arredondar(colhido, unidade),
        # Sem arredondar: o calendário reparte por dia e arredonda só a soma
        'restante': restante(rendimento.aproveitamento), 'restante_minimo': restante(rendimento.minimo),
        'restante_maximo': restante(rendimento.maximo),
        'rendimento': rendimento.como_dict(),
    }


def previsoes_em_cultivo(hoje: date, cultura=None) -> list[dict]:
    lotes = LotePlantio.objects.filter(status__in=STATUS_EM_CULTIVO).select_related('cultura_id', 'mesa_id')
    if cultura is not None:
        lotes = lotes.filter(cultura_id=cultura)
    lotes = list(lotes.order_by('data_prevista_colheita', 'id'))
    colhidos = colhido_em_andamento(lotes)
    modelo = preditor()
    return [previsao_do_lote(lote, modelo, hoje, colhidos.get(lote.pk)) for lote in lotes]


def _por_dia(previsao, chave):
    """Quanto do restante cai em cada dia da janela (repartido igualmente)."""
    dias = (previsao['fim_restante'] - previsao['inicio_restante']).days + 1
    por_dia = previsao[chave] / dias
    return {previsao['inicio_restante'] + timedelta(days=i): por_dia for i in range(dias)}


def ate(previsao, chave, data: date) -> float:
    """Parte do restante do lote que já terá sido colhida até a data (inclusive)."""
    return sum(v for dia, v in _por_dia(previsao, chave).items() if dia <= data)


def safra(hoje: date, semanas=8, cultura=None) -> dict:
    """Previsão por semana e por cultura (cada cultura na própria unidade, kg ou unidade), com a faixa."""
    previsoes = previsoes_em_cultivo(hoje, cultura)
    inicio_semana = hoje - timedelta(days=hoje.weekday())  # semanas de segunda a domingo
    periodos = [(inicio_semana + timedelta(weeks=i), inicio_semana + timedelta(weeks=i, days=6)) for i in range(semanas)]
    por_cultura = {}
    for p in previsoes:
        linha = por_cultura.setdefault(p['cultura_id'], {
            'cultura_id': p['cultura_id'], 'cultura_nome': p['cultura_nome'], 'unidade': p['unidade'],
            'semanas': [[0.0, 0.0, 0.0] for _ in periodos]})
        curvas = [_por_dia(p, chave) for chave in ('restante', 'restante_minimo', 'restante_maximo')]
        for i, (de, ate_) in enumerate(periodos):
            for j, curva in enumerate(curvas):
                linha['semanas'][i][j] += sum(v for dia, v in curva.items() if de <= dia <= ate_)
    culturas = []
    for linha in sorted(por_cultura.values(), key=lambda l: l['cultura_nome']):
        unidade = linha['unidade']
        semanas_ = [{'esperado': _arredondar(e, unidade), 'minimo': _arredondar(mi, unidade),
                     'maximo': _arredondar(ma, unidade)} for e, mi, ma in linha['semanas']]
        culturas.append({**{k: linha[k] for k in ('cultura_id', 'cultura_nome', 'unidade')}, 'semanas': semanas_,
                         'total': _arredondar(sum(e for e, _, _ in linha['semanas']), unidade)})
    for p in previsoes:
        for chave in ('restante', 'restante_minimo', 'restante_maximo'):
            p[chave] = _arredondar(p[chave], p['unidade'])
    return {'modelo': preditor().descricao(), 'semanas': [{'inicio': de, 'fim': ate_} for de, ate_ in periodos],
            'culturas': culturas, 'lotes': previsoes}


def previsao_por_janela(hoje: date, janelas=(7, 15, 30)) -> dict:
    """Quanto deve ser colhido nos próximos N dias, somando kg com kg e unidade com unidade."""
    previsoes = previsoes_em_cultivo(hoje)
    resultado = {}
    for dias in janelas:
        limite = hoje + timedelta(days=dias)
        soma = {'KG': 0.0, 'UN': 0.0}
        for p in previsoes:
            soma[p['unidade']] += ate(p, 'restante', limite)
        resultado[str(dias)] = {unidade: _arredondar(valor, unidade) for unidade, valor in soma.items()}
    return resultado


# ---------------------------------------------------------------- disponibilidade ("o cliente quer 10 kg")

class Situacao:
    EM_ESTOQUE = 'EM_ESTOQUE'          # o estoque já cobre
    GARANTIDO = 'GARANTIDO'            # estoque + colheita no cenário pessimista cobrem
    PROVAVEL = 'PROVAVEL'              # cobre se a colheita vier dentro do esperado
    INSUFICIENTE = 'INSUFICIENTE'


def em_estoque(cultura: Cultura) -> float:
    """Produto colhido em estoque, convertido para a unidade da cultura (embalagens × conteúdo + a granel)."""
    from estoque.models import ProdutoEstoque
    total = 0.0
    for produto in ProdutoEstoque.objects.filter(cultura=cultura, saldo__gt=0).select_related('unidade_venda'):
        por_embalagem = float(produto.unidade_venda.quantidade_base) if produto.unidade_venda else 1.0
        total += float(produto.saldo) * por_embalagem
    return total


def _primeira_data(base, previsoes, chave, quantidade, hoje):
    """Primeiro dia em que estoque + colheita acumulada alcançam a quantidade (None se não alcança)."""
    if base >= quantidade - 1e-9:
        return hoje
    por_dia = defaultdict(float)
    for p in previsoes:
        for dia, valor in _por_dia(p, chave).items():
            por_dia[dia] += valor
    acumulado = base
    for dia in sorted(por_dia):
        acumulado += por_dia[dia]
        if acumulado >= quantidade - 1e-9:
            return max(dia, hoje)
    return None


def disponibilidade(cultura: Cultura, quantidade, data: date, hoje: date, unidade_venda=None) -> dict:
    quantidade = float(quantidade)
    if quantidade <= 0:
        raise RegraDeNegocio('Informe a quantidade pedida.')
    if data < hoje:
        raise RegraDeNegocio('A data de entrega não pode estar no passado.')
    if data > hoje + timedelta(days=HORIZONTE_DIAS):
        raise RegraDeNegocio(f'A previsão alcança no máximo {HORIZONTE_DIAS} dias.')
    if unidade_venda is not None:
        if unidade_venda.cultura_id != cultura.pk:
            raise RegraDeNegocio(f'A embalagem "{unidade_venda.nome}" não é de {cultura}.')
        quantidade_base = quantidade * float(unidade_venda.quantidade_base)
    else:
        quantidade_base = quantidade

    unidade = cultura.unidade_base
    estoque = em_estoque(cultura)
    previsoes = previsoes_em_cultivo(hoje, cultura)
    esperado = sum(ate(p, 'restante', data) for p in previsoes)
    minimo = sum(ate(p, 'restante_minimo', data) for p in previsoes)
    if estoque >= quantidade_base - 1e-9:
        situacao = Situacao.EM_ESTOQUE
    elif estoque + minimo >= quantidade_base - 1e-9:
        situacao = Situacao.GARANTIDO
    elif estoque + esperado >= quantidade_base - 1e-9:
        situacao = Situacao.PROVAVEL
    else:
        situacao = Situacao.INSUFICIENTE

    lotes = []
    for p in previsoes:
        contribui, contribui_minimo = ate(p, 'restante', data), ate(p, 'restante_minimo', data)
        if contribui > 0 or p['inicio_restante'] <= data + timedelta(days=60):
            lotes.append({k: p[k] for k in ('lote_id', 'codigo', 'mesa', 'inicio_restante', 'fim_restante', 'status')}
                         | {'ate_a_data': _arredondar(contribui, unidade),
                            'ate_a_data_minimo': _arredondar(contribui_minimo, unidade),
                            'restante': _arredondar(p['restante'], unidade)})
    return {
        'cultura_id': cultura.pk, 'cultura_nome': cultura.nome_cultura, 'unidade': unidade, 'data': data,
        'quantidade_pedida': quantidade, 'unidade_venda': unidade_venda.nome if unidade_venda else None,
        'quantidade_base': _arredondar(quantidade_base, unidade),
        'em_estoque': _arredondar(estoque, unidade),
        'colheita_ate_a_data': _arredondar(esperado, unidade),
        'colheita_ate_a_data_minimo': _arredondar(minimo, unidade),
        'disponivel_esperado': _arredondar(estoque + esperado, unidade),
        'disponivel_minimo': _arredondar(estoque + minimo, unidade),
        'falta': _arredondar(max(quantidade_base - estoque - esperado, 0), unidade),
        'situacao': situacao,
        'data_possivel': _primeira_data(estoque, previsoes, 'restante', quantidade_base, hoje),
        'data_garantida': _primeira_data(estoque, previsoes, 'restante_minimo', quantidade_base, hoje),
        'lotes': lotes,
        'modelo': preditor().descricao(),
    }
