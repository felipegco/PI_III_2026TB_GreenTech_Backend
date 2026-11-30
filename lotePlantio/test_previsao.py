import math
import random
from datetime import date, timedelta
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.test import SimpleTestCase
from rest_framework.test import APITestCase

from cultura.models import Cultura, UnidadeVenda
from estoque.models import ProdutoEstoque
from estufa.models import Estufa
from lotePlantio import previsao
from lotePlantio.fabricas import colheita_encerrada, lote_de_teste
from mesa.models import Mesa

FICHA = {'tempo_medio_colheita': 45, 'temperatura_minima': 15, 'temperatura_maxima': 24, 'umidade_minima': 55,
         'umidade_maxima': 85, 'espacamento_entre_plantas_cm': 25, 'espacamento_entre_linhas_cm': 25,
         'produtividade_media_kg_m2': 3, 'fator_perda_padrao_pct': 10}


def amostras_sazonais(cultura, efeito_calor, base, janela, n=40, seed=1):
    """n plantios ao longo de dois anos; efeito_calor < 0 = rende menos no verão."""
    rng = random.Random(seed)
    resultado = []
    for i in range(n):
        plantio = date(2024, 1, 1) + timedelta(days=i * 730 // n)
        calor = math.cos(2 * math.pi * (plantio.timetuple().tm_yday - 15) / 365.25)
        resultado.append(previsao.Amostra(
            cultura_id=cultura.pk, temperatura_minima=cultura.temperatura_minima,
            temperatura_maxima=cultura.temperatura_maxima, data_plantio=plantio, area_m2=20,
            aproveitamento=base + efeito_calor * calor + rng.gauss(0, 0.01),
            atraso_dias=round(-3 * calor), janela_dias=janela))
    return resultado


class PreditorTests(SimpleTestCase):
    alface = Cultura(pk=1, nome_cultura='Alface', temperatura_minima=15, temperatura_maxima=24,
                     fator_perda_padrao_pct=10)
    tomate = Cultura(pk=2, nome_cultura='Tomate', temperatura_minima=18, temperatura_maxima=29,
                     fator_perda_padrao_pct=15)

    def test_sem_historico_usa_a_perda_padrao_da_ficha(self):
        r = previsao.Preditor([]).prever(self.alface, date(2026, 1, 10), 20)
        self.assertEqual((r.origem, r.aproveitamento, r.atraso_dias, r.janela_dias), ('ficha', 0.9, 0, 0))
        self.assertAlmostEqual(r.minimo, 0.8)

    def test_pouco_historico_usa_a_media_da_cultura(self):
        amostras = amostras_sazonais(self.alface, 0, 0.8, janela=4, n=2)
        r = previsao.Preditor(amostras).prever(self.alface, date(2026, 1, 10), 20)
        self.assertEqual((r.origem, r.amostras, r.janela_dias), ('historico', 2, 4))
        self.assertAlmostEqual(r.aproveitamento, 0.8, places=1)
        # Outra cultura, sem histórico, continua pela ficha
        self.assertEqual(previsao.Preditor(amostras).prever(self.tomate, date(2026, 1, 10), 20).origem, 'ficha')

    def test_floresta_aprende_o_efeito_da_estacao(self):
        amostras = (amostras_sazonais(self.alface, -0.08, 0.88, janela=0)
                    + amostras_sazonais(self.tomate, 0.06, 0.85, janela=30, seed=2))
        modelo = previsao.Preditor(amostras)
        descricao = modelo.descricao()
        self.assertEqual(descricao['origem'], 'modelo')
        self.assertLess(descricao['mae_modelo'], descricao['mae_media'])
        verao, inverno = date(2026, 1, 15), date(2026, 7, 15)
        alface_verao, alface_inverno = (modelo.prever(self.alface, d, 20) for d in (verao, inverno))
        tomate_verao, tomate_inverno = (modelo.prever(self.tomate, d, 20) for d in (verao, inverno))
        self.assertLess(alface_verao.aproveitamento + 0.08, alface_inverno.aproveitamento)
        self.assertGreater(tomate_verao.aproveitamento, tomate_inverno.aproveitamento + 0.05)
        self.assertLess(alface_verao.atraso_dias, alface_inverno.atraso_dias)  # no calor o ciclo fecha antes
        self.assertEqual((alface_verao.janela_dias, tomate_verao.janela_dias), (0, 30))
        self.assertLessEqual(alface_verao.minimo, alface_verao.aproveitamento)
        self.assertGreaterEqual(alface_verao.maximo, alface_verao.aproveitamento)

    def test_historico_curto_nao_treina_a_floresta(self):
        modelo = previsao.Preditor(amostras_sazonais(self.alface, -0.08, 0.88, janela=0, n=10))
        self.assertEqual(modelo.descricao()['origem'], 'historico')
        self.assertIn('Histórico curto', modelo.descricao()['motivo'])


class PrevisaoSafraTests(APITestCase):
    def setUp(self):
        self.client.force_authenticate(get_user_model().objects.create_user('gestor', password='x'))
        estufa = Estufa.objects.create(nome_setor='Estufa A', tipo_cultivo='NFT', area_m2=100)
        self.mesa = Mesa.objects.create(estufa=estufa, identificacao='A1', area_m2=100)
        self.alface = Cultura.objects.create(nome_cultura='Alface', **FICHA)
        self.hoje = date.today()
        # Histórico: rende 80% do esperado, começa 2 dias depois da data da ficha e colhe por 4 dias
        for _ in range(2):
            colheita_encerrada(self.alface, self.mesa, self.hoje - timedelta(days=80), '24', area_m2='10',
                               atraso=2, janela=4)
        # Em cultivo: 30 kg pela ficha, data prevista amanhã -> colheita de hoje+3 a hoje+7, 24 kg previstos
        self.lote = lote_de_teste(self.alface, self.mesa, area_m2='10', data_plantio=self.hoje - timedelta(days=44))

    def disponibilidade(self, **params):
        return self.client.get('/api/producao/disponibilidade/', {'cultura': self.alface.pk, **params})

    def test_lote_traz_a_previsao(self):
        lote = self.client.get(f'/api/lotes/{self.lote.pk}/').data
        p = lote['previsao']
        self.assertEqual((p['inicio'], p['fim']), (self.hoje + timedelta(days=3), self.hoje + timedelta(days=7)))
        self.assertEqual((p['total'], p['origem'], lote['expectativa_ajustada']), (24.0, 'historico', 24.0))

    def test_safra_por_semana_soma_o_previsto(self):
        resposta = self.client.get('/api/producao/previsao-safra/', {'semanas': 3})
        self.assertEqual(resposta.status_code, 200)
        alface = resposta.data['culturas'][0]
        self.assertEqual(len(alface['semanas']), 3)
        self.assertAlmostEqual(sum(s['esperado'] for s in alface['semanas']), 24, places=2)
        self.assertEqual(resposta.data['lotes'][0]['codigo'], self.lote.codigo)
        self.assertEqual(resposta.data['modelo']['origem'], 'historico')

    def test_colheita_parcial_sai_do_previsto(self):
        from colheita import services as colheitas
        ordem = colheitas.abrir_ordem(self.lote, usuario=None)
        colheitas.registrar_colheita(ordem, usuario=None, quantidade_colhida='10')
        p = self.client.get(f'/api/lotes/{self.lote.pk}/').data['previsao']
        self.assertEqual((p['colhido'], p['restante']), (10.0, 14.0))

    def test_disponibilidade_pelos_cenarios(self):
        fim = (self.hoje + timedelta(days=7)).isoformat()
        # Pessimista: 70% de 30 = 21 kg (faixa de ±10 pontos com pouco histórico)
        casos = {'20': 'GARANTIDO', '23': 'PROVAVEL', '30': 'INSUFICIENTE'}
        for quantidade, situacao in casos.items():
            resposta = self.disponibilidade(quantidade=quantidade, data=fim)
            self.assertEqual((resposta.status_code, resposta.data['situacao']), (200, situacao), quantidade)
        resposta = self.disponibilidade(quantidade='30', data=fim).data
        self.assertEqual((resposta['colheita_ate_a_data'], resposta['falta']), (24.0, 6.0))
        self.assertIsNone(resposta['data_possivel'])
        # 4,8 kg por dia a partir de hoje+3: 20 kg só no quinto dia da janela
        self.assertEqual(self.disponibilidade(quantidade='20', data=fim).data['data_possivel'],
                         self.hoje + timedelta(days=7))
        # Antes da janela, só o estoque conta
        cedo = self.disponibilidade(quantidade='5', data=(self.hoje + timedelta(days=2)).isoformat()).data
        self.assertEqual((cedo['colheita_ate_a_data'], cedo['situacao']), (0, 'INSUFICIENTE'))

    def test_estoque_em_embalagens_e_pedido_em_caixas(self):
        caixa = UnidadeVenda.objects.create(cultura=self.alface, nome='Caixa 2 kg', quantidade_base='2', padrao=True)
        ProdutoEstoque.objects.create(cultura=self.alface, unidade_venda=caixa, saldo=3)
        ProdutoEstoque.objects.create(cultura=self.alface, saldo=1)
        resposta = self.disponibilidade(quantidade='3', unidade_venda=caixa.pk, data=self.hoje.isoformat()).data
        self.assertEqual((resposta['em_estoque'], resposta['quantidade_base'], resposta['situacao']),
                         (7.0, 6.0, 'EM_ESTOQUE'))
        self.assertEqual(resposta['data_possivel'], self.hoje)

    def test_disponibilidade_recusa_entradas_invalidas(self):
        ontem = (self.hoje - timedelta(days=1)).isoformat()
        self.assertEqual(self.disponibilidade(quantidade='5', data=ontem).status_code, 400)
        tomate = Cultura.objects.create(nome_cultura='Tomate', **FICHA)
        bandeja = UnidadeVenda.objects.create(cultura=tomate, nome='Bandeja', quantidade_base='0.25')
        resposta = self.disponibilidade(quantidade='5', data=self.hoje.isoformat(), unidade_venda=bandeja.pk)
        self.assertEqual(resposta.status_code, 400)
        self.assertIn('não é de Alface', resposta.data['error'])

    def test_modelo_e_refeito_quando_uma_colheita_encerra(self):
        antes = previsao.preditor()
        self.assertIs(previsao.preditor(), antes)
        colheita_encerrada(self.alface, self.mesa, self.hoje - timedelta(days=70), '27', area_m2='10')
        depois = previsao.preditor()
        self.assertIsNot(depois, antes)
        self.assertEqual(depois.metricas['amostras'], 3)

    def test_estimativa_do_plantio_traz_a_faixa_e_a_data_corrigida(self):
        resposta = self.client.post('/api/producao/preview/', {'cultura_id': self.alface.pk, 'mesa_id': self.mesa.pk,
                                                               'area_m2': '10', 'data_plantio': self.hoje.isoformat()})
        e = resposta.data['estimativa']
        self.assertEqual((e['origem_aproveitamento'], e['expectativa_ajustada'], e['janela_dias']),
                         ('historico', Decimal('24.000'), 4))
        self.assertEqual(e['data_colheita_estimada'], self.hoje + timedelta(days=47))
        self.assertLess(e['expectativa_minima'], e['expectativa_ajustada'])
