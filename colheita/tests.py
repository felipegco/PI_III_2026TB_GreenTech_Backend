from datetime import date, timedelta
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.test import TestCase
from rest_framework.test import APITestCase

from auditoria.models import LogAuditoria
from colheita import services
from colheita.models import OrdemColheita
from cultura.models import Cultura, UnidadeVenda
from estoque import services as produto_estoque
from estoque.models import MovimentoProduto, ProdutoEstoque
from estufa.models import Estufa
from funcionarios.models import Funcionario
from GrennTech_backend.regras import RegraDeNegocio
from lotePlantio import services as producao
from lotePlantio.fabricas import lote_de_teste
from lotePlantio.models import LotePlantio, PerdaProducao
from mesa.models import Mesa

FICHA = {'tempo_medio_colheita': 80, 'temperatura_minima': 13, 'temperatura_maxima': 26, 'umidade_minima': 55,
         'umidade_maxima': 85, 'espacamento_entre_plantas_cm': 30, 'espacamento_entre_linhas_cm': 40,
         'produtividade_media_kg_m2': '3.5', 'fator_perda_padrao_pct': 15}
Status = LotePlantio.StatusPlantio


class Base:
    def setUp(self):
        self.usuario = get_user_model().objects.create_user('operador', password='x')
        Funcionario.objects.create(nome_completo='Operador', cpf='1', usuario=self.usuario)
        estufa = Estufa.objects.create(nome_setor='Estufa B', tipo_cultivo='Semi', area_m2=100)
        self.mesa = Mesa.objects.create(estufa=estufa, identificacao='B2', area_m2=40)
        self.morango = Cultura.objects.create(nome_cultura='Morango', **FICHA)
        self.bandeja = UnidadeVenda.objects.create(cultura=self.morango, nome='Bandeja 250 g', quantidade_base='0.25',
                                                   padrao=True)
        # 20 m² × 3,5 kg/m² = 70 kg esperados; 166 plantas (8,33/m²)
        self.lote = lote_de_teste(self.morango, self.mesa, area_m2='20', data_plantio=date.today() - timedelta(days=75))

    def ordem(self):
        return services.abrir_ordem(self.lote, usuario=self.usuario)

    def produto(self, unidade_venda=None):
        return ProdutoEstoque.objects.get(cultura=self.morango, unidade_venda=unidade_venda)


class OrdemColheitaTests(Base, TestCase):
    def test_colheitas_parciais_e_encerramento_com_perda_calculada(self):
        ordem = self.ordem()
        services.registrar_colheita(ordem, usuario=self.usuario, quantidade_colhida='30')
        services.registrar_colheita(ordem, usuario=self.usuario, quantidade_colhida='25.5')
        self.lote.refresh_from_db()
        self.assertEqual(self.lote.status, Status.ATIVO)  # parcial não encerra
        ordem = services.encerrar_ordem(ordem, usuario=self.usuario)
        self.assertEqual((ordem.colhido, ordem.perda, ordem.perda_pct), (Decimal('55.5'), Decimal('14.5'), Decimal('20.71')))
        self.lote.refresh_from_db()
        self.assertEqual(self.lote.status, Status.COLHIDO)
        self.assertTrue(LogAuditoria.objects.filter(tipo='COLHEITA', detalhes__acao='encerrou').exists())

    def test_nunca_duas_ordens_abertas(self):
        self.assertEqual(self.ordem(), self.ordem())
        self.assertEqual(OrdemColheita.objects.count(), 1)

    def test_ordem_so_abre_quando_alguem_colhe(self):
        LotePlantio.objects.filter(pk=self.lote.pk).update(data_prevista_colheita=date.today())
        self.assertFalse(OrdemColheita.objects.exists())  # chegar à data não abre nada sozinho
        services.registrar_colheita(self.ordem(), usuario=self.usuario, quantidade_colhida='1')
        self.assertEqual(OrdemColheita.objects.get().lote, self.lote)

    def test_encerrar_sem_colheita_e_cancelar_com_colheita_sao_recusados(self):
        ordem = self.ordem()
        with self.assertRaisesMessage(RegraDeNegocio, 'Registre ao menos uma colheita'):
            services.encerrar_ordem(ordem, usuario=self.usuario)
        services.registrar_colheita(ordem, usuario=self.usuario, quantidade_colhida='1')
        with self.assertRaisesMessage(RegraDeNegocio, 'encerre em vez de cancelar'):
            services.cancelar_ordem(ordem, usuario=self.usuario)

    def test_conversao_kg_para_bandejas_com_sobra_a_granel(self):
        colheita = services.registrar_colheita(self.ordem(), usuario=self.usuario, quantidade_colhida='10.1',
                                               unidade_venda=self.bandeja)
        self.assertEqual(colheita.quantidade_unidades, Decimal('40.4'))
        self.assertEqual(self.produto(self.bandeja).saldo, 40)
        self.assertEqual(self.produto().saldo, Decimal('0.1'))  # 0,1 kg não fecha uma bandeja

    def test_informar_bandejas_calcula_os_kg(self):
        colheita = services.registrar_colheita(self.ordem(), usuario=self.usuario, unidade_venda=self.bandeja,
                                               quantidade_unidades=12)
        self.assertEqual(colheita.quantidade_colhida, Decimal('3'))
        self.assertEqual(self.produto(self.bandeja).saldo, 12)

    def test_embalagem_de_outra_cultura(self):
        alface = Cultura.objects.create(nome_cultura='Alface', **FICHA)
        caixa = UnidadeVenda.objects.create(cultura=alface, nome='Caixa', quantidade_base=12)
        with self.assertRaisesMessage(RegraDeNegocio, 'não é de Morango'):
            services.registrar_colheita(self.ordem(), usuario=self.usuario, quantidade_colhida=5, unidade_venda=caixa)


