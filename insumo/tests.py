from decimal import Decimal

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.test import TestCase
from rest_framework.test import APITestCase

from auditoria.models import LogAuditoria
from funcionarios.models import Funcionario
from GrennTech_backend.regras import RegraDeNegocio
from insumo import services as estoque
from insumo.models import Insumo, MovimentacaoInsumo

Tipo = MovimentacaoInsumo.Tipo
URL_MOV = '/api/movimentacoes-insumo/'


class Base:
    def setUp(self):
        self.gestor = get_user_model().objects.create_user('gestor', password='x')
        self.gestor.groups.add(Group.objects.get_or_create(name='gerente')[0])
        self.operador = get_user_model().objects.create_user('operador', password='x')
        Funcionario.objects.create(nome_completo='Gestora', cpf='1', usuario=self.gestor)
        Funcionario.objects.create(nome_completo='Operador', cpf='2', usuario=self.operador)
        self.adubo = Insumo.objects.create(nome='Nitrato de Cálcio', tipo='FE', unidade='kg')


class EstoqueServiceTests(Base, TestCase):
    def test_entrada_e_saida_atualizam_saldo_historico_e_auditoria(self):
        estoque.registrar_entrada(self.adubo, '10.5', usuario=self.gestor)
        saida = estoque.registrar_saida(self.adubo, 4, usuario=self.operador, motivo='Solução da mesa A1')
        self.adubo.refresh_from_db()
        self.assertEqual(self.adubo.quantidade_atual, Decimal('6.5'))
        self.assertEqual((saida.quantidade, saida.saldo_apos), (Decimal('-4'), Decimal('6.5')))
        self.assertEqual(saida.funcionario_id.nome_completo, 'Operador')
        log = LogAuditoria.objects.get(tipo=LogAuditoria.Tipo.SAIDA_MANUAL)
        self.assertEqual((log.usuario, log.entidade_tipo, log.entidade_id), (self.operador, 'movimentacaoinsumo',
                                                                            saida.pk))

    def test_saldo_negativo_bloqueado_sem_gravar_nada(self):
        estoque.registrar_entrada(self.adubo, 2, usuario=self.gestor)
        with self.assertRaisesMessage(RegraDeNegocio, 'Saldo insuficiente de Nitrato de Cálcio'):
            estoque.registrar_saida(self.adubo, 3, usuario=self.operador, motivo='uso')
        self.adubo.refresh_from_db()
        self.assertEqual(self.adubo.quantidade_atual, 2)
        self.assertEqual(MovimentacaoInsumo.objects.count(), 1)

    def test_saida_manual_perda_e_ajuste_exigem_justificativa(self):
        estoque.registrar_entrada(self.adubo, 5, usuario=self.gestor)
        for operacao in (lambda: estoque.registrar_saida(self.adubo, 1, usuario=self.gestor),
                         lambda: estoque.registrar_saida(self.adubo, 1, usuario=self.gestor, tipo=Tipo.PERDA),
                         lambda: estoque.ajustar(self.adubo, -1, usuario=self.gestor, motivo='  ')):
            with self.assertRaisesMessage(RegraDeNegocio, 'exige uma justificativa'):
                operacao()

    def test_quantidade_precisa_ser_positiva(self):
        for valor in (0, -2, 'abc'):
            with self.assertRaises(RegraDeNegocio):
                estoque.registrar_entrada(self.adubo, valor, usuario=self.gestor)

    def test_baixa_automatica_dispensa_justificativa(self):
        estoque.registrar_entrada(self.adubo, 5, usuario=self.gestor)
        mov = estoque.registrar_saida(self.adubo, 2, usuario=None, tipo=Tipo.SAIDA_PLANTIO,
                                      origem=estoque.Origem('lote', 7))
        self.assertEqual((mov.origem_tipo, mov.origem_id, mov.funcionario_id), ('lote', 7, None))
        self.assertTrue(LogAuditoria.objects.filter(tipo=LogAuditoria.Tipo.BAIXA_AUTOMATICA).exists())

    def test_ajuste_com_sinal(self):
        estoque.registrar_entrada(self.adubo, 5, usuario=self.gestor)
        estoque.ajustar(self.adubo, '-1.25', usuario=self.gestor, motivo='Inventário de novembro')
        self.adubo.refresh_from_db()
        self.assertEqual(self.adubo.quantidade_atual, Decimal('3.75'))

    def test_estorno_desfaz_uma_vez_e_mantem_original(self):
        entrada = estoque.registrar_entrada(self.adubo, 5, usuario=self.gestor)
        estorno = estoque.estornar(entrada, usuario=self.gestor, motivo='Lançada em duplicidade')
        self.adubo.refresh_from_db()
        self.assertEqual((self.adubo.quantidade_atual, estorno.quantidade), (0, Decimal('-5')))
        self.assertEqual(estorno.estorno_de, entrada)
        with self.assertRaisesMessage(RegraDeNegocio, 'já foi estornada'):
            estoque.estornar(entrada, usuario=self.gestor, motivo='de novo')
        with self.assertRaisesMessage(RegraDeNegocio, 'não pode ser estornado'):
            estoque.estornar(estorno, usuario=self.gestor, motivo='desfazer')

    def test_estorno_que_deixaria_saldo_negativo_e_bloqueado(self):
        entrada = estoque.registrar_entrada(self.adubo, 5, usuario=self.gestor)
        estoque.registrar_saida(self.adubo, 4, usuario=self.gestor, motivo='uso')
        with self.assertRaisesMessage(RegraDeNegocio, 'Saldo insuficiente'):
            estoque.estornar(entrada, usuario=self.gestor, motivo='errada')

    def test_movimentacao_e_imutavel(self):
        mov = estoque.registrar_entrada(self.adubo, 5, usuario=self.gestor)
        mov.quantidade = 50
        with self.assertRaises(PermissionError):
            mov.save()
        with self.assertRaises(PermissionError):
            mov.delete()

    def test_faltantes_soma_necessidades_do_mesmo_insumo(self):
        estoque.registrar_entrada(self.adubo, 3, usuario=self.gestor)
        substrato = Insumo.objects.create(nome='Substrato', unidade='saco', quantidade_atual=0)
        falta = estoque.faltantes([(self.adubo, 2), (self.adubo, 2), (substrato, 1)])
        self.assertEqual([(f['insumo'], f['falta']) for f in falta], [('Nitrato de Cálcio', 1), ('Substrato', 1)])


