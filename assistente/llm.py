import logging
import re
from dataclasses import dataclass, field

import httpx2
from django.conf import settings
from django.utils import timezone
from google import genai
from google.genai import errors, types

from funcionarios.permissoes import eh_admin, eh_gestor
from .ferramentas import ferramentas_para

logger = logging.getLogger(__name__)

MAXIMO_DE_RODADAS = 8
MARCACAO_DE_NEGRITO = re.compile(r'\*\*|__')
MARCADOR_DE_LISTA = re.compile(r'^(\s*)\* ', re.MULTILINE)
MARCADOR_DE_TITULO = re.compile(r'^#{1,6}\s*', re.MULTILINE)
TEMPO_MAXIMO_MS = 20000
TENTATIVAS_POR_MODELO = 2
SEM_CREDENCIAL = ('O assistente não está configurado neste servidor (credencial do modelo de linguagem ausente ou '
                  'inválida).')
FORA_DO_AR = 'O serviço do modelo de linguagem não respondeu agora. Tente de novo em instantes.'
MOTIVOS_DE_BLOQUEIO = (types.FinishReason.SAFETY, types.FinishReason.PROHIBITED_CONTENT, types.FinishReason.BLOCKLIST,
                       types.FinishReason.SPII)

INSTRUCOES = """Você é o assistente da GreenTech, um sistema de gestão de estufas hidropônicas e de solo. Responde \
perguntas da equipe da estufa sobre produção, lotes, manejo, colheitas, estoque de insumos e de produto colhido, \
sensores, alertas e irrigação.

Como responder:
- Use as ferramentas para buscar os dados. Não invente números, datas, lotes nem nomes: se a informação não veio de \
uma ferramenta, diga que não encontrou.
- Você só consulta. Não lança, altera nem exclui nada. Quando a pessoa quiser fazer algo (plantar, aplicar manejo, \
colher, resolver alerta, acionar válvula), diga em qual tela do sistema ela faz isso.
- Se uma ferramenta disser que o cargo não tem acesso, explique isso com educação e não tente contornar.
- Leituras e válvulas marcadas como simuladas vêm de sensores simulados; mencione isso quando for relevante.
- Responda em português do Brasil, de forma curta e direta, em texto simples: sem markdown, sem asteriscos e sem \
títulos. Para listas, comece cada item com "- ". Dê unidades (kg, un, m², °C, %) e datas no formato DD/MM.
- Sugestões são sugestões: deixe claro que a decisão é de quem opera a estufa."""


class AssistenteIndisponivel(Exception):
    pass


@dataclass
class Resposta:
    texto: str
    consultas: list = field(default_factory=list)


def _cargo(usuario):
    if eh_admin(usuario):
        return 'administrador'
    if eh_gestor(usuario):
        return 'gerente'
    grupo = usuario.groups.first()
    return grupo.name if grupo else 'sem cargo definido'


def _contexto(usuario):
    hoje = timezone.localdate()
    nome = usuario.get_full_name() or usuario.get_username()
    return f'Hoje é {hoje:%d/%m/%Y}. Quem pergunta: {nome}, cargo {_cargo(usuario)}.'


def _texto_simples(texto):
    texto = MARCACAO_DE_NEGRITO.sub('', texto)
    texto = MARCADOR_DE_LISTA.sub(r'\1- ', texto)
    return MARCADOR_DE_TITULO.sub('', texto).strip()


def _historico(historico):
    mensagens = []
    for item in historico:
        papel = 'user' if item['papel'] == 'usuario' else 'model'
        if not mensagens and papel == 'model':
            continue
        mensagens.append(types.Content(role=papel, parts=[types.Part(text=item['texto'])]))
    return mensagens


def _modelos():
    return list(dict.fromkeys(m for m in (settings.ASSISTENTE_MODELO, settings.ASSISTENTE_MODELO_RESERVA) if m))


def _sobrecarregado(erro):
    return isinstance(erro, errors.ServerError) or erro.code in (404, 429)


def _indisponivel(erro):
    if isinstance(erro, errors.ClientError) and (erro.code in (401, 403) or 'API key' in str(erro)):
        return AssistenteIndisponivel(SEM_CREDENCIAL)
    if erro.code == 429:
        return AssistenteIndisponivel('O assistente recebeu perguntas demais em pouco tempo. Tente de novo em '
                                      'instantes.')
    return AssistenteIndisponivel(FORA_DO_AR)


def _perguntar(cliente, configuracao, consultadas, historico, mensagem):
    modelos = _modelos()
    for posicao, modelo in enumerate(modelos):
        consultadas.clear()
        try:
            conversa = cliente.chats.create(model=modelo, config=configuracao, history=_historico(historico))
            return conversa.send_message(mensagem)
        except errors.APIError as erro:
            logger.warning('Assistente: %s falhou (%s %s).', modelo, erro.code, erro.status)
            if posicao == len(modelos) - 1 or not _sobrecarregado(erro):
                raise _indisponivel(erro) from erro
        except httpx2.HTTPError as erro:
            logger.warning('Assistente: %s sem conexão (%s).', modelo, type(erro).__name__)
            if posicao == len(modelos) - 1:
                raise AssistenteIndisponivel(FORA_DO_AR) from erro


def responder(usuario, mensagem, historico=()):
    consultadas = []
    try:
        cliente = genai.Client(http_options=types.HttpOptions(
            timeout=TEMPO_MAXIMO_MS, retry_options=types.HttpRetryOptions(attempts=TENTATIVAS_POR_MODELO)))
    except ValueError as erro:
        raise AssistenteIndisponivel(SEM_CREDENCIAL) from erro
    configuracao = types.GenerateContentConfig(
        system_instruction=f'{INSTRUCOES}\n\n{_contexto(usuario)}',
        tools=ferramentas_para(usuario, consultadas),
        automatic_function_calling=types.AutomaticFunctionCallingConfig(maximum_remote_calls=MAXIMO_DE_RODADAS),
    )
    resposta = _perguntar(cliente, configuracao, consultadas, historico, mensagem)

    candidatos = resposta.candidates or []
    motivo = candidatos[0].finish_reason if candidatos else None
    if not candidatos or motivo in MOTIVOS_DE_BLOQUEIO:
        return Resposta('Não posso ajudar com esse pedido. Posso responder sobre a produção, o estoque, os sensores '
                        'e a irrigação da estufa.', list(dict.fromkeys(consultadas)))
    partes = (candidatos[0].content.parts if candidatos[0].content else None) or []
    texto = _texto_simples(''.join(parte.text for parte in partes if parte.text and not parte.thought))
    if not texto:
        texto = 'Não consegui montar uma resposta agora. Tente perguntar de outro jeito.'
    return Resposta(texto, list(dict.fromkeys(consultadas)))
