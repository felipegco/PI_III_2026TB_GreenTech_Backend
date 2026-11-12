from pathlib import Path

from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import SimpleTestCase
from rest_framework.test import APITestCase

from estoque.models import NotaFiscalImportada
from estoque.nota_fiscal import NotaFiscalErro, chave as chave_nfe, danfe, nfe_xml
from funcionarios.models import Funcionario
from insumo.models import Insumo

FIXTURES = Path(__file__).parent / 'fixtures_nf'
URL_LER = '/api/estoque/ocr-nota-fiscal/'
URL_CONFIRMAR = '/api/estoque/confirmar-lote-nf/'


def chave_valida(base='3526091234567800019955001000001234112345678'):
    return base + str(chave_nfe.digito_verificador(base))


def xml_nfe(chave=None, itens=None, total_produtos='400.00', raiz='nfeProc'):
    chave = chave or chave_valida()
    itens = itens or [('0001', 'Nitrato de Calcio', 'KG', '2.0000', '150.0000000000', '300.00'),
                      ('0002', 'Substrato fibra de coco', 'UN', '5.0000', '20.0000000000', '100.00')]
    dets = ''.join(
        f'<det nItem="{i}"><prod><cProd>{c}</cProd><xProd>{d}</xProd><NCM>31026000</NCM>'
        f'<uCom>{u}</uCom><qCom>{q}</qCom><vUnCom>{vu}</vUnCom><vProd>{vt}</vProd></prod></det>'
        for i, (c, d, u, q, vu, vt) in enumerate(itens, start=1)
    )
    nfe = (f'<NFe xmlns="http://www.portalfiscal.inf.br/nfe"><infNFe Id="NFe{chave}" versao="4.00">'
           f'<ide><serie>1</serie><nNF>1234</nNF><dhEmi>2026-09-15T10:30:00-03:00</dhEmi><tpNF>1</tpNF></ide>'
           f'<emit><CNPJ>12345678000199</CNPJ><xNome>AgroQuimica Solucoes Rurais Ltda</xNome></emit>'
           f'{dets}<total><ICMSTot><vProd>{total_produtos}</vProd><vNF>{total_produtos}</vNF></ICMSTot></total>'
           f'</infNFe></NFe>')
    if raiz == 'NFe':
        return nfe.encode()
    return f'<?xml version="1.0" encoding="UTF-8"?><nfeProc xmlns="http://www.portalfiscal.inf.br/nfe" versao="4.00">{nfe}</nfeProc>'.encode()


class ChaveTests(SimpleTestCase):
    def test_digito_verificador(self):
        self.assertTrue(chave_nfe.Chave(chave_valida()).valida)
        self.assertFalse(chave_nfe.Chave(chave_valida()[:43] + '0' if chave_valida()[-1] != '0' else chave_valida()[:43] + '1').valida)

    def test_campos_e_busca_com_espacos(self):
        chave = chave_valida()
        espacada = ' '.join(chave[i:i + 4] for i in range(0, 44, 4))
        encontrada = chave_nfe.encontrar(f'Chave de acesso\n{espacada[:39]}\n{espacada[40:]}\nConsulta')
        self.assertEqual(encontrada.numero, chave)
        self.assertEqual((encontrada.cnpj, encontrada.serie, encontrada.numero_nota, encontrada.ano_mes),
                         ('12345678000199', '1', '1234', '2026-09'))