class RotasEstoqueTests(Base, APITestCase):
    def test_saida_manual_sem_justificativa_retorna_400(self):
        estoque.registrar_entrada(self.adubo, 5, usuario=self.gestor)
        self.client.force_authenticate(self.operador)
        resposta = self.client.post(URL_MOV, {'insumo_id': self.adubo.pk, 'tipo_movimentacao': 'SAIDA_MANUAL',
                                              'quantidade': 1})
        self.assertEqual(resposta.status_code, 400)
        self.assertIn('justificativa', resposta.data['error'])

    def test_rotulo_antigo_do_front_continua_aceito(self):
        self.client.force_authenticate(self.gestor)
        resposta = self.client.post(URL_MOV, {'insumo_id': self.adubo.pk, 'tipo_movimentacao': 'Entrada',
                                              'quantidade': '2,5'.replace(',', '.'), 'motivo': 'Compra'})
        self.assertEqual(resposta.status_code, 201)
        self.assertEqual((resposta.data['tipo_movimentacao'], resposta.data['saldo_apos']),
                         ('ENTRADA_MANUAL', '2.500'))

    def test_operador_nao_lanca_entrada_nem_estorna(self):
        entrada = estoque.registrar_entrada(self.adubo, 5, usuario=self.gestor)
        self.client.force_authenticate(self.operador)
        resposta = self.client.post(URL_MOV, {'insumo_id': self.adubo.pk, 'tipo_movimentacao': 'ENTRADA_MANUAL',
                                              'quantidade': 1})
        self.assertEqual(resposta.status_code, 403)
        resposta = self.client.post(f'{URL_MOV}{entrada.pk}/estornar/', {'motivo': 'x'})
        self.assertEqual(resposta.status_code, 403)

    def test_sem_edicao_nem_exclusao_pela_api(self):
        mov = estoque.registrar_entrada(self.adubo, 5, usuario=self.gestor)
        self.client.force_authenticate(self.gestor)
        self.assertEqual(self.client.delete(f'{URL_MOV}{mov.pk}/').status_code, 405)
        self.assertEqual(self.client.patch(f'{URL_MOV}{mov.pk}/', {'quantidade': 1}).status_code, 405)

    def test_estorno_e_filtros(self):
        estoque.registrar_entrada(self.adubo, 5, usuario=self.gestor)
        saida = estoque.registrar_saida(self.adubo, 1, usuario=self.operador, motivo='uso')
        self.client.force_authenticate(self.gestor)
        resposta = self.client.post(f'{URL_MOV}{saida.pk}/estornar/', {'motivo': 'Lançada na mesa errada'})
        self.assertEqual((resposta.status_code, resposta.data['saldo_apos']), (201, '5.000'))
        tipos = [m['tipo_movimentacao'] for m in self.client.get(URL_MOV, {'tipo': 'ESTORNO,SAIDA_MANUAL'}).data]
        self.assertEqual(sorted(tipos), ['ESTORNO', 'SAIDA_MANUAL'])
        self.assertTrue(self.client.get(f'{URL_MOV}{saida.pk}/').data['estornada'])

    def test_saldo_do_insumo_nao_muda_pelo_cadastro(self):
        self.client.force_authenticate(self.gestor)
        resposta = self.client.post('/api/insumos/', {'nome': 'Substrato', 'tipo': 'SB', 'unidade': 'saco',
                                                      'estoque_minimo': 2, 'saldo_inicial': 10})
        self.assertEqual(resposta.status_code, 201)
        insumo_id = resposta.data['id']
        self.client.patch(f'/api/insumos/{insumo_id}/', {'quantidade_atual': 999, 'nome': 'Substrato fino'})
        insumo = Insumo.objects.get(pk=insumo_id)
        self.assertEqual((insumo.nome, insumo.quantidade_atual), ('Substrato fino', 10))
        self.assertEqual(insumo.movimentacoes.get().tipo_movimentacao, Tipo.ENTRADA_MANUAL)
        self.assertEqual(LogAuditoria.objects.filter(tipo=LogAuditoria.Tipo.ALTERACAO_CADASTRO).count(), 2)

    def test_insumo_com_historico_nao_e_excluido(self):
        estoque.registrar_entrada(self.adubo, 1, usuario=self.gestor)
        self.client.force_authenticate(self.gestor)
        resposta = self.client.delete(f'/api/insumos/{self.adubo.pk}/')
        self.assertEqual(resposta.status_code, 400)
        self.assertIn('histórico', resposta.data['error'])
