from datetime import date, timedelta
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.test import TestCase
from rest_framework.test import APITestCase

from auditoria.models import LogAuditoria
from colheita.models import Colheita
from cultura.models import Cultura, CulturaInsumoPadrao
from estufa.models import Estufa
from funcionarios.models import Funcionario
from insumo import services as estoque
from insumo.models import Insumo, MovimentacaoInsumo
from lotePlantio import services
from lotePlantio.fabricas import lote_de_teste
from lotePlantio.models import LotePlantio, ManejoExecucao
from mesa.models import Mesa

URL_LOTES = '/api/lotes/'
Status = LotePlantio.StatusPlantio
FICHA = {'tempo_medio_colheita': 45, 'temperatura_minima': 15, 'temperatura_maxima': 24, 'umidade_minima': 55,
         'umidade_maxima': 85, 'espacamento_entre_plantas_cm': 25, 'espacamento_entre_linhas_cm': 25,
         'produtividade_media_kg_m2': 3, 'fator_perda_padrao_pct': 10}


class Base:
    def setUp(self):
        self.gestor = get_user_model().objects.create_user('gestor', password='x')
        self.gestor.groups.add(Group.objects.get_or_create(name='gerente')[0])
        Funcionario.objects.create(nome_completo='Gestora', cpf='1', usuario=self.gestor)
        self.estufa = Estufa.objects.create(nome_setor='Estufa A', tipo_cultivo='NFT', area_m2=100)
        self.mesa = Mesa.objects.create(estufa=self.estufa, identificacao='A1', area_m2=20)
        self.alface = Cultura.objects.create(nome_cultura='Alface', **FICHA)
        self.espuma = Insumo.objects.create(nome='Espuma', unidade='placa')
        self.adubo = Insumo.objects.create(nome='Adubo', unidade='kg')
        estoque.registrar_entrada(self.espuma, 10, usuario=self.gestor)
        estoque.registrar_entrada(self.adubo, 1, usuario=self.gestor)
        CulturaInsumoPadrao.objects.create(cultura=self.alface, insumo=self.espuma, quantidade_por_m2='0.1',
                                           fase='PLANTIO')
        CulturaInsumoPadrao.objects.create(cultura=self.alface, insumo=self.adubo, quantidade_por_m2='0.01',
                                           fase='MANUTENCAO', periodicidade_dias=7)

    def plantar(self, area='10', mesa=None, data=None):
        return services.criar_lote(cultura=self.alface, mesa=mesa or self.mesa, area_m2=area,
                                   data_plantio=data or date.today(), usuario=self.gestor)


class EstimativaTests(Base, TestCase):
    def test_estimativa_pela_ficha(self):
        estimativa = services.estimar(self.alface, Decimal('10'), date(2026, 11, 1))
        self.assertEqual((estimativa.plantas, estimativa.expectativa, estimativa.unidade), (160, Decimal('30'), 'KG'))
        self.assertEqual(estimativa.data_prevista, date(2026, 12, 16))
        # Sem histórico, desconta a perda padrão da ficha (10%)
        self.assertEqual((estimativa.origem_aproveitamento, estimativa.expectativa_ajustada), ('ficha', Decimal('27')))

    def test_cultura_vendida_por_unidade_espera_uma_por_planta(self):
        self.alface.unidade_base = Cultura.UnidadeBase.UN
        self.assertEqual(services.estimar(self.alface, Decimal('2'), date.today()).expectativa, 32)

    def test_aproveitamento_aprende_com_as_colheitas(self):
        for colhido in ('24', '27'):  # esperado 30 em cada: aproveitamento de 85%
            lote = lote_de_teste(self.alface, self.mesa, area_m2='10', status=Status.COLHIDO)
            Colheita.objects.create(lote_id=lote, quantidade_colhida=colhido)
        estimativa = services.estimar(self.alface, Decimal('10'), date.today())
        self.assertEqual((estimativa.origem_aproveitamento, estimativa.lotes_no_historico), ('historico', 2))
        self.assertEqual(estimativa.expectativa_ajustada, Decimal('25.5'))

    def test_codigo_sequencial_por_cultura_e_ano(self):
        rucula = Cultura.objects.create(nome_cultura='Rúcula', **FICHA)
        self.assertEqual(services.gerar_codigo(rucula, date(2026, 5, 1)), 'RUC-2026-0001')
        lote_de_teste(self.alface, self.mesa, data_plantio=date(2026, 5, 1))
        self.assertEqual(services.gerar_codigo(self.alface, date(2026, 6, 1)), 'ALF-2026-0002')


