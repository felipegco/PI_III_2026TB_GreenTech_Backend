import json
from types import SimpleNamespace
from unittest import mock

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.test import TestCase, override_settings
from google.genai import errors, types
from rest_framework.test import APITestCase

from assistente.ferramentas import ferramentas_para
from cultura.models import Cultura
from estufa.models import Estufa
from lotePlantio.fabricas import lote_de_teste
from mesa.models import Mesa

URL = '/api/ia/chat-assistant/'
FICHA = {'tempo_medio_colheita': 45, 'temperatura_minima': 15, 'temperatura_maxima': 24, 'umidade_minima': 55,
         'umidade_maxima': 85, 'espacamento_entre_plantas_cm': 25, 'espacamento_entre_linhas_cm': 25,
         'produtividade_media_kg_m2': 3}


def usuario(nome, cargo):
    pessoa = get_user_model().objects.create_user(nome, password='x', first_name=nome.title())
    pessoa.groups.add(Group.objects.get_or_create(name=cargo)[0])
    return pessoa


def resposta_do_modelo(*textos, motivo=types.FinishReason.STOP):
    partes = [types.Part(text='pensando', thought=True)] + [types.Part(text=texto) for texto in textos]
    candidato = types.Candidate(content=types.Content(role='model', parts=partes), finish_reason=motivo)
    return types.GenerateContentResponse(candidates=[candidato])


class ModeloFalso:
    def __init__(self, final=None, erro=None, ferramentas_a_chamar=(), erros_por_modelo=None):
        self.final, self.erro, self.ferramentas_a_chamar = final, erro, ferramentas_a_chamar
        self.erros_por_modelo = erros_por_modelo or {}
        self.parametros, self.mensagem, self.modelos_tentados = None, None, []
        self.chats = SimpleNamespace(create=self.create)

    def create(self, **parametros):
        self.parametros = parametros
        return SimpleNamespace(send_message=self.send_message)

    def send_message(self, mensagem):
        self.mensagem = mensagem
        modelo = self.parametros['model']
        self.modelos_tentados.append(modelo)
        ferramentas = {f.__name__: f for f in self.parametros['config'].tools}
        for nome, entrada in self.ferramentas_a_chamar:
            ferramentas[nome](**entrada)
        erro = self.erros_por_modelo.get(modelo, self.erro)
        if erro:
            raise erro
        return self.final


class FerramentasTests(TestCase):
    def setUp(self):
        self.operador = usuario('operador', 'operador')
        self.gerente = usuario('gerente', 'gerente')
        estufa = Estufa.objects.create(nome_setor='Estufa A', tipo_cultivo='Hidroponia', area_m2=100)
        self.mesa = Mesa.objects.create(estufa=estufa, identificacao='A1', area_m2=20)
        self.cultura = Cultura.objects.create(nome_cultura='Alface Crespa', **FICHA)
        self.lote = lote_de_teste(self.cultura, self.mesa)

    def ferramenta(self, pessoa, nome, consultadas=None):
        return next(f for f in ferramentas_para(pessoa, consultadas if consultadas is not None else [])
                    if f.__name__ == nome)

    def test_todas_as_ferramentas_so_leem_pela_api(self):
        nomes = [f.__name__ for f in ferramentas_para(self.gerente, [])]
        self.assertEqual(len(nomes), 16)
        self.assertEqual(len(set(nomes)), 16)

    def test_lotes_trazem_so_os_campos_resumidos(self):
        consultadas = []
        lotes = json.loads(self.ferramenta(self.operador, 'listar_lotes', consultadas)(busca='alface'))
        self.assertEqual([l['codigo'] for l in lotes], [self.lote.codigo])
        self.assertNotIn('previsao', lotes[0])
        self.assertEqual(lotes[0]['mesa'], 'A1')
        self.assertEqual(consultadas, ['listar_lotes'])

    def test_lote_e_cultura_pelo_nome(self):
        manejos = json.loads(self.ferramenta(self.operador, 'manejos_do_lote')(codigo=self.lote.codigo.lower()))
        self.assertIn('pendentes', manejos)
        resposta = self.ferramenta(self.operador, 'manejos_do_lote')(codigo='XYZ-1')
        self.assertIn('Lote "XYZ-1" não encontrado', resposta)
        resposta = self.ferramenta(self.operador, 'previsao_de_safra')(cultura='Jabuticaba')
        self.assertIn('Cadastradas: Alface Crespa', resposta)

    def test_auditoria_respeita_o_cargo(self):
        negada = self.ferramenta(self.operador, 'historico_de_auditoria')()
        self.assertEqual(negada, 'Não foi possível consultar: O cargo de quem perguntou não tem acesso a esta '
                                 'informação.')
        permitida = self.ferramenta(self.gerente, 'historico_de_auditoria')()
        self.assertIsInstance(json.loads(permitida), list)

    def test_erro_de_validacao_vira_texto_para_o_modelo(self):
        resposta = self.ferramenta(self.operador, 'disponibilidade_para_venda')(
            cultura='Alface', quantidade=10, data='amanhã')
        self.assertTrue(resposta.startswith('Não foi possível consultar:'))


