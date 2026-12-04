import json
from decimal import Decimal

from django.urls import Resolver404, resolve
from rest_framework.test import APIRequestFactory, force_authenticate

from cultura.models import Cultura
from lotePlantio.models import LotePlantio

LIMITE_DE_CARACTERES = 12000
CAMPOS_DO_LOTE = ('codigo', 'cultura_nome', 'mesa', 'estufa_nome', 'area_m2', 'data_plantio', 'data_prevista_colheita',
                  'dias_restantes', 'status_nome', 'expectativa_ajustada', 'unidade_producao', 'manejos_pendentes',
                  'manejo_atrasado')
CAMPOS_DO_INSUMO = ('nome', 'tipo_nome', 'unidade', 'quantidade_atual', 'estoque_minimo', 'abaixo_do_minimo',
                    'validade', 'fornecedor')
CAMPOS_DA_CULTURA = ('nome_cultura', 'categoria_nome', 'tempo_medio_colheita', 'temperatura_minima',
                     'temperatura_maxima', 'umidade_minima', 'umidade_maxima', 'umidade_solo_minima',
                     'umidade_solo_maxima', 'produtividade_media_kg_m2', 'fator_perda_padrao_pct', 'plantas_por_m2',
                     'unidade_base_nome')
CAMPOS_DO_ALERTA = ('mesaIdentificacao', 'parametroNome', 'gravidade', 'mensagem', 'valorLido', 'faixaEsperada',
                    'acaoSugerida', 'status', 'dataHora', 'normalizadoEm', 'simulado')
CAMPOS_DA_LEITURA = ('mesa_identificacao', 'data_registro', 'temperatura', 'umidade', 'umidade_solo', 'luminosidade',
                     'co2', 'ph', 'simulado', 'avaliacao')
CAMPOS_DA_ORDEM = ('lote_codigo', 'cultura_nome', 'mesa', 'status_nome', 'data_prevista', 'esperado',
                   'colhido_ate_agora', 'unidade', 'encerrada_em', 'perda_pct')


class ConsultaNegada(Exception):
    pass


def consultar(usuario, caminho, **parametros):
    parametros = {chave: valor for chave, valor in parametros.items() if valor not in (None, '')}
    try:
        rota = resolve(caminho)
    except Resolver404:
        raise ConsultaNegada(f'Rota {caminho} não existe.')
    requisicao = APIRequestFactory().get(caminho, parametros)
    force_authenticate(requisicao, user=usuario)
    resposta = rota.func(requisicao, *rota.args, **rota.kwargs)
    if resposta.status_code == 403:
        raise ConsultaNegada('O cargo de quem perguntou não tem acesso a esta informação.')
    if resposta.status_code >= 400:
        dados = getattr(resposta, 'data', None) or {}
        mensagem = dados.get('error') or dados.get('detail') if isinstance(dados, dict) else None
        raise ConsultaNegada(str(mensagem or dados or f'Erro {resposta.status_code} na consulta.'))
    return resposta.data


def resumir(registros, campos):
    return [{campo: registro.get(campo) for campo in campos if campo in registro} for registro in registros]


def para_texto(dados):
    texto = json.dumps(dados, ensure_ascii=False, default=lambda v: float(v) if isinstance(v, Decimal) else str(v))
    if len(texto) > LIMITE_DE_CARACTERES:
        return texto[:LIMITE_DE_CARACTERES] + ' ... (resultado cortado: refine a consulta com filtros)'
    return texto


def id_da_cultura(nome):
    if not nome:
        return None
    cultura = (Cultura.objects.filter(nome_cultura__iexact=nome).first()
               or Cultura.objects.filter(nome_cultura__icontains=nome).first())
    if cultura is None:
        nomes = ', '.join(Cultura.objects.order_by('nome_cultura').values_list('nome_cultura', flat=True))
        raise ConsultaNegada(f'Cultura "{nome}" não encontrada. Cadastradas: {nomes}.')
    return cultura.pk


def id_do_lote(codigo):
    lote = LotePlantio.objects.filter(codigo__iexact=(codigo or '').strip()).first()
    if lote is None:
        raise ConsultaNegada(f'Lote "{codigo}" não encontrado. Use o código, por exemplo ALF-2026-0015.')
    return lote.pk