class PlantioTests(Base, TestCase):
    def test_plantio_baixa_insumos_e_audita(self):
        lote = self.plantar('10')
        self.assertEqual((lote.quantidade_plantas_estimada, lote.expectativa_producao), (160, Decimal('30')))
        baixa = MovimentacaoInsumo.objects.get(tipo_movimentacao='SAIDA_PLANTIO')
        self.assertEqual((baixa.insumo_id, baixa.quantidade, baixa.origem_tipo, baixa.origem_id),
                         (self.espuma, Decimal('-1'), 'lote', lote.pk))
        log = LogAuditoria.objects.get(tipo='PLANTIO')
        self.assertEqual((log.usuario, log.entidade_id), (self.gestor, lote.pk))

    def test_area_da_mesa_e_compartilhada_ate_o_limite(self):
        self.plantar('12')
        self.plantar('8')  # 12 + 8 = 20 m², a mesa inteira
        with self.assertRaisesMessage(estoque.RegraDeNegocio, 'tem 0 m² livres'):
            self.plantar('1')
        self.assertEqual(services.area_disponivel(self.mesa), 0)

    def test_falta_de_insumo_cancela_o_plantio_inteiro(self):
        estoque.registrar_saida(self.espuma, '9.5', usuario=self.gestor, motivo='uso')
        with self.assertRaisesMessage(estoque.RegraDeNegocio, 'falta 0,5 placa de Espuma'):
            self.plantar('10')  # pede 0,1 × 10 = 1 placa, há 0,5
        self.assertFalse(LotePlantio.objects.exists())
        self.assertFalse(MovimentacaoInsumo.objects.filter(tipo_movimentacao='SAIDA_PLANTIO').exists())

    def test_mesa_sem_estufa_ou_em_manutencao(self):
        avulsa = Mesa.objects.create(estufa=None, identificacao='X', area_m2=5)
        with self.assertRaisesMessage(estoque.RegraDeNegocio, 'fique em uma estufa'):
            self.plantar('1', mesa=avulsa)
        self.mesa.status_mesa = Mesa.Status.MANUTENCAO
        self.mesa.save()
        with self.assertRaisesMessage(estoque.RegraDeNegocio, 'em manutenção'):
            self.plantar('1')

    def test_previa_nao_grava_e_explica_o_problema(self):
        previa = services.previa(self.alface, self.mesa, '30', date.today())
        self.assertFalse(previa['pode_plantar'])
        self.assertTrue(any('20 m² livres' in p for p in previa['problemas']))
        self.assertEqual(previa['insumos'][0]['quantidade'], Decimal('3'))
        self.assertFalse(LotePlantio.objects.exists())
        self.assertEqual(MovimentacaoInsumo.objects.filter(tipo_movimentacao='SAIDA_PLANTIO').count(), 0)


class RotinaDiariaTests(Base, TestCase):
    def test_manejo_vencido_baixa_uma_vez_so(self):
        lote = self.plantar('10', data=date.today() - timedelta(days=15))  # vencidos: dia 7 e dia 14
        primeira = services.rotina_diaria()
        segunda = services.rotina_diaria()
        self.assertEqual((len(primeira['feitas']), len(segunda['feitas'])), (2, 0))
        self.assertEqual(ManejoExecucao.objects.filter(lote=lote).count(), 2)
        self.adubo.refresh_from_db()
        self.assertEqual(self.adubo.quantidade_atual, Decimal('0.8'))  # 2 × 0,01 × 10

    def test_sem_saldo_o_manejo_fica_pendente(self):
        estoque.registrar_saida(self.adubo, 1, usuario=self.gestor, tipo=estoque.Tipo.SAIDA_PLANTIO)
        self.plantar('10', data=date.today() - timedelta(days=8))
        resultado = services.rotina_diaria()
        self.assertEqual((len(resultado['feitas']), len(resultado['pendentes'])), (0, 1))
        self.assertFalse(ManejoExecucao.objects.exists())

    def test_lote_na_data_prevista_fica_pronto(self):
        lote = self.plantar('5', data=date.today() - timedelta(days=45))
        self.assertEqual(services.rotina_diaria()['prontos'], [lote.codigo])
        lote.refresh_from_db()
        self.assertEqual(lote.status, Status.PRONTO)


