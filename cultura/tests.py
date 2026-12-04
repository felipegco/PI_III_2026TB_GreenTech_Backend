from decimal import Decimal

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.core.exceptions import ValidationError
from django.test import TestCase
from rest_framework.test import APITestCase

from cultura import services
from cultura.models import Cultura, CulturaInsumoPadrao
from insumo import services as estoque
from insumo.models import Insumo, InsumoComponente

URL = '/api/cultura/'
FICHA = {'categoria': 'folhosa', 'tempo_medio_colheita': 45, 'temperatura_minima': 15, 'temperatura_maxima': 24,
         'umidade_minima': 55, 'umidade_maxima': 85, 'espacamento_entre_plantas_cm': 25,
         'espacamento_entre_linhas_cm': 25, 'produtividade_media_kg_m2': 3}


def cultura(nome='Alface', **campos):
    return Cultura.objects.create(nome_cultura=nome, **{**FICHA, **campos})


class FichaTecnicaTests(TestCase):
    def test_validacoes_do_model(self):
        for campos, campo_com_erro in (({'temperatura_minima': 30}, 'temperatura_minima'),
                                       ({'umidade_minima': 90}, 'umidade_minima'),
                                       ({'espacamento_entre_plantas_cm': 0}, 'espacamento_entre_plantas_cm'),
                                       ({'tempo_medio_colheita': 0}, 'tempo_medio_colheita'),
                                       ({'fator_perda_padrao_pct': 120}, 'fator_perda_padrao_pct')):
            with self.assertRaises(ValidationError) as erro:
                Cultura(nome_cultura='X', **{**FICHA, **campos}).full_clean()
            self.assertIn(campo_com_erro, erro.exception.message_dict)

    def test_plantas_por_m2_pelo_espacamento(self):
        self.assertEqual(cultura().plantas_por_m2, Decimal('16.00'))  # 25 cm × 25 cm
        self.assertEqual(cultura('Tomate', espacamento_entre_plantas_cm=40,
                                 espacamento_entre_linhas_cm=100).plantas_por_m2, Decimal('2.50'))

    def test_periodicidade_so_no_manejo(self):
        alface = cultura()
        adubo = Insumo.objects.create(nome='Adubo', unidade='kg')
        with self.assertRaises(ValidationError):
            CulturaInsumoPadrao(cultura=alface, insumo=adubo, quantidade_por_m2=1, fase='MANUTENCAO').full_clean()
        with self.assertRaises(ValidationError):
            CulturaInsumoPadrao(cultura=alface, insumo=adubo, quantidade_por_m2=1, fase='PLANTIO',
                                periodicidade_dias=7).full_clean()

    def test_consumo_estimado_confere_com_a_conta_manual(self):
        alface = cultura()  # ciclo de 45 dias
        espuma = Insumo.objects.create(nome='Espuma', unidade='placa', quantidade_atual=10)
        adubo = Insumo.objects.create(nome='Adubo', unidade='kg', quantidade_atual=1)
        CulturaInsumoPadrao.objects.create(cultura=alface, insumo=espuma, quantidade_por_m2='0.05', fase='PLANTIO')
        CulturaInsumoPadrao.objects.create(cultura=alface, insumo=adubo, quantidade_por_m2='0.01', fase='MANUTENCAO',
                                           periodicidade_dias=7)
        resultado = services.consumo_estimado(alface, '100')
        self.assertEqual(resultado['plantas_estimadas'], 1600)
        self.assertEqual(resultado['producao_esperada_kg'], Decimal('300'))
        plantio, manejo = resultado['itens']
        self.assertEqual((plantio['por_aplicacao'], plantio['total_no_ciclo']), (Decimal('5'), Decimal('5')))
        # Aplicações nos dias 7, 14, ..., 42: 6 vezes 1 kg
        self.assertEqual((manejo['aplicacoes_no_ciclo'], manejo['total_no_ciclo']), (6, Decimal('6')))
        self.assertEqual([(f['insumo'], f['falta']) for f in resultado['faltantes']], [('Adubo', Decimal('5'))])