class XmlTests(SimpleTestCase):
    def test_le_nota_com_protocolo_e_sem(self):
        for raiz in ('nfeProc', 'NFe'):
            nota = nfe_xml.ler(xml_nfe(raiz=raiz))
            self.assertEqual(nota['origem'], 'xml')
            self.assertEqual((nota['numero'], nota['serie'], nota['dataEmissao']), ('1234', '1', '2026-09-15'))
            self.assertEqual(nota['fornecedor'], 'AgroQuimica Solucoes Rurais Ltda')
            self.assertEqual(nota['cnpjFornecedor'], '12345678000199')
            self.assertEqual(nota['chaveAcesso'], chave_valida())
            self.assertEqual(nota['valorTotal'], 400.0)
            self.assertEqual([(i['descricao'], i['quantidade'], i['unidade'], i['valor']) for i in nota['itens']],
                             [('Nitrato de Calcio', 2.0, 'KG', 300.0), ('Substrato fibra de coco', 5.0, 'UN', 100.0)])
            self.assertEqual(nota['avisos'], [])

    def test_item_que_nao_fecha_vira_aviso(self):
        nota = nfe_xml.ler(xml_nfe(itens=[('1', 'Adubo', 'KG', '2.0000', '150.00', '310.00')], total_produtos='310.00'))
        self.assertTrue(nota['itens'][0]['conferir'])
        self.assertIn('Item 1', nota['avisos'][0])

    def test_rejeita_outros_documentos_e_xml_invalido(self):
        with self.assertRaisesMessage(NotaFiscalErro, 'CT-e'):
            nfe_xml.ler(b'<cteProc xmlns="http://www.portalfiscal.inf.br/cte"></cteProc>')
        with self.assertRaisesMessage(NotaFiscalErro, 'XML válido'):
            nfe_xml.ler(b'<NFe><infNFe>')
        with self.assertRaises(NotaFiscalErro):
            nfe_xml.ler(b'<?xml version="1.0"?><!DOCTYPE x [<!ENTITY a "aaaa">]><NFe>&a;</NFe>')


def palavra(texto, x0, top, tamanho=7.0):
    return {'text': texto, 'x0': x0, 'x1': x0 + len(texto) * 3.5, 'top': top, 'bottom': top + 7, 'size': tamanho}


class DanfeTests(SimpleTestCase):
    def ler_fixture(self, nome):
        paginas, texto = danfe.palavras_do_pdf((FIXTURES / nome).read_bytes())
        return danfe.ler(paginas, texto)

    def test_nota_com_icms(self):
        nota = self.ler_fixture('danfe_saida.pdf')
        self.assertEqual((nota['numero'], nota['serie'], nota['dataEmissao']), ('1234', '1', '2026-09-15'))
        self.assertEqual((nota['fornecedor'], nota['cnpjFornecedor']), ('Empresa Exemplo Teste LTDA', '12345678000199'))
        self.assertEqual(nota['valorTotal'], 400.0)
        self.assertEqual([(i['codigo'], i['descricao'], i['quantidade'], i['valorUnitario'], i['valor']) for i in nota['itens']],
                         [('0001', 'Produto de Teste A', 2.0, 150.0, 300.0), ('0002', 'Produto de Teste B', 5.0, 20.0, 100.0)])

    def test_nota_simples_nacional_com_codigo_alfanumerico(self):
        """Era a nota que falhava: sem colunas de ICMS, coluna CSOSN, código MUDA-001 e descrição longa."""
        nota = self.ler_fixture('danfe_entrada_mudas.pdf')
        self.assertEqual(nota['fornecedor'], 'Viveiro Flora Exemplo LTDA ME')
        self.assertEqual((nota['numero'], nota['dataEmissao'], nota['valorTotal']), ('5678', '2026-09-22', 375.0))
        item, = nota['itens']
        self.assertEqual(item['codigo'], 'MUDA-001')
        self.assertEqual(item['descricao'], 'Muda de Ficus lyrata (Figueira-lira) - vaso 15cm')
        self.assertEqual((item['ncm'], item['quantidade'], item['valor']), ('0602.90.90', 10.0, 350.0))
        self.assertEqual(nota['chaveAcesso'], '41260800000000000277550010000056781987654321')
        self.assertIn('dígito verificador', nota['avisos'][0])  # nota de teste: chave inventada

    def test_descricao_em_duas_linhas_e_numeros_alinhados_a_direita(self):
        titulos = [palavra('CODIGO', 20, 100), palavra('DESCRICAO', 70, 100), palavra('UNID', 250, 100),
                   palavra('QUANT', 290, 100), palavra('VALOR', 340, 100), palavra('UNIT', 362, 100),
                   palavra('VALOR', 410, 100), palavra('TOTAL', 432, 100)]
        linhas = [palavra('A1', 20, 115), palavra('Fertilizante', 70, 115), palavra('foliar', 115, 115),
                  palavra('KG', 250, 115), palavra('1.250,5', 285, 115), palavra('2,00', 355, 115),
                  palavra('2.501,00', 425, 115),
                  palavra('com', 70, 124), palavra('micronutrientes', 84, 124),
                  palavra('A2', 20, 135), palavra('Bandeja', 70, 135), palavra('UN', 250, 135),
                  palavra('3', 300, 135), palavra('10,00', 352, 135), palavra('30,00', 432, 135),
                  palavra('DADOS', 20, 160), palavra('ADICIONAIS', 45, 160)]
        itens = danfe._itens([(titulos + linhas, [])])
        self.assertEqual([(i['codigo'], i['descricao'], i['unidade'], i['quantidade'], i['valorUnitario'], i['valor'])
                          for i in itens],
                         [('A1', 'Fertilizante foliar com micronutrientes', 'KG', 1250.5, 2.0, 2501.0),
                          ('A2', 'Bandeja', 'UN', 3.0, 10.0, 30.0)])

    def test_pdf_ilegivel(self):
        with self.assertRaisesMessage(NotaFiscalErro, 'Não foi possível ler o PDF'):
            danfe.palavras_do_pdf(b'%PDF-1.4 corrompido')