class RotasProducaoTests(Base, APITestCase):
    def setUp(self):
        super().setUp()
        self.client.force_authenticate(self.gestor)

    def test_plantar_pela_api_e_ver_historico(self):
        resposta = self.client.post(URL_LOTES, {'cultura_id': self.alface.pk, 'mesa_id': self.mesa.pk,
                                                'area_m2': '10'}, format='json')
        self.assertEqual(resposta.status_code, 201, resposta.data)
        self.assertEqual((resposta.data['codigo'], resposta.data['dias_restantes'], resposta.data['expectativa_ajustada']),
                         (f'ALF-{date.today().year}-0001', 45, Decimal('27')))
        historico = self.client.get(f'{URL_LOTES}{resposta.data["id"]}/historico/').data
        self.assertEqual({e['tipo'] for e in historico}, {'PLANTIO', 'SAIDA_PLANTIO'})

    def test_previa_pela_api(self):
        resposta = self.client.post('/api/producao/preview/', {'cultura_id': self.alface.pk,
                                                                'mesa_id': self.mesa.pk, 'area_m2': '4'})
        self.assertEqual(resposta.status_code, 200)
        self.assertTrue(resposta.data['pode_plantar'])
        self.assertEqual(resposta.data['estimativa']['plantas'], 64)

    def test_cancelar_plantio_estorna_as_baixas(self):
        lote = self.plantar('10')
        self.assertEqual(self.client.delete(f'{URL_LOTES}{lote.pk}/').status_code, 204)
        self.espuma.refresh_from_db()
        self.assertEqual(self.espuma.quantidade_atual, 10)
        self.assertFalse(LotePlantio.objects.exists())

    def test_so_observacao_e_editavel(self):
        lote = self.plantar('10')
        self.client.patch(f'{URL_LOTES}{lote.pk}/', {'area_m2': '1', 'status': 'CO', 'observacoes': 'Ok'},
                          format='json')
        lote.refresh_from_db()
        self.assertEqual((lote.area_m2, lote.status, lote.observacoes), (Decimal('10'), Status.ATIVO, 'Ok'))

    def test_colheita_unica_encerra_e_calcula_a_perda(self):
        lote = self.plantar('10')  # esperado 30 kg
        resposta = self.client.post('/api/colheita/', {'lote_id': lote.pk, 'quantidade_colhida': '26.5',
                                                       'encerrar': True})
        self.assertEqual(resposta.status_code, 201, resposta.data)
        ordem = self.client.get(f'/api/ordens-colheita/{resposta.data["ordem"]}/').data
        self.assertEqual((ordem['status'], Decimal(ordem['perda']), Decimal(ordem['perda_pct'])),
                         ('REALIZADA', Decimal('3.5'), Decimal('11.67')))
        lote.refresh_from_db()
        self.assertEqual(lote.status, Status.COLHIDO)
        self.assertEqual(self.client.post('/api/colheita/', {'lote_id': lote.pk, 'quantidade_colhida': 1}).status_code, 400)

    def test_perda_total(self):
        lote = self.plantar('10')
        resposta = self.client.post(f'{URL_LOTES}{lote.pk}/registrar_perda/',
                                    {'motivo': 'CLIMA', 'descricao': 'Granizo', 'total': True})
        self.assertEqual((resposta.status_code, resposta.data['status']), (200, Status.PERDIDO))
        self.assertEqual(services.area_disponivel(self.mesa), 20)

    def test_filtros_e_ordem(self):
        self.plantar('5', data=date.today() - timedelta(days=30))
        recente = self.plantar('5')
        codigos = [lote['codigo'] for lote in self.client.get(URL_LOTES, {'ordering': '-plantio'}).data]
        self.assertEqual(codigos[0], recente.codigo)
        filtrado = self.client.get(URL_LOTES, {'plantio_de': date.today().isoformat()}).data
        self.assertEqual([lote['codigo'] for lote in filtrado], [recente.codigo])

    def test_resumo_e_capacidade(self):
        self.plantar('5', data=date.today() - timedelta(days=40))  # colhe em 5 dias
        Mesa.objects.create(estufa=self.estufa, identificacao='A2', area_m2=30)
        resumo = self.client.get('/api/producao/resumo/').data
        self.assertEqual((resumo['area_total_m2'], resumo['area_ocupada_m2'], resumo['area_livre_m2']),
                         (Decimal('50'), Decimal('5'), Decimal('45')))
        self.assertEqual(resumo['previsao_colheita']['7']['KG'], Decimal('13.5'))  # 15 kg × 90%
        capacidade = self.client.get('/api/estrutura/capacidade/').data[0]
        self.assertEqual((capacidade['percentual_ocupacao'], capacidade['mesas'][0]['area_livre']), (10, Decimal('15')))
