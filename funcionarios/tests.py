from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from rest_framework.test import APITestCase

from cultura.models import Cultura
from estufa.models import Estufa
from funcionarios.models import Funcionario
from funcionarios.permissoes import eh_admin, eh_gestor
from insumo.models import Insumo
from mesa.models import Mesa

FICHA = {'nome_cultura': 'Alface', 'categoria': 'folhosa', 'tempo_medio_colheita': 45, 'temperatura_minima': 15,
         'temperatura_maxima': 24, 'umidade_minima': 55, 'umidade_maxima': 85, 'espacamento_entre_plantas_cm': 25,
         'espacamento_entre_linhas_cm': 25, 'produtividade_media_kg_m2': 3}


def usuario_com_cargo(nome, cargo=None):
    usuario = get_user_model().objects.create_user(nome, password='x')
    if cargo:
        usuario.groups.add(Group.objects.get_or_create(name=cargo)[0])
    Funcionario.objects.create(nome_completo=nome.title(), cpf=nome, usuario=usuario)
    return usuario


class CargosTests(APITestCase):
    def test_gestor_e_admin_pelo_grupo_sem_diferenciar_maiusculas(self):
        operador = usuario_com_cargo('operador', 'operador')
        gerente = usuario_com_cargo('gerente', 'Gerente')
        admin = usuario_com_cargo('admin', 'admin')
        root = get_user_model().objects.create_superuser('root', password='x')
        self.assertEqual([eh_gestor(u) for u in (operador, gerente, admin, root)], [False, True, True, True])
        self.assertEqual([eh_admin(u) for u in (operador, gerente, admin, root)], [False, False, True, True])


class GestorEscreveTodosLeemTests(APITestCase):
    def setUp(self):
        self.operador = usuario_com_cargo('operador', 'operador')
        self.tecnico = usuario_com_cargo('tecnico', 'tecnico')
        self.gerente = usuario_com_cargo('gerente', 'gerente')
        self.estufa = Estufa.objects.create(nome_setor='Estufa 1', tipo_cultivo='Hidropônico', area_m2=100)
        self.mesa = Mesa.objects.create(identificacao='A1', estufa=self.estufa, area_m2=10)
        self.cultura = Cultura.objects.create(**FICHA)
        self.insumo = Insumo.objects.create(nome='Nitrato de cálcio', unidade='kg')

    def test_sem_login_recebe_401(self):
        for url in ('/api/cultura/', '/api/estufa/', '/api/mesa/', '/api/insumos/', '/api/funcionarios/'):
            self.assertEqual(self.client.get(url).status_code, 401, url)

    def test_operador_e_tecnico_consultam_os_cadastros(self):
        for usuario in (self.operador, self.tecnico):
            self.client.force_authenticate(usuario)
            for url in ('/api/cultura/', f'/api/cultura/{self.cultura.pk}/', '/api/estufa/', '/api/mesa/',
                        '/api/insumos/', '/api/cultura/aproveitamento/'):
                self.assertEqual(self.client.get(url).status_code, 200, (usuario, url))

    def test_operador_nao_cria_altera_nem_exclui_cadastros(self):
        self.client.force_authenticate(self.operador)
        tentativas = [
            ('post', '/api/cultura/', {**FICHA, 'nome_cultura': 'Rúcula'}),
            ('patch', f'/api/cultura/{self.cultura.pk}/', {'tempo_medio_colheita': 50}),
            ('delete', f'/api/cultura/{self.cultura.pk}/', None),
            ('post', '/api/estufa/', {'nome_setor': 'Estufa 2', 'tipo_cultivo': 'Solo', 'area_m2': 50}),
            ('patch', f'/api/estufa/{self.estufa.pk}/', {'area_m2': 200}),
            ('post', '/api/mesa/', {'identificacao': 'A2', 'estufa': self.estufa.pk, 'area_m2': 5}),
            ('delete', f'/api/mesa/{self.mesa.pk}/', None),
            ('post', '/api/insumos/', {'nome': 'Calcário', 'unidade': 'kg'}),
            ('patch', f'/api/insumos/{self.insumo.pk}/', {'nome': 'Outro nome'}),
            ('delete', f'/api/insumos/{self.insumo.pk}/', None),
        ]
        for metodo, url, dados in tentativas:
            resposta = getattr(self.client, metodo)(url, dados, format='json')
            self.assertEqual(resposta.status_code, 403, (metodo, url))
            self.assertEqual(str(resposta.data['detail']), 'Apenas gerentes e administradores alteram cadastros.')
        self.assertEqual(Cultura.objects.count(), 1)
        self.assertEqual(Estufa.objects.count(), 1)
        self.assertEqual(Mesa.objects.count(), 1)
        self.assertEqual(Insumo.objects.get().nome, 'Nitrato de cálcio')

    def test_gerente_altera_cadastros(self):
        self.client.force_authenticate(self.gerente)
        resposta = self.client.post('/api/estufa/', {'nome_setor': 'Estufa 2', 'tipo_cultivo': 'Solo',
                                                      'area_m2': 50}, format='json')
        self.assertEqual(resposta.status_code, 201, resposta.data)
        resposta = self.client.patch(f'/api/insumos/{self.insumo.pk}/', {'nome': 'Nitrato de cálcio 25 kg'},
                                     format='json')
        self.assertEqual(resposta.status_code, 200, resposta.data)
        self.assertEqual(self.client.delete(f'/api/insumos/{self.insumo.pk}/').status_code, 204)

    def test_operador_continua_lancando_saida_de_insumo(self):
        self.client.force_authenticate(self.gerente)
        self.client.post('/api/movimentacoes-insumo/', {'insumo_id': self.insumo.pk, 'quantidade': 10,
                                                        'tipo_movimentacao': 'ENTRADA_MANUAL'}, format='json')
        self.client.force_authenticate(self.operador)
        resposta = self.client.post('/api/movimentacoes-insumo/', {'insumo_id': self.insumo.pk, 'quantidade': 2,
                                                                   'tipo_movimentacao': 'SAIDA_MANUAL',
                                                                   'motivo': 'Uso na mesa A1'}, format='json')
        self.assertEqual(resposta.status_code, 201, resposta.data)


