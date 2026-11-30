from datetime import date, timedelta
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.test import TestCase
from rest_framework.test import APITestCase

from auditoria.models import LogAuditoria
from cultura.models import Cultura, CulturaInsumoPadrao
from estufa.models import Estufa
from funcionarios.models import Funcionario
from insumo import services as estoque
from insumo.models import Insumo, MovimentacaoInsumo
from lotePlantio import services
from lotePlantio.fabricas import colheita_encerrada, lote_de_teste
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
            colheita_encerrada(self.alface, self.mesa, date.today() - timedelta(days=60), colhido, area_m2='10')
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


class ProntoCalculadoTests(Base, APITestCase):
    def test_pronto_vem_da_data_sem_gravar_nem_abrir_ordem(self):
        from colheita.models import OrdemColheita
        self.client.force_authenticate(self.gestor)
        pronto = self.plantar('5', data=date.today() - timedelta(days=45))  # data prevista: hoje
        crescendo = self.plantar('5', data=date.today() - timedelta(days=10))
        self.assertEqual(self.client.get(f'{URL_LOTES}{pronto.pk}/').data['status'], Status.PRONTO)
        pronto.refresh_from_db()
        self.assertEqual(pronto.status, Status.ATIVO)  # nada gravado
        self.assertFalse(OrdemColheita.objects.exists())
        self.assertEqual([l['id'] for l in self.client.get(URL_LOTES, {'status': 'PR'}).data], [pronto.pk])
        self.assertEqual([l['id'] for l in self.client.get(URL_LOTES, {'status': 'AT'}).data], [crescendo.pk])
        self.assertEqual(len(self.client.get(URL_LOTES, {'status': 'AT,PR'}).data), 2)
        self.assertEqual(self.client.get('/api/producao/resumo/').data['prontos_para_colher'], 1)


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


class AplicacaoManejoTests(Base, APITestCase):
    def setUp(self):
        super().setUp()
        self.client.force_authenticate(self.gestor)
        self.lote = self.plantar('10', data=date.today() - timedelta(days=15))
        self.item = CulturaInsumoPadrao.objects.get(insumo=self.adubo)
        self.url = f'{URL_LOTES}{self.lote.pk}/'

    def pendentes(self):
        return self.client.get(f'{self.url}manejos/').data['pendentes']

    def test_confirma_o_previsto_com_a_dose_real(self):
        pendente = self.pendentes()[0]
        self.assertEqual((pendente['quantidade_sugerida'], pendente['insumo']), (Decimal('0.100'), 'Adubo'))
        resposta = self.client.post(f'{self.url}aplicar/', {
            'insumo': self.adubo.pk, 'quantidade': '0.15', 'item_padrao': self.item.pk,
            'data_prevista': pendente['data_prevista']})
        self.assertEqual(resposta.status_code, 201, resposta.data)
        self.adubo.refresh_from_db()
        self.assertEqual(self.adubo.quantidade_atual, Decimal('0.85'))
        self.assertEqual(len(self.pendentes()), 1)
        movimento = MovimentacaoInsumo.objects.filter(insumo_id=self.adubo, origem_tipo='lote').get()
        self.assertEqual(movimento.origem_id, self.lote.pk)
        # O mesmo previsto não pode ser respondido duas vezes
        repetido = self.client.post(f'{self.url}aplicar/', {
            'insumo': self.adubo.pk, 'quantidade': '0.1', 'item_padrao': self.item.pk,
            'data_prevista': pendente['data_prevista']})
        self.assertEqual(repetido.status_code, 400)

    def test_aplicacao_avulsa_de_mistura_baixa_os_componentes(self):
        from insumo.models import InsumoComponente
        calcio = Insumo.objects.create(nome='Nitrato de Cálcio', unidade='kg')
        estoque.registrar_entrada(calcio, 5, usuario=self.gestor)
        solucao = Insumo.objects.create(nome='Solução A', unidade='L', tipo=Insumo.TipoInsumo.MISTURA)
        InsumoComponente.objects.create(mistura=solucao, componente=calcio, quantidade_por_unidade='0.001')
        previa = self.client.post('/api/producao/previa-aplicacao/', {'insumo': solucao.pk, 'quantidade': '30'}).data
        self.assertEqual([(b['insumo'], b['quantidade']) for b in previa['baixas']],
                         [('Nitrato de Cálcio', Decimal('0.030'))])
        self.assertTrue(previa['pode_aplicar'])
        resposta = self.client.post(f'{self.url}aplicar/', {'insumo': solucao.pk, 'quantidade': '30',
                                                           'observacao': 'Reforço depois do calor'})
        self.assertEqual(resposta.status_code, 201, resposta.data)
        calcio.refresh_from_db()
        self.assertEqual(calcio.quantidade_atual, Decimal('4.97'))
        self.assertEqual(len(self.pendentes()), 2)  # avulsa não responde a agenda
        historico = self.client.get(f'{self.url}manejos/').data['historico']
        self.assertEqual((historico[0]['insumo_nome'], historico[0]['item_padrao']), ('Solução A', None))
        # Na linha do tempo a aplicação aparece uma vez (não uma linha por componente da mistura)
        tipos = [e['tipo'] for e in self.client.get(f'{self.url}historico/').data]
        self.assertEqual(tipos.count('MANEJO'), 1)
        self.assertNotIn('SAIDA_MANUTENCAO', tipos)

    def test_sem_saldo_nada_e_gravado(self):
        resposta = self.client.post(f'{self.url}aplicar/', {'insumo': self.adubo.pk, 'quantidade': '5'})
        self.assertEqual(resposta.status_code, 400)
        self.assertFalse(ManejoExecucao.objects.exists())

    def test_pular_exige_motivo_e_tira_da_lista(self):
        pendente = self.pendentes()[0]
        dados = {'item_padrao': self.item.pk, 'data_prevista': pendente['data_prevista']}
        self.assertEqual(self.client.post(f'{self.url}pular-manejo/', {**dados, 'motivo': ' '}).status_code, 400)
        resposta = self.client.post(f'{self.url}pular-manejo/', {**dados, 'motivo': 'Choveu, solução diluída'})
        self.assertEqual(resposta.status_code, 201)
        self.assertEqual(len(self.pendentes()), 1)
        self.adubo.refresh_from_db()
        self.assertEqual(self.adubo.quantidade_atual, Decimal('1'))

    def test_lote_e_resumo_mostram_os_pendentes(self):
        lote = self.client.get(self.url).data
        self.assertEqual((lote['manejos_pendentes'], lote['manejo_atrasado']), (2, True))
        resumo = self.client.get('/api/producao/resumo/').data
        self.assertEqual((resumo['manejos_pendentes'], resumo['manejos_atrasados']), (2, 1))


class PerdaQueEncerraTests(Base, APITestCase):
    def test_parcial_que_zera_o_esperado_pede_confirmacao(self):
        self.client.force_authenticate(self.gestor)
        lote = self.plantar('10')  # 30 kg esperados
        url = f'{URL_LOTES}{lote.pk}/registrar_perda/'
        dados = {'motivo': 'PRAGA', 'quantidade': '30', 'unidade': 'KG'}
        resposta = self.client.post(url, dados)
        self.assertEqual(resposta.status_code, 409)
        self.assertIn('Confirme o encerramento', resposta.data['error'])
        lote.refresh_from_db()
        self.assertEqual((lote.status, lote.perda_acumulada), (Status.ATIVO, 0))
        resposta = self.client.post(url, {**dados, 'confirmar_encerramento': True})
        self.assertEqual((resposta.status_code, resposta.data['status']), (200, Status.PERDIDO))