class MisturaTests(TestCase):
    def setUp(self):
        self.calcio = Insumo.objects.create(nome='Nitrato de Cálcio', unidade='kg', quantidade_atual=10)
        self.magnesio = Insumo.objects.create(nome='Sulfato de Magnésio', unidade='kg', quantidade_atual=10)
        self.solucao = Insumo.objects.create(nome='Solução A', unidade='L', tipo=Insumo.TipoInsumo.MISTURA)
        InsumoComponente.objects.create(mistura=self.solucao, componente=self.calcio, quantidade_por_unidade='0.0008')
        InsumoComponente.objects.create(mistura=self.solucao, componente=self.magnesio,
                                        quantidade_por_unidade='0.0004')

    def test_usar_mistura_baixa_os_componentes(self):
        movimentos = estoque.registrar_saida(self.solucao, 1000, usuario=None, tipo=estoque.Tipo.SAIDA_MANUTENCAO)
        self.assertEqual([m.quantidade for m in movimentos], [Decimal('-0.8'), Decimal('-0.4')])
        self.calcio.refresh_from_db()
        self.assertEqual(self.calcio.quantidade_atual, Decimal('9.2'))
        self.assertIn('Solução A', movimentos[0].observacoes)

    def test_mistura_sem_saldo_de_um_componente_nao_baixa_nada(self):
        estoque.registrar_saida(self.magnesio, '9.9', usuario=None, tipo=estoque.Tipo.SAIDA_PLANTIO)
        with self.assertRaisesMessage(estoque.RegraDeNegocio, 'falta 0,3 kg de Sulfato de Magnésio'):
            estoque.registrar_saida(self.solucao, 1000, usuario=None, tipo=estoque.Tipo.SAIDA_MANUTENCAO)
        self.calcio.refresh_from_db()
        self.assertEqual(self.calcio.quantidade_atual, 10)

    def test_mistura_nao_recebe_entrada(self):
        with self.assertRaises(estoque.RegraDeNegocio):
            estoque.registrar_entrada(self.solucao, 5, usuario=None)


