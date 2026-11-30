from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.test import TestCase
from rest_framework.test import APITestCase

from auditoria import services
from auditoria.models import LogAuditoria
from cultura.models import Cultura

URL = '/api/auditoria/'
DADOS_CULTURA = {'nome_cultura': 'Alface', 'tempo_medio_colheita': 45, 'temperatura_minima': 15,
                 'temperatura_maxima': 25, 'umidade_minima': 55, 'umidade_maxima': 85,
                'espacamento_entre_plantas_cm': 25, 'espacamento_entre_linhas_cm': 25, 'produtividade_media_kg_m2': 3}


class LogTests(TestCase):
    def test_log_e_imutavel(self):
        log = services.registrar(services.Tipo.ALERTA, None, None, 'Temperatura alta',
                                 entidade_tipo='mesa', entidade_id=1)
        log.descricao = 'outra'
        with self.assertRaises(PermissionError):
            log.save()
        with self.assertRaises(PermissionError):
            log.delete()

    def test_diferenca_so_dos_campos_alterados(self):
        antes, depois = services.diferenca({'a': 1, 'b': 2}, {'a': 1, 'b': 3})
        self.assertEqual((antes, depois), ({'b': 2}, {'b': 3}))


class RotaAuditoriaTests(APITestCase):
    def setUp(self):
        self.gestor = get_user_model().objects.create_user('gestor', password='x')
        self.gestor.groups.add(Group.objects.get_or_create(name='admin')[0])
        self.operador = get_user_model().objects.create_user('operador', password='x')

    def test_cadastro_gera_log_de_criacao_edicao_e_exclusao(self):
        self.client.force_authenticate(self.gestor)
        cultura_id = self.client.post('/api/cultura/', DADOS_CULTURA).data['id']
        self.client.patch(f'/api/cultura/{cultura_id}/', {'tempo_medio_colheita': 50})
        self.client.delete(f'/api/cultura/{cultura_id}/')
        logs = list(LogAuditoria.objects.filter(entidade_tipo='cultura', entidade_id=cultura_id).order_by('id'))
        self.assertEqual([log.detalhes['acao'] for log in logs], ['criou', 'alterou', 'excluiu'])
        self.assertEqual((logs[1].antes, logs[1].depois),
                         ({'tempo_medio_colheita': 45}, {'tempo_medio_colheita': 50}))
        self.assertTrue(all(log.usuario == self.gestor for log in logs))
        self.assertFalse(Cultura.objects.exists())

    def test_somente_gestor_le_e_filtra(self):
        services.registrar(services.Tipo.ALERTA, None, None, 'Umidade baixa na A1', entidade_tipo='mesa',
                           entidade_id=1)
        services.registrar(services.Tipo.ESTORNO, self.gestor, None, 'Estorno #3', entidade_tipo='x',
                           entidade_id=3)
        self.client.force_authenticate(self.operador)
        self.assertEqual(self.client.get(URL).status_code, 403)

        self.client.force_authenticate(self.gestor)
        self.assertEqual(len(self.client.get(URL).data), 2)
        filtrado = self.client.get(URL, {'tipo': 'ALERTA', 'busca': 'umidade'}).data
        self.assertEqual([log['descricao'] for log in filtrado], ['Umidade baixa na A1'])
        self.assertEqual(self.client.get(URL, {'usuario': self.gestor.pk}).data[0]['usuario_nome'], 'gestor')

    def test_csv_e_rota_antiga(self):
        services.registrar(services.Tipo.ALERTA, None, None, 'Calor na estufa', entidade_tipo='mesa',
                           entidade_id=2)
        self.client.force_authenticate(self.gestor)
        resposta = self.client.get(f'{URL}csv/')
        self.assertEqual(resposta['Content-Type'], 'text/csv; charset=utf-8')
        self.assertIn('Calor na estufa', resposta.content.decode('utf-8'))
        antiga = self.client.get('/api/funcionarios/auditoria/').data
        self.assertEqual((antiga[0]['detalhes'], antiga[0]['usuario']), ('Calor na estufa', 'Sistema'))

    def test_sem_escrita_pela_api(self):
        self.client.force_authenticate(self.gestor)
        self.assertEqual(self.client.post(URL, {'descricao': 'x'}).status_code, 405)