@override_settings(ASSISTENTE_MODELO='modelo-de-teste', ASSISTENTE_MODELO_RESERVA='modelo-reserva')
class ChatAssistenteTests(APITestCase):
    def setUp(self):
        self.operador = usuario('rafael', 'operador')
        self.client.force_authenticate(self.operador)

    def perguntar(self, modelo, **corpo):
        with mock.patch('assistente.llm.genai.Client', return_value=modelo):
            return self.client.post(URL, {'mensagem': 'Quantos lotes estão em cultivo?', **corpo}, format='json')

    def test_exige_login_e_mensagem(self):
        self.client.force_authenticate(None)
        self.assertEqual(self.client.post(URL, {'mensagem': 'oi'}, format='json').status_code, 401)
        self.client.force_authenticate(self.operador)
        self.assertEqual(self.client.post(URL, {'mensagem': '   '}, format='json').status_code, 400)
        self.assertEqual(self.client.post(URL, {'mensagem': 'x' * 2001}, format='json').status_code, 400)

    def test_responde_com_o_texto_e_as_consultas_feitas(self):
        modelo = ModeloFalso(resposta_do_modelo('Há 0 lotes em cultivo.'),
                             ferramentas_a_chamar=[('resumo_producao', {}), ('listar_lotes', {}),
                                                   ('resumo_producao', {})])
        resposta = self.perguntar(modelo)
        self.assertEqual(resposta.status_code, 200, resposta.data)
        self.assertEqual(resposta.data, {'mensagem': 'Há 0 lotes em cultivo.',
                                         'consultas': ['resumo_producao', 'listar_lotes']})
        p = modelo.parametros
        self.assertEqual(p['model'], 'modelo-de-teste')
        self.assertIn('Rafael, cargo operador', p['config'].system_instruction)
        self.assertEqual(len(p['config'].tools), 16)
        self.assertEqual(p['config'].automatic_function_calling.maximum_remote_calls, 8)

    def test_resposta_sai_em_texto_simples(self):
        modelo = ModeloFalso(resposta_do_modelo('## Alertas\nHá **3** alertas:\n', '* Mesa A2\n  * Temperatura'))
        resposta = self.perguntar(modelo)
        self.assertEqual(resposta.data['mensagem'], 'Alertas\nHá 3 alertas:\n- Mesa A2\n  - Temperatura')

    def test_historico_vira_conversa_comecando_pelo_usuario(self):
        modelo = ModeloFalso(resposta_do_modelo('São 2.'))
        historico = [{'papel': 'assistente', 'texto': 'Olá! Como posso ajudar?'},
                     {'papel': 'usuario', 'texto': 'Quais alertas estão ativos?'},
                     {'papel': 'assistente', 'texto': 'Há 2 alertas ativos.'}]
        self.perguntar(modelo, historico=historico, mensagem='E críticos?')
        conversa = [(c.role, c.parts[0].text) for c in modelo.parametros['history']]
        self.assertEqual(conversa, [('user', 'Quais alertas estão ativos?'), ('model', 'Há 2 alertas ativos.')])
        self.assertEqual(modelo.mensagem, 'E críticos?')

    def test_sem_chave_responde_503(self):
        with mock.patch('assistente.llm.genai.Client', side_effect=ValueError('No API key was provided.')):
            resposta = self.client.post(URL, {'mensagem': 'oi'}, format='json')
        self.assertEqual(resposta.status_code, 503)
        self.assertIn('não está configurado', resposta.data['error'])

    def test_chave_invalida_e_limite_viram_503(self):
        invalida = errors.ClientError(400, {'error': {'message': 'API key not valid. Please pass a valid API key.'}})
        resposta = self.perguntar(ModeloFalso(erro=invalida))
        self.assertEqual(resposta.status_code, 503)
        self.assertIn('não está configurado', resposta.data['error'])
        limite = errors.ClientError(429, {'error': {'message': 'Resource exhausted'}})
        self.assertIn('perguntas demais', self.perguntar(ModeloFalso(erro=limite)).data['error'])
        fora = errors.ServerError(503, {'error': {'message': 'overloaded'}})
        self.assertIn('não respondeu', self.perguntar(ModeloFalso(erro=fora)).data['error'])

    def test_modelo_sobrecarregado_passa_para_o_reserva(self):
        lotado = errors.ServerError(503, {'error': {'message': 'This model is currently experiencing high demand.'}})
        modelo = ModeloFalso(resposta_do_modelo('Respondido pelo reserva.'), ferramentas_a_chamar=[('alertas', {})],
                             erros_por_modelo={'modelo-de-teste': lotado})
        resposta = self.perguntar(modelo)
        self.assertEqual(resposta.status_code, 200)
        self.assertEqual(resposta.data, {'mensagem': 'Respondido pelo reserva.', 'consultas': ['alertas']})
        self.assertEqual(modelo.modelos_tentados, ['modelo-de-teste', 'modelo-reserva'])

    def test_chave_invalida_nao_tenta_o_reserva(self):
        invalida = errors.ClientError(400, {'error': {'message': 'API key not valid.'}})
        modelo = ModeloFalso(erro=invalida)
        self.assertEqual(self.perguntar(modelo).status_code, 503)
        self.assertEqual(modelo.modelos_tentados, ['modelo-de-teste'])

    def test_recusa_do_modelo_vira_mensagem_educada(self):
        resposta = self.perguntar(ModeloFalso(resposta_do_modelo(motivo=types.FinishReason.SAFETY)))
        self.assertEqual(resposta.status_code, 200)
        self.assertIn('Não posso ajudar com esse pedido', resposta.data['mensagem'])