class ProdutoEstoqueTests(Base, TestCase):
    def setUp(self):
        super().setUp()
        services.registrar_colheita(self.ordem(), usuario=self.usuario, unidade_venda=self.bandeja,
                                    quantidade_unidades=20)
        self.bandejas = self.produto(self.bandeja)

    def test_venda_baixa_e_nao_passa_do_saldo(self):
        produto_estoque.registrar_saida(self.bandejas, 15, tipo='SAIDA_VENDA', usuario=self.usuario)
        self.bandejas.refresh_from_db()
        self.assertEqual(self.bandejas.saldo, 5)
        with self.assertRaisesMessage(RegraDeNegocio, 'Saldo insuficiente'):
            produto_estoque.registrar_saida(self.bandejas, 6, tipo='SAIDA_VENDA', usuario=self.usuario)
        self.assertTrue(LogAuditoria.objects.filter(tipo='CONVERSAO_VENDA').exists())

    def test_perda_pos_colheita_exige_justificativa_e_estorno_desfaz(self):
        with self.assertRaisesMessage(RegraDeNegocio, 'exige uma justificativa'):
            produto_estoque.registrar_saida(self.bandejas, 2, tipo='SAIDA_PERDA', usuario=self.usuario)
        perda = produto_estoque.registrar_saida(self.bandejas, 2, tipo='SAIDA_PERDA', usuario=self.usuario,
                                                justificativa='Amassadas')
        produto_estoque.estornar(perda, usuario=self.usuario, motivo='Eram de outro lote')
        self.bandejas.refresh_from_db()
        self.assertEqual(self.bandejas.saldo, 20)
        with self.assertRaises(PermissionError):
            perda.delete()

    def test_entrada_da_colheita_nao_se_estorna(self):
        entrada = MovimentoProduto.objects.get(tipo='ENTRADA_COLHEITA')
        with self.assertRaisesMessage(RegraDeNegocio, 'Só vendas e perdas'):
            produto_estoque.estornar(entrada, usuario=self.usuario, motivo='x')


class PerdaNoCultivoTests(Base, TestCase):
    def test_perda_parcial_em_kg_reduz_o_esperado_sem_mudar_o_status(self):
        producao.registrar_perda(self.lote, quantidade='7', unidade='KG', motivo='PRAGA', usuario=self.usuario)
        self.lote.refresh_from_db()
        self.assertEqual((self.lote.perda_acumulada, self.lote.status), (Decimal('7'), Status.ATIVO))
        self.assertEqual(producao.esperado_restante(self.lote), Decimal('63'))

    def test_perda_em_plantas_converte_pela_producao_por_planta(self):
        perda = producao.registrar_perda(self.lote, quantidade='10', unidade='UN', motivo='DOENCA', usuario=self.usuario)
        # 70 kg / 166 plantas = 0,4217 kg por planta
        self.assertEqual(perda.quantidade_base, Decimal('4.217'))

    def test_perdas_que_somam_tudo_encerram_o_lote_e_cancelam_a_ordem(self):
        ordem = self.ordem()
        producao.registrar_perda(self.lote, quantidade='50', unidade='KG', motivo='CLIMA', usuario=self.usuario)
        # A segunda zera o esperado: só encerra o lote com a confirmação de quem registra
        with self.assertRaisesMessage(RegraDeNegocio, 'Confirme o encerramento'):
            producao.registrar_perda(self.lote, quantidade='30', unidade='KG', motivo='CLIMA', usuario=self.usuario)
        producao.registrar_perda(self.lote, quantidade='30', unidade='KG', motivo='CLIMA', usuario=self.usuario,
                                 confirmar_encerramento=True)
        self.lote.refresh_from_db()
        self.assertEqual((self.lote.status, self.lote.perda_acumulada), (Status.PERDIDO, Decimal('70')))
        ordem.refresh_from_db()
        self.assertEqual(ordem.status, 'CANCELADA')

    def test_cultura_por_unidade_nao_aceita_perda_em_kg(self):
        self.morango.unidade_base = 'UN'
        self.morango.save()
        lote = lote_de_teste(self.morango, self.mesa, area_m2='5')
        with self.assertRaisesMessage(RegraDeNegocio, 'informe a perda em plantas'):
            producao.registrar_perda(lote, quantidade='1', unidade='KG', motivo='PRAGA', usuario=self.usuario)