class RotasNotaFiscalTests(APITestCase):
    def setUp(self):
        user = get_user_model().objects.create_user('estoquista', password='x')
        self.funcionario = Funcionario.objects.create(nome_completo='Rafael Souza', cpf='111.111.111-11', usuario=user)
        self.client.force_authenticate(user)

    def ler(self, nome, conteudo):
        return self.client.post(URL_LER, {'documento': SimpleUploadedFile(nome, conteudo)}, format='multipart')

    def confirmar(self, nota):
        payload = {k: nota[k] for k in ('numero', 'serie', 'dataEmissao', 'fornecedor', 'cnpjFornecedor',
                                         'chaveAcesso', 'valorTotal', 'origem')}
        payload['itens'] = [{**i, 'tipo': 'insumo'} for i in nota['itens']]
        return self.client.post(URL_CONFIRMAR, payload, format='json')

    def test_xml_lido_confirmado_e_bloqueado_na_segunda_vez(self):
        resposta = self.ler('nota.xml', xml_nfe())
        self.assertEqual(resposta.status_code, 200)
        self.assertEqual(resposta.data['origem'], 'xml')

        self.assertEqual(self.confirmar(resposta.data).status_code, 201)
        self.assertEqual(Insumo.objects.get(nome='Nitrato de Calcio').quantidade_atual, 2.0)
        registro = NotaFiscalImportada.objects.get()
        self.assertEqual((registro.chave_acesso, registro.origem, registro.funcionario), (chave_valida(), 'xml', self.funcionario))

        de_novo = self.ler('nota.xml', xml_nfe())
        self.assertEqual(de_novo.status_code, 409)
        self.assertIn('já foi importada', de_novo.data['error'])
        self.assertIn('Rafael Souza', de_novo.data['error'])
        self.assertEqual(self.confirmar(resposta.data).status_code, 409)
        self.assertEqual(Insumo.objects.get(nome='Nitrato de Calcio').quantidade_atual, 2.0)

    def test_pdf_que_falhava_agora_e_lido(self):
        resposta = self.ler('nota.pdf', (FIXTURES / 'danfe_entrada_mudas.pdf').read_bytes())
        self.assertEqual(resposta.status_code, 200)
        self.assertEqual(resposta.data['origem'], 'danfe')
        self.assertEqual(resposta.data['itens'][0]['descricao'], 'Muda de Ficus lyrata (Figueira-lira) - vaso 15cm')

    def test_nota_sem_chave_bloqueada_por_cnpj_serie_e_numero(self):
        nota = {'numero': '000123', 'serie': '1', 'dataEmissao': '2026-09-01', 'fornecedor': 'Viveiro',
                'cnpjFornecedor': '11.222.333/0001-44', 'chaveAcesso': None, 'valorTotal': 50, 'origem': 'manual',
                'itens': [{'descricao': 'Substrato', 'quantidade': 5, 'unidade': 'kg'}]}
        self.assertEqual(self.confirmar(nota).status_code, 201)
        self.assertEqual(self.confirmar({**nota, 'numero': '123'}).status_code, 409)
        self.assertEqual(self.confirmar({**nota, 'numero': '124'}).status_code, 201)

    def test_arquivos_invalidos(self):
        self.assertEqual(self.ler('foto.jpg', b'\xff\xd8\xff\xe0 imagem').status_code, 422)
        self.assertEqual(self.ler('nota.xml', b'<cteProc></cteProc>').status_code, 422)
        self.assertEqual(self.client.post(URL_LER, {}, format='multipart').status_code, 400)

    def test_exige_login(self):
        self.client.force_authenticate(None)
        self.assertEqual(self.ler('nota.xml', xml_nfe()).status_code, 401)