class RotaCulturaTests(APITestCase):
    def setUp(self):
        gerente = get_user_model().objects.create_user('gerente', password='x')
        gerente.groups.add(Group.objects.get_or_create(name='gerente')[0])
        self.client.force_authenticate(gerente)
        self.espuma = Insumo.objects.create(nome='Espuma', unidade='placa')
        self.adubo = Insumo.objects.create(nome='Adubo', unidade='kg')
        self.neem = Insumo.objects.create(nome='Neem', unidade='L')

    def test_cria_cultura_com_tres_insumos_numa_requisicao(self):
        resposta = self.client.post(URL, {**FICHA, 'nome_cultura': 'Alface', 'insumos_padrao': [
            {'insumo': self.espuma.pk, 'quantidade_por_m2': '0.05', 'fase': 'PLANTIO'},
            {'insumo': self.adubo.pk, 'quantidade_por_m2': '0.01', 'fase': 'MANUTENCAO', 'periodicidade_dias': 7},
            {'insumo': self.neem.pk, 'quantidade_por_m2': '0.002', 'fase': 'MANUTENCAO', 'periodicidade_dias': 14},
        ]}, format='json')
        self.assertEqual(resposta.status_code, 201, resposta.data)
        self.assertEqual(len(resposta.data['insumos_padrao']), 3)
        self.assertEqual(resposta.data['plantas_por_m2'], '16.00')

        # Editar com outra lista substitui a ficha inteira
        cultura_id = resposta.data['id']
        resposta = self.client.patch(f'{URL}{cultura_id}/', {'insumos_padrao': [
            {'insumo': self.adubo.pk, 'quantidade_por_m2': '0.02', 'fase': 'MANUTENCAO', 'periodicidade_dias': 7},
        ]}, format='json')
        self.assertEqual(resposta.status_code, 200)
        self.assertEqual(CulturaInsumoPadrao.objects.get(cultura_id=cultura_id).quantidade_por_m2, Decimal('0.02'))

    def test_ficha_invalida_nao_grava_nada(self):
        resposta = self.client.post(URL, {**FICHA, 'nome_cultura': 'Alface', 'insumos_padrao': [
            {'insumo': self.adubo.pk, 'quantidade_por_m2': '0.01', 'fase': 'MANUTENCAO'},
        ]}, format='json')
        self.assertEqual(resposta.status_code, 400)
        self.assertIn('periodicidade_dias', str(resposta.data))
        self.assertFalse(Cultura.objects.exists())

    def test_umidade_minima_maior_que_maxima(self):
        resposta = self.client.post(URL, {**FICHA, 'nome_cultura': 'X', 'umidade_minima': 90}, format='json')
        self.assertEqual(resposta.status_code, 400)
        self.assertIn('umidade_minima', resposta.data)

    def test_filtros_climaticos_busca_e_ordem(self):
        cultura('Alface', temperatura_maxima=24, umidade_maxima=85, tempo_medio_colheita=45)
        cultura('Tomate', temperatura_maxima=29, umidade_maxima=80, tempo_medio_colheita=90)
        cultura('Manjericão', temperatura_maxima=30, umidade_maxima=75, tempo_medio_colheita=50)

        def nomes(**filtros):
            return [c['nome_cultura'] for c in self.client.get(URL, filtros).data]

        self.assertEqual(nomes(tolera_temp_acima_de=28), ['Manjericão', 'Tomate'])
        self.assertEqual(nomes(tolera_umidade_acima_de=80), ['Alface', 'Tomate'])
        self.assertEqual(nomes(tolera_temp_acima_de=28, tolera_umidade_acima_de=80), ['Tomate'])
        self.assertEqual(nomes(busca='to'), ['Tomate'])
        self.assertEqual(nomes(ordering='-ciclo'), ['Tomate', 'Manjericão', 'Alface'])
        self.assertEqual(self.client.get(URL, {'tolera_temp_acima_de': 'quente'}).status_code, 400)

    def test_rota_de_consumo_estimado(self):
        alface = cultura()
        CulturaInsumoPadrao.objects.create(cultura=alface, insumo=self.espuma, quantidade_por_m2='0.05', fase='PLANTIO')
        resposta = self.client.get(f'{URL}{alface.pk}/consumo-estimado/', {'area_m2': '20'})
        self.assertEqual((resposta.status_code, resposta.data['plantas_estimadas']), (200, 320))
        self.assertEqual(resposta.data['itens'][0]['total_no_ciclo'], Decimal('1'))
        self.assertEqual(self.client.get(f'{URL}{alface.pk}/consumo-estimado/').status_code, 400)

    def test_catalogo_nao_traz_dados_de_cultivo(self):
        cultura()
        item = self.client.get(URL).data[0]
        for campo in ('lotes_ativos', 'proxima_colheita', 'total_colhido', 'taxa_producao'):
            self.assertNotIn(campo, item)

    def test_editar_ficha_com_manejo_ja_aplicado(self):
        from datetime import date, timedelta

        from estufa.models import Estufa
        from lotePlantio.fabricas import lote_de_teste
        from lotePlantio.models import ManejoExecucao
        from mesa.models import Mesa
        alface = cultura()
        manejo = CulturaInsumoPadrao.objects.create(cultura=alface, insumo=self.adubo, quantidade_por_m2='0.01',
                                                    fase='MANUTENCAO', periodicidade_dias=7)
        mesa = Mesa.objects.create(estufa=Estufa.objects.create(nome_setor='E', tipo_cultivo='x', area_m2=10),
                                   identificacao='M', area_m2=5)
        lote = lote_de_teste(alface, mesa, data_plantio=date.today() - timedelta(days=10))
        ManejoExecucao.objects.create(lote=lote, item_padrao=manejo, data=date.today())
        # Mudar a dose atualiza o mesmo item; tirar da lista desativa (o manejo já feito continua no histórico)
        url = f'{URL}{alface.pk}/'
        resposta = self.client.patch(url, {'insumos_padrao': [
            {'insumo': self.adubo.pk, 'quantidade_por_m2': '0.02', 'fase': 'MANUTENCAO', 'periodicidade_dias': 7},
        ]}, format='json')
        self.assertEqual(resposta.status_code, 200, resposta.data)
        manejo.refresh_from_db()
        self.assertEqual(manejo.quantidade_por_m2, Decimal('0.02'))
        resposta = self.client.patch(url, {'insumos_padrao': []}, format='json')
        self.assertEqual((resposta.status_code, resposta.data['insumos_padrao']), (200, []))
        manejo.refresh_from_db()
        self.assertFalse(manejo.ativo)


    def test_aproveitamento_real_por_cultura(self):
        from datetime import date, timedelta

        from estufa.models import Estufa
        from lotePlantio.fabricas import colheita_encerrada
        from mesa.models import Mesa
        alface, tomate = cultura(), cultura('Tomate')
        mesa = Mesa.objects.create(estufa=Estufa.objects.create(nome_setor='E', tipo_cultivo='x', area_m2=10),
                                   identificacao='M', area_m2=10)
        plantio = date.today() - timedelta(days=80)
        for colhido in ('27', '28.5'):  # esperado 30: 90% e 95%
            colheita_encerrada(alface, mesa, plantio, colhido, area_m2='10')
        resposta = self.client.get(f'{URL}aproveitamento/')
        self.assertEqual(resposta.status_code, 200)
        self.assertEqual(len(resposta.data), 1)  # tomate ainda sem colheita
        linha = resposta.data[0]
        self.assertEqual((linha['cultura_nome'], linha['colheitas'], linha['aproveitamento']), ('Alface', 2, 0.925))
        self.assertEqual(linha['esperado_pela_ficha'], 0.9)
        self.assertNotEqual(tomate.pk, linha['cultura_id'])