class RotasTests(Base, APITestCase):
    def setUp(self):
        super().setUp()
        self.client.force_authenticate(self.usuario)

    def test_fluxo_pela_api(self):
        resposta = self.client.post('/api/colheita/', {'lote_id': self.lote.pk, 'unidade_venda': self.bandeja.pk,
                                                       'quantidade_unidades': 100}, format='json')
        self.assertEqual(resposta.status_code, 201, resposta.data)
        ordem = self.client.get('/api/ordens-colheita/', {'status': 'PENDENTE'}).data[0]
        self.assertEqual((Decimal(ordem['colhido_ate_agora']), len(ordem['colheitas'])), (Decimal('25'), 1))
        encerrada = self.client.post(f'/api/ordens-colheita/{ordem["id"]}/encerrar/').data
        self.assertEqual(Decimal(encerrada['perda']), Decimal('45'))

        produto = self.client.get('/api/produtos-estoque/', {'com_saldo': 1}).data[0]
        self.assertEqual((Decimal(produto['saldo']), Decimal(produto['saldo_na_unidade_base'])), (Decimal('100'), Decimal('25')))
        venda = self.client.post('/api/movimentos-produto/', {'produto': produto['id'], 'tipo': 'SAIDA_VENDA',
                                                              'quantidade': 40, 'justificativa': 'Feira'})
        self.assertEqual((venda.status_code, Decimal(venda.data['saldo_apos'])), (201, Decimal('60')))
        sem_motivo = self.client.post('/api/movimentos-produto/', {'produto': produto['id'], 'tipo': 'SAIDA_PERDA',
                                                                   'quantidade': 1})
        self.assertEqual(sem_motivo.status_code, 400)

    def test_perda_parcial_e_resumo_por_motivo(self):
        url = f'/api/lotes/{self.lote.pk}/registrar_perda/'
        self.assertEqual(self.client.post(url, {'motivo': 'PRAGA', 'quantidade': 2, 'unidade': 'KG'}).status_code, 200)
        self.assertEqual(self.client.post(url, {'motivo': 'PRAGA'}).status_code, 400)  # sem quantidade nem total
        self.client.post(url, {'motivo': 'CLIMA', 'quantidade': 1, 'unidade': 'KG'})
        lote = self.client.get(f'/api/lotes/{self.lote.pk}/').data
        self.assertEqual(Decimal(lote['perda_acumulada']), Decimal('3'))
        resumo = self.client.get('/api/perdas/resumo/').data
        self.assertEqual([(m['chave'], m['total']) for m in resumo['por_motivo']],
                         [('PRAGA', Decimal('2')), ('CLIMA', Decimal('1'))])
        self.assertEqual(PerdaProducao.objects.count(), 2)

    def test_embalagens_gravadas_com_a_ficha_e_desativadas_se_usadas(self):
        services.registrar_colheita(self.ordem(), usuario=self.usuario, unidade_venda=self.bandeja, quantidade_unidades=4)
        self.client.force_authenticate(get_user_model().objects.create_superuser('admin', password='x'))
        resposta = self.client.patch(f'/api/cultura/{self.morango.pk}/', {'unidades_venda': [
            {'nome': 'Caixa 2 kg', 'quantidade_base': '2', 'padrao': True},
        ]}, format='json')
        self.assertEqual(resposta.status_code, 200, resposta.data)
        self.assertEqual([u['nome'] for u in resposta.data['unidades_venda']], ['Caixa 2 kg'])
        self.bandeja.refresh_from_db()
        self.assertFalse(self.bandeja.ativa)  # usada em colheita: some da ficha, fica no histórico
        dupla = self.client.patch(f'/api/cultura/{self.morango.pk}/', {'unidades_venda': [
            {'nome': 'A', 'quantidade_base': 1, 'padrao': True}, {'nome': 'B', 'quantidade_base': 2, 'padrao': True},
        ]}, format='json')
        self.assertEqual(dupla.status_code, 400)
