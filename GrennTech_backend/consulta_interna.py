from django.urls import Resolver404, resolve
from rest_framework.test import APIRequestFactory, force_authenticate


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