class AdminEscreveTodosLeemTests(APITestCase):
    def setUp(self):
        self.operador = usuario_com_cargo('operador', 'operador')
        self.gerente = usuario_com_cargo('gerente', 'gerente')
        self.admin = usuario_com_cargo('admin', 'admin')
        self.outro = Funcionario.objects.create(nome_completo='Sem login', cpf='999')

    def test_qualquer_cargo_ve_e_edita_o_proprio_perfil(self):
        self.client.force_authenticate(self.operador)
        self.assertEqual(self.client.get('/api/funcionarios/me/').status_code, 200)
        resposta = self.client.patch('/api/funcionarios/me/', {'telefone': '19 99999-0000'}, format='json')
        self.assertEqual(resposta.status_code, 200, resposta.data)
        self.assertEqual(Funcionario.objects.get(usuario=self.operador).telefone, '19 99999-0000')

    def test_operador_e_gerente_nao_gerenciam_usuarios(self):
        for usuario in (self.operador, self.gerente):
            self.client.force_authenticate(usuario)
            self.assertEqual(self.client.get('/api/funcionarios/').status_code, 200)
            novo = {'nome_completo': 'Novo', 'cpf': '123'}
            self.assertEqual(self.client.post('/api/funcionarios/', novo, format='json').status_code, 403)
            self.assertEqual(self.client.patch(f'/api/funcionarios/{self.outro.pk}/', {'telefone': '1'},
                                               format='json').status_code, 403)
            self.assertEqual(self.client.delete(f'/api/funcionarios/{self.outro.pk}/').status_code, 403)
        self.assertTrue(Funcionario.objects.filter(pk=self.outro.pk).exists())

    def test_admin_gerencia_usuarios(self):
        self.client.force_authenticate(self.admin)
        resposta = self.client.post('/api/funcionarios/', {'nome_completo': 'Novo', 'cpf': '123'}, format='json')
        self.assertEqual(resposta.status_code, 201, resposta.data)
        self.assertEqual(self.client.delete(f'/api/funcionarios/{self.outro.pk}/').status_code, 204)
