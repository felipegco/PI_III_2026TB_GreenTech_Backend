import csv
import io
from datetime import date, datetime
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.test import SimpleTestCase
from django.utils import timezone
from rest_framework.test import APITestCase

from cultura.models import Cultura
from estufa.models import Estufa
from lotePlantio.fabricas import lote_de_teste
from mesa.models import Mesa
from relatorios.formatos import data, data_hora, numero, percentual

URL = '/api/relatorios/geral/'
FICHA = {'tempo_medio_colheita': 45, 'temperatura_minima': 15, 'temperatura_maxima': 24, 'umidade_minima': 55,
         'umidade_maxima': 85, 'espacamento_entre_plantas_cm': 25, 'espacamento_entre_linhas_cm': 25,
         'produtividade_media_kg_m2': 3}


def usuario(nome, cargo):
    pessoa = get_user_model().objects.create_user(nome, password='x', first_name=nome.title())
    pessoa.groups.add(Group.objects.get_or_create(name=cargo)[0])
    return pessoa


class FormatosTests(SimpleTestCase):
    def test_numero_no_formato_brasileiro_sem_zeros_sobrando(self):
        self.assertEqual(numero('210.00'), '210')
        self.assertEqual(numero(Decimal('7.625'), 2), '7,62')
        self.assertEqual(numero(1.4381), '1,438')
        self.assertEqual(numero(None), '')
        self.assertEqual(percentual(0.9388), '93,9')

    def test_datas_no_formato_brasileiro_e_no_fuso_local(self):
        self.assertEqual(data('2026-12-15'), '15/12/2026')
        self.assertEqual(data(date(2026, 1, 2)), '02/01/2026')
        self.assertEqual(data_hora('2026-12-04T12:41:00+00:00'), '04/12/2026 09:41')
        self.assertEqual(data_hora(timezone.make_aware(datetime(2026, 12, 4, 8, 5))), '04/12/2026 08:05')
        self.assertEqual(data_hora(None), '')


class RelatorioGeralTests(APITestCase):
    def setUp(self):
        estufa = Estufa.objects.create(nome_setor='Estufa A', tipo_cultivo='Hidroponia', area_m2=100)
        mesa = Mesa.objects.create(estufa=estufa, identificacao='A1', area_m2=20)
        self.lote = lote_de_teste(Cultura.objects.create(nome_cultura='Alface Crespa', **FICHA), mesa, area_m2='4')

    def baixar(self, pessoa):
        self.client.force_authenticate(pessoa)
        resposta = self.client.get(URL)
        self.assertEqual(resposta.status_code, 200)
        self.assertTrue(resposta['Content-Disposition'].startswith('attachment; filename="greentech-relatorio-geral-'))
        conteudo = resposta.content.decode('utf-8')
        self.assertTrue(conteudo.startswith('﻿'))
        return list(csv.reader(io.StringIO(conteudo.lstrip('﻿')), delimiter=';'))

    def secoes(self, linhas):
        return [linhas[i + 1][0] for i, linha in enumerate(linhas[:-1]) if not linha and linhas[i + 1]]

    def test_exige_login(self):
        self.assertEqual(self.client.get(URL).status_code, 401)

    def test_gerente_recebe_todas_as_secoes(self):
        linhas = self.baixar(usuario('carla', 'gerente'))
        self.assertEqual(linhas[0], ['Relatório geral GreenTech'])
        self.assertEqual(linhas[2], ['Gerado por', 'Carla (gerente)'])
        secoes = self.secoes(linhas)
        self.assertIn('Equipe', secoes)
        self.assertIn('Auditoria (últimos 1000 registros)', secoes)
        self.assertEqual(len(secoes), 22)
        inicio = linhas.index(['Lotes'])
        self.assertEqual(linhas[inicio + 1][:3], ['Código', 'Cultura', 'Estufa'])
        self.assertEqual(linhas[inicio + 2][:5], [self.lote.codigo, 'Alface Crespa', 'Estufa A', 'A1', '4'])

    def test_operador_nao_recebe_equipe_nem_auditoria(self):
        linhas = self.baixar(usuario('rafael', 'operador'))
        secoes = self.secoes(linhas)
        self.assertNotIn('Equipe', secoes)
        self.assertNotIn('Auditoria (últimos 1000 registros)', secoes)
        self.assertEqual(len(secoes), 20)
        self.assertIn(['Seções sem acesso para o seu cargo', 'Equipe, Auditoria (últimos 1000 registros)'], linhas)

    def test_secao_vazia_avisa_sem_registros(self):
        linhas = self.baixar(usuario('carla', 'gerente'))
        inicio = linhas.index(['Perdas no cultivo'])
        self.assertEqual(linhas[inicio + 2], ['Sem registros'])
