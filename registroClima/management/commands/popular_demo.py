import math
import random
from datetime import datetime, time, timedelta
from decimal import Decimal

from django.contrib.auth.models import Group, User
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.utils import timezone

from alerta.models import Alerta
from auditoria.models import LogAuditoria
from alerta.services import faixa_da_mesa, gerar_alertas
from colheita import services as colheitas
from colheita.models import Colheita, OrdemColheita
from cultura import services as ficha
from cultura.models import Cultura, CulturaInsumoPadrao, UnidadeVenda
from estoque import services as produto_estoque
from estoque.models import Estoque, MovimentoProduto, ProdutoEstoque
from estufa.models import Estufa
from funcionarios.models import Funcionario
from insumo import services as estoque
from insumo.models import Insumo, InsumoComponente, MovimentacaoInsumo
from lotePlantio import services as producao
from lotePlantio.models import LotePlantio, ManejoExecucao, PerdaProducao
from mesa.models import Mesa
from configuracao.models import LocalizacaoPropriedade
from configuracao.previsao import PrevisaoChuva
from registroClima.ia.modelo import carregar_modelo
from registroClima.ia.modelo import FaixaSolo
from registroClima.ia.servico import executar_decisao, faixa_solo_da_mesa, registrar_decisao
from registroClima.models import DecisaoIrrigacao, ModoIrrigacao, RegistroClima, RegistroIrrigacao
from registroClima.simulacao import PREFIXO_SIMULADO

AT, CO, PE = LotePlantio.StatusPlantio.ATIVO, LotePlantio.StatusPlantio.COLHIDO, LotePlantio.StatusPlantio.PERDIDO

# nome, categoria, ciclo (dias), temp. mín./máx. (°C), umidade mín./máx. (%), espaçamento entre plantas e
# entre linhas (cm), produtividade (kg/m²), perda padrão (%), unidade de venda, descrição
CULTURAS = [
    ('Alface Crespa', 'folhosa', 45, 15, 24, 55, 85, 25, 25, 3.0, 10, 'UN',
     'Folhosa de ciclo curto, cultivada em perfis NFT.'),
    ('Rúcula', 'folhosa', 35, 15, 25, 55, 85, 10, 20, 1.5, 12, 'KG',
     'Folhosa de crescimento rápido, sensível a calor excessivo.'),
    ('Manjericão', 'erva', 50, 18, 30, 45, 75, 25, 30, 1.2, 8, 'KG',
     'Erva aromática; colheita por desbaste das pontas.'),
    ('Tomate Cereja', 'frutifera', 90, 18, 29, 50, 80, 40, 100, 6.0, 15, 'KG',
     'Fruto em cachos, cultivado em vasos com fibra de coco.'),
    ('Morango', 'frutifera', 80, 13, 26, 55, 85, 30, 40, 3.5, 15, 'KG',
     'Cultivo semi-hidropônico em bancadas suspensas.'),
    ('Pimentão', 'hortalica_fruto', 100, 18, 30, 50, 80, 50, 100, 5.0, 12, 'KG',
     'Ciclo longo; exige solo úmido e boa luminosidade.'),
]

# Faixa de umidade do solo (%) que a IA da irrigação usa: abaixo da mínima irriga, vai até a máxima
UMIDADE_SOLO = {
    'Alface Crespa': (45, 70), 'Rúcula': (45, 70), 'Manjericão': (35, 60),
    'Tomate Cereja': (40, 65), 'Morango': (45, 70), 'Pimentão': (40, 65),
}

# Receita da solução nutritiva (kg de cada sal por litro pronto)
MISTURAS = [
    ('Solução Nutritiva Padrão', 'L', [('Nitrato de Cálcio', 0.0008), ('Nitrato de Potássio', 0.0005),
                                       ('Sulfato de Magnésio', 0.0004), ('MAP Purificado', 0.0002)]),
]

# Ficha técnica: cultura -> [(insumo, quantidade por m², fase, a cada N dias no manejo)]
INSUMOS_PADRAO = {
    'Alface Crespa': [('Espuma Fenólica', 0.05, 'PLANTIO', None), ('Solução Nutritiva Padrão', 5, 'MANUTENCAO', 7)],
    'Rúcula': [('Espuma Fenólica', 0.15, 'PLANTIO', None), ('Solução Nutritiva Padrão', 4, 'MANUTENCAO', 7)],
    'Manjericão': [('Espuma Fenólica', 0.04, 'PLANTIO', None), ('Solução Nutritiva Padrão', 4, 'MANUTENCAO', 7),
                   ('Óleo de Neem', 0.002, 'MANUTENCAO', 14)],
    'Tomate Cereja': [('Fibra de Coco', 0.5, 'PLANTIO', None), ('Solução Nutritiva Padrão', 8, 'MANUTENCAO', 7),
                      ('Bacillus thuringiensis', 0.001, 'MANUTENCAO', 21)],
    'Morango': [('Fibra de Coco', 0.4, 'PLANTIO', None), ('Solução Nutritiva Padrão', 6, 'MANUTENCAO', 7),
                ('Óleo de Neem', 0.002, 'MANUTENCAO', 14)],
    'Pimentão': [('Fibra de Coco', 0.5, 'PLANTIO', None), ('Solução Nutritiva Padrão', 8, 'MANUTENCAO', 7)],
}

# nome, tipo de cultivo, área (m²), mesas (identificação, área em m², tem sensor de solo e válvula)
ESTUFAS = [
    ('Estufa A - Folhosas', 'Hidroponia NFT', 120, [('A1', 24, False), ('A2', 24, False),
                                                    ('A3', 24, False), ('A4', 24, False)]),
    ('Estufa B - Frutíferas', 'Semi-hidropônico', 100, [('B1', 28, True), ('B2', 28, True),
                                                       ('B3', 28, True)]),
    ('Estufa C - Berçário', 'Mudas em bandejas', 40, [('C1', 15, True), ('C2', 15, True)]),
]

# mesa, cultura, dias desde o plantio, área (m²). C2 (berçário) divide a mesa entre dois lotes.
LOTES_EM_CULTIVO = [
    ('A1', 'Alface Crespa', 46, 24),
    ('A2', 'Rúcula', 21, 20),
    ('A3', 'Alface Crespa', 25, 24),
    ('B1', 'Tomate Cereja', 67, 28),
    ('B2', 'Morango', 72, 24),
    ('B3', 'Pimentão', 44, 28),
    ('C1', 'Manjericão', 28, 12),
    ('C2', 'Alface Crespa', 8, 9),
    ('C2', 'Rúcula', 5, 5),
]

# mesa, cultura, dias desde o plantio, dias desde a colheita, área (m²), fração do esperado que foi colhida
LOTES_COLHIDOS = [
    ('A1', 'Alface Crespa', 98, 52, 24, 0.94),
    ('A2', 'Rúcula', 62, 26, 20, 0.90),
    ('C1', 'Manjericão', 82, 31, 12, 0.93),
    ('A4', 'Alface Crespa', 51, 6, 24, 0.95),
]

# Safras anteriores ao sistema (só produção e colheita, sem estoque nem insumos da época), base da previsão de
# safra: cultura -> (dias entre plantios, área (m²), mesas em rodízio, colheitas por lote, janela de colheita
# (dias), efeito do calor no aproveitamento, efeito do calor no ciclo (dias)). No verão a alface e a rúcula
# rendem menos e o morango sofre; tomate, pimentão e manjericão gostam de calor e fecham o ciclo antes.
SAFRAS_ANTERIORES = {
    'Alface Crespa': (21, 24, ('A1', 'A2', 'A3', 'A4'), 1, 0, -0.08, -3),
    'Rúcula': (28, 20, ('A2', 'A3'), 1, 0, -0.07, -2),
    'Manjericão': (35, 12, ('C1',), 2, 14, 0.05, -3),
    'Tomate Cereja': (35, 14, ('B1', 'B3'), 5, 35, 0.06, -6),
    'Morango': (40, 12, ('B2',), 6, 40, -0.08, 4),
    'Pimentão': (40, 14, ('B3', 'B1'), 4, 30, 0.06, -6),
}
SAFRAS_DE, SAFRAS_ATE = 640, 110  # plantios entre 640 e 110 dias atrás (quase dois anos)

# mesa, cultura, dias desde o plantio, dias desde a perda, área (m²), motivo
LOTES_PERDIDOS = [
    ('A3', 'Rúcula', 56, 40, 20, 'Infestação de pulgão detectada tarde; lote descartado.'),
]

# Embalagens de venda (a primeira é a padrão): nome, quantidade na unidade base da cultura (kg ou unidade)
UNIDADES_VENDA = {
    'Alface Crespa': [('Unidade', 1), ('Caixa com 12 pés', 12)],
    'Rúcula': [('Maço 200 g', 0.2), ('Caixa 2 kg', 2)],
    'Manjericão': [('Maço 100 g', 0.1)],
    'Tomate Cereja': [('Bandeja 250 g', 0.25), ('Caixa 5 kg', 5)],
    'Morango': [('Bandeja 250 g', 0.25), ('Caixa 2 kg', 2)],
    'Pimentão': [('Caixa 10 kg', 10)],
}

# Perdas no cultivo: (mesa, cultura), quantidade, unidade (KG ou UN = plantas), motivo, descrição, dias atrás
PERDAS_PARCIAIS = [
    (('B1', 'Tomate Cereja'), 6, 'UN', 'DOENCA', 'Requeima em plantas da ponta da bancada.', 12),
    (('B2', 'Morango'), 3, 'KG', 'PRAGA', 'Ácaro-rajado; frutos descartados.', 9),
    (('A3', 'Alface Crespa'), 20, 'UN', 'IRRIGACAO', 'Entupimento no perfil 3 por dois dias.', 5),
]

# Colheitas parciais do morango (kg, dias atrás)
COLHEITAS_PARCIAIS_MORANGO = [(9.5, 6), (7.25, 2)]

# Saídas do produto colhido: cultura, embalagem, quantidade, tipo, justificativa
SAIDAS_PRODUTO = [
    ('Alface Crespa', 'Unidade', 300, 'SAIDA_VENDA', 'Pedido do Hortifruti Central', 5),
    ('Rúcula', 'Maço 200 g', 60, 'SAIDA_VENDA', 'Feira de sábado', 23),
    ('Manjericão', 'Maço 100 g', 40, 'SAIDA_VENDA', 'Restaurante Bella Massa', 28),
    ('Morango', 'Bandeja 250 g', 30, 'SAIDA_VENDA', 'Pedido do Hortifruti Central', 1),
    ('Morango', 'Bandeja 250 g', 4, 'SAIDA_PERDA', 'Bandejas amassadas no transporte', 1),
]

# nome, tipo, unidade, estoque mínimo, fornecedor, dias até vencer, compras (dias atrás, quantidade),
# consumo por dia útil no início do histórico, fator do consumo no fim (1,6 = consumo 60% maior hoje)
INSUMOS = [
    ('Nitrato de Cálcio', 'FE', 'kg', 10, 'AgroNutri Distribuidora', 540,
     [(90, 25), (60, 25), (30, 25), (12, 15)], 1.0, 1.6),
    ('Nitrato de Potássio', 'FE', 'kg', 8, 'AgroNutri Distribuidora', 600, [(90, 25), (45, 20)], 0.45, 1.2),
    ('Sulfato de Magnésio', 'FE', 'kg', 5, 'AgroNutri Distribuidora', 720, [(90, 20), (40, 10)], 0.3, 1.0),
    ('MAP Purificado', 'FE', 'kg', 5, 'Campo Forte Insumos', 480, [(90, 20)], 0.25, 1.0),
    ('Óleo de Neem', 'DF', 'L', 2, 'BioDefesa Agrícola', 200, [(90, 5), (30, 3)], 0.06, 1.3),
    ('Bacillus thuringiensis', 'DF', 'L', 1, 'BioDefesa Agrícola', 12, [(90, 3)], 0.04, 1.0),
    ('Fibra de Coco', 'SB', 'saco', 10, 'Campo Forte Insumos', None, [(90, 40), (20, 10)], 0.5, 1.0),
    ('Espuma Fenólica', 'SB', 'placa', 20, 'Hidro Mudas Ltda', None, [(90, 60), (50, 30), (15, 20)], 1.2, 1.4),
    ('Ácido Fosfórico (correção de pH)', 'OU', 'L', 2, 'AgroNutri Distribuidora', 365, [(90, 5), (45, 5)],
     0.08, 1.0),
]
HISTORICO_INSUMOS_DIAS = 90

# nome, CPF, telefone, usuário, grupo
EQUIPE = [
    ('Carla Mendes', '321.654.987-00', '(19) 99812-4410', 'carla.mendes', 'gerente'),
    ('Rafael Souza', '456.789.123-11', '(19) 99745-2290', 'rafael.souza', 'operador'),
    ('Bruna Lima', '789.123.456-22', '(19) 99630-7815', 'bruna.lima', 'tecnico'),
    ('Diego Martins', '159.753.486-33', '(19) 99521-3364', None, None),
]


class Command(BaseCommand):
    help = (
        'Popula o banco com dados coerentes de demonstração: estufas, mesas, culturas, lotes, colheitas, '
        'estoque, insumos, equipe e um histórico simulado de clima, irrigação e alertas.'
    )

    def add_arguments(self, parser):
        parser.add_argument('--limpar', action='store_true',
                            help='Apaga os dados de domínio antes de popular (usuários são mantidos).')
        parser.add_argument('--dias', type=int, default=7, help='Dias de histórico de clima e irrigação.')
        parser.add_argument('--senha', default='GreenTech@2026', help='Senha dos usuários de demonstração.')
        parser.add_argument('--seed', type=int, default=2026, help='Semente para gerar sempre os mesmos dados.')

    @transaction.atomic
    def handle(self, *args, **opts):
        if opts['limpar']:
            self._limpar()
        elif Estufa.objects.exists():
            raise CommandError('O banco já tem estufas cadastradas. Rode com --limpar para recriar a demonstração.')

        self.rng = random.Random(opts['seed'])
        self.hoje = timezone.localdate()
        self.agora = timezone.now().replace(second=0, microsecond=0) - timedelta(minutes=5)

        self.equipe = self._criar_equipe(opts['senha'])
        self.culturas = self._criar_culturas()
        self.mesas = self._criar_estrutura()
        self._criar_insumos()
        self._criar_fichas_tecnicas()
        self._criar_lotes()
        leituras, irrigacoes, decisoes = self._criar_historico_clima(opts['dias'])
        # A demonstração mostra a IA no comando das válvulas, ligada pela gerente
        ModoIrrigacao.objects.update_or_create(pk=1, defaults={
            'modo': ModoIrrigacao.Modo.AUTOMATICO_IA, 'atualizado_por': User.objects.get(username='carla.mendes'),
        })

        ativos = Alerta.objects.filter(status=Alerta.Status.ATIVO).count()
        self.stdout.write(self.style.SUCCESS(
            f'Demonstração criada: {Estufa.objects.count()} estufas, {Mesa.objects.count()} mesas, '
            f'{LotePlantio.objects.count()} lotes, {Colheita.objects.count()} colheitas, '
            f'{Insumo.objects.count()} insumos, {leituras} leituras, {irrigacoes} registros de irrigação, '
            f'{decisoes} decisões da IA, '
            f'{Alerta.objects.count()} alertas ({ativos} ativos).'
        ))
        self.stdout.write(f'Usuários de demonstração (senha "{opts["senha"]}"): '
                          + ', '.join(u for _, _, _, u, _ in EQUIPE if u))

    def _limpar(self):
        for modelo in (LogAuditoria, Alerta, DecisaoIrrigacao, RegistroIrrigacao, RegistroClima, MovimentoProduto,
                       ProdutoEstoque, Colheita, OrdemColheita, Estoque, ManejoExecucao, PerdaProducao,
                       MovimentacaoInsumo, UnidadeVenda, CulturaInsumoPadrao, InsumoComponente, Insumo, LotePlantio, Mesa, Estufa, Cultura):
            modelo.objects.all().delete()
        # Funcionários ligados a um login (como o do admin) continuam existindo
        Funcionario.objects.filter(usuario__isnull=True).delete()

    def _dia(self, dias_atras):
        return self.hoje - timedelta(days=dias_atras)

    def _momento(self, dias_atras, hora):
        """Data e hora local de N dias atrás, sem passar do momento atual."""
        momento = timezone.make_aware(datetime.combine(self._dia(dias_atras), time(hora)))
        return min(momento, self.agora)

    def _criar_equipe(self, senha):
        equipe = {}
        for nome, cpf, telefone, username, grupo in EQUIPE:
            usuario = None
            if username:
                usuario, criado = User.objects.get_or_create(
                    username=username, defaults={'first_name': nome.split()[0], 'last_name': nome.split()[-1]},
                )
                if criado:
                    usuario.set_password(senha)
                    usuario.save()
                usuario.groups.add(Group.objects.get_or_create(name=grupo)[0])
            funcionario, _ = Funcionario.objects.update_or_create(
                cpf=cpf, defaults={'nome_completo': nome, 'telefone': telefone, 'usuario': usuario},
            )
            equipe[username or nome] = funcionario
        return equipe

    def _funcionario(self, username='rafael.souza'):
        return self.equipe[username]

    def _criar_culturas(self):
        return {
            nome: Cultura.objects.create(
                nome_cultura=nome, categoria=categoria, tempo_medio_colheita=ciclo, temperatura_minima=t_min,
                temperatura_maxima=t_max, umidade_minima=u_min, umidade_maxima=u_max,
                espacamento_entre_plantas_cm=e_plantas, espacamento_entre_linhas_cm=e_linhas,
                produtividade_media_kg_m2=produtividade, fator_perda_padrao_pct=perda, unidade_base=unidade,
                descricao=descricao, umidade_solo_minima=UMIDADE_SOLO[nome][0],
                umidade_solo_maxima=UMIDADE_SOLO[nome][1],
            )
            for (nome, categoria, ciclo, t_min, t_max, u_min, u_max, e_plantas, e_linhas, produtividade, perda,
                 unidade, descricao) in CULTURAS
        }

    def _criar_fichas_tecnicas(self):
        """Misturas (receitas) e os insumos padrão de cada cultura, que o plantio e o manejo vão baixar."""
        insumos = {i.nome: i for i in Insumo.objects.all()}
        for nome, unidade, receita in MISTURAS:
            mistura = Insumo.objects.create(nome=nome, tipo=Insumo.TipoInsumo.MISTURA, unidade=unidade)
            InsumoComponente.objects.bulk_create(
                InsumoComponente(mistura=mistura, componente=insumos[componente], quantidade_por_unidade=qtd)
                for componente, qtd in receita)
            insumos[nome] = mistura
        CulturaInsumoPadrao.objects.bulk_create(
            CulturaInsumoPadrao(cultura=self.culturas[cultura], insumo=insumos[insumo], quantidade_por_m2=qtd,
                                fase=fase, periodicidade_dias=periodicidade)
            for cultura, itens in INSUMOS_PADRAO.items() for insumo, qtd, fase, periodicidade in itens)

    def _criar_estrutura(self):
        mesas = {}
        for nome, tipo, capacidade, mesas_da_estufa in ESTUFAS:
            estufa = Estufa.objects.create(nome_setor=nome, tipo_cultivo=tipo, area_m2=capacidade)
            for identificacao, capacidade_mesa, tem_solo in mesas_da_estufa:
                mesa = Mesa.objects.create(estufa=estufa, identificacao=identificacao,
                                           area_m2=capacidade_mesa)
                mesa.tem_solo = tem_solo
                mesas[identificacao] = mesa
        a4 = mesas['A4']
        a4.observacoes = 'Perfis higienizados após a colheita de 20/10.'
        a4.save()
        return mesas

    def _novo_lote(self, mesa, cultura, dias, area, status=AT):
        """Lote histórico com a mesma estimativa do LoteService (a demonstração não baixa insumos do passado:
        o consumo de 90 dias dos insumos já representa plantios e manejos confirmados)."""
        cultura, plantio, area = self.culturas[cultura], self._dia(dias), Decimal(str(area))
        estimativa = producao.estimar(cultura, area, plantio)
        lote = LotePlantio.objects.create(
            codigo=producao.gerar_codigo(cultura, plantio), cultura_id=cultura, mesa_id=self.mesas[mesa],
            area_m2=area, data_plantio=plantio, data_prevista_colheita=estimativa.data_prevista,
            quantidade_plantas_estimada=estimativa.plantas, expectativa_producao=estimativa.expectativa,
            unidade_producao=estimativa.unidade, status=status,
        )
        if status == AT:
            # Manejos antigos já confirmados pela equipe; os dos últimos 3 dias esperam o operador (sugestões)
            quem = [self._funcionario('rafael.souza'), self._funcionario('bruna.lima')]
            for item in cultura.insumos_padrao.filter(fase='MANUTENCAO').select_related('insumo'):
                ManejoExecucao.objects.bulk_create(
                    ManejoExecucao(lote=lote, item_padrao=item, data=dia, insumo=item.insumo,
                                   quantidade=producao.dose_sugerida(lote, item), aplicado_em=dia,
                                   funcionario=quem[i % 2])
                    for i, dia in enumerate(producao.datas_de_manejo(lote, item, self.hoje))
                    if dia < self.hoje - timedelta(days=3))
        return lote

    def _criar_unidades_venda(self):
        for cultura, embalagens in UNIDADES_VENDA.items():
            UnidadeVenda.objects.bulk_create(
                UnidadeVenda(cultura=self.culturas[cultura], nome=nome, quantidade_base=qtd, padrao=(i == 0))
                for i, (nome, qtd) in enumerate(embalagens))

    def _colher(self, lote, quantidade, quem, dias_atras, encerrar):
        """Pelo ColheitaService: ordem, colheita na embalagem padrão e entrada no estoque do produto."""
        padrao = lote.cultura_id.unidades_venda.filter(padrao=True).first()
        ordem = colheitas.abrir_ordem(lote, usuario=None)
        colheita = colheitas.registrar_colheita(ordem, usuario=self._funcionario(quem).usuario,
                                                quantidade_colhida=quantidade, unidade_venda=padrao,
                                                data=self._dia(dias_atras), encerrar=encerrar)
        # Histórico: a ordem foi aberta na data prevista e encerrada no dia da colheita, não hoje
        datas = {'criada_em': self._momento(max(dias_atras, (self.hoje - lote.data_prevista_colheita).days), 7)}
        if encerrar:
            datas['encerrada_em'] = self._momento(dias_atras, 17)
        OrdemColheita.objects.filter(pk=ordem.pk).update(**datas)
        return colheita

    def _criar_safras_anteriores(self):
        """Lotes já encerrados de antes do sistema, com efeito da estação no rendimento e no ciclo. Gravados
        direto (ordem realizada e colheitas a granel), sem movimentar estoque: o produto já foi vendido."""
        plantios = []
        for nome, (intervalo, area, mesas, n_colheitas, janela, efeito_rend, efeito_ciclo) in SAFRAS_ANTERIORES.items():
            for i, dias in enumerate(range(SAFRAS_DE - self.rng.randint(0, intervalo), SAFRAS_ATE, -intervalo)):
                plantios.append((self._dia(dias), nome, mesas[i % len(mesas)], area, n_colheitas, janela,
                                 efeito_rend, efeito_ciclo))
        rafael = self._funcionario()
        for plantio, nome, mesa, area, n_colheitas, janela, efeito_rend, efeito_ciclo in sorted(plantios):
            cultura, area = self.culturas[nome], Decimal(area)
            # +1 no meio de janeiro (pico do verão), -1 no meio de julho
            calor = math.cos(2 * math.pi * (plantio.timetuple().tm_yday - 15) / 365.25)
            base = 1 - float(cultura.fator_perda_padrao_pct) / 100
            fracao = min(max(base + efeito_rend * calor + self.rng.gauss(0, 0.025), 0.55), 1.0)
            prevista = plantio + timedelta(days=cultura.tempo_medio_colheita)
            primeira = prevista + timedelta(days=round(efeito_ciclo * calor + self.rng.gauss(0, 1.5)))
            duracao = max(round(janela + self.rng.gauss(0, 4)), 0) if n_colheitas > 1 else 0
            plantas = ficha.plantas_estimadas(cultura, area)
            unidade = cultura.unidade_base
            esperado = (Decimal(plantas) if unidade == 'UN'
                        else (area * Decimal(str(cultura.produtividade_media_kg_m2))).quantize(Decimal('0.001')))
            colhido = (esperado * Decimal(str(round(fracao, 4)))).quantize(Decimal('1' if unidade == 'UN' else '0.1'))
            lote = LotePlantio.objects.create(
                codigo=producao.gerar_codigo(cultura, plantio), cultura_id=cultura, mesa_id=self.mesas[mesa],
                area_m2=area, data_plantio=plantio, data_prevista_colheita=prevista, quantidade_plantas_estimada=plantas,
                expectativa_producao=esperado, unidade_producao=unidade, status=CO,
                observacoes='Safra anterior ao sistema (histórico importado).',
            )
            ultima = primeira + timedelta(days=duracao)
            perda = esperado - colhido
            ordem = OrdemColheita.objects.create(
                lote=lote, data_prevista=prevista, status=OrdemColheita.Status.REALIZADA,
                criada_em=timezone.make_aware(datetime.combine(prevista, time(7))),
                encerrada_em=timezone.make_aware(datetime.combine(ultima, time(17))),
                esperado=esperado, colhido=colhido, perda=perda,
                perda_pct=(perda * 100 / esperado).quantize(Decimal('0.01')),
            )
            # Colheitas espaçadas na janela; a última leva o que sobrou do arredondamento
            partes, casas = [], Decimal('1' if unidade == 'UN' else '0.1')
            for k in range(n_colheitas):
                dia = primeira + timedelta(days=round(duracao * k / max(n_colheitas - 1, 1)))
                quantidade = (colhido / n_colheitas).quantize(casas) if k < n_colheitas - 1 else colhido - sum(
                    q for _, q in partes)
                partes.append((dia, quantidade))
            Colheita.objects.bulk_create(Colheita(ordem=ordem, lote_id=lote, funcionario_id=rafael, data_colheita=dia,
                                                  quantidade_colhida=quantidade) for dia, quantidade in partes)

    def _criar_lotes(self):
        self._criar_unidades_venda()
        self._criar_safras_anteriores()
        # Primeiro os encerrados: o aproveitamento histórico deles corrige a estimativa dos que estão em cultivo
        for mesa, cultura, dias, dias_colheita, area, fracao in LOTES_COLHIDOS:
            lote = self._novo_lote(mesa, cultura, dias, area)
            casas = Decimal('1' if lote.unidade_producao == 'UN' else '0.1')
            self._colher(lote, (lote.expectativa_producao * Decimal(str(fracao))).quantize(casas), 'rafael.souza',
                         dias_colheita, encerrar=True)

        for mesa, cultura, dias, dias_perda, area, motivo in LOTES_PERDIDOS:
            lote = self._novo_lote(mesa, cultura, dias, area)
            producao.registrar_perda(lote, motivo='PRAGA', descricao=motivo, total=True, data=self._dia(dias_perda),
                                     usuario=self._funcionario('bruna.lima').usuario)

        lotes = {}
        for mesa, cultura, dias, area in LOTES_EM_CULTIVO:
            lotes[(mesa, cultura)] = self._novo_lote(mesa, cultura, dias, area)
        for (mesa, cultura), quantidade, unidade, motivo, descricao, dias in PERDAS_PARCIAIS:
            producao.registrar_perda(lotes[(mesa, cultura)], quantidade=quantidade, unidade=unidade, motivo=motivo,
                                     descricao=descricao, data=self._dia(dias),
                                     usuario=self._funcionario('bruna.lima').usuario)
        # Morango é colhido várias vezes: ordem aberta com duas colheitas parciais
        for quantidade, dias in COLHEITAS_PARCIAIS_MORANGO:
            self._colher(lotes[('B2', 'Morango')], quantidade, 'bruna.lima', dias, encerrar=False)
        self._vender()

    def _vender(self):
        """Parte do produto colhido já saiu: vendas e uma perda pós-colheita."""
        for cultura, embalagem, quantidade, tipo, justificativa, dias in SAIDAS_PRODUTO:
            produto = ProdutoEstoque.objects.get(cultura=self.culturas[cultura], unidade_venda__nome=embalagem)
            saida = produto_estoque.registrar_saida(produto, quantidade, tipo=tipo, justificativa=justificativa,
                                                    usuario=self._funcionario('carla.mendes').usuario)
            MovimentoProduto.objects.filter(pk=saida.pk).update(data_hora=self._momento(dias, 15))
        # Entradas na data da colheita que as gerou (o service grava a hora em que roda)
        for movimento in MovimentoProduto.objects.filter(colheita__isnull=False).select_related('colheita'):
            dias = (self.hoje - movimento.colheita.data_colheita).days
            MovimentoProduto.objects.filter(pk=movimento.pk).update(data_hora=self._momento(dias, 16))

    def _movimentar_insumo(self, insumo, tipo, quantidade, quando, motivo, quem='rafael.souza'):
        """Pelo EstoqueService, como na tela: saldo, histórico e auditoria saem coerentes."""
        usuario = self._funcionario(quem).usuario
        if tipo in estoque.ENTRADAS:
            estoque.registrar_entrada(insumo, quantidade, usuario=usuario, tipo=tipo, motivo=motivo, momento=quando)
        else:
            estoque.registrar_saida(insumo, quantidade, usuario=usuario, tipo=tipo, motivo=motivo, momento=quando)

    def _criar_insumos(self):
        """90 dias de compras e de consumo em dias úteis, base da previsão de fim de estoque (RF09)."""
        for nome, tipo, unidade, minimo, fornecedor, vence_em, compras, base, fator in INSUMOS:
            insumo = Insumo.objects.create(
                nome=nome, tipo=tipo, unidade=unidade, estoque_minimo=minimo, fornecedor=fornecedor,
                validade=self._dia(-vence_em) if vence_em else None,
            )
            compras = dict(compras)
            saldo = 0.0
            for dias_atras in range(HISTORICO_INSUMOS_DIAS, 0, -1):
                if dias_atras in compras:
                    saldo += compras[dias_atras]
                    self._movimentar_insumo(insumo, estoque.Tipo.ENTRADA_NOTA, compras[dias_atras],
                                            self._momento(dias_atras, 7), 'Compra (nota fiscal)', quem='carla.mendes')
                if self._dia(dias_atras).weekday() >= 5:
                    continue  # sem preparo de solução no fim de semana
                # Consumo cresce em linha reta do início ao fim do histórico, com variação do dia a dia
                progresso = 1 - dias_atras / HISTORICO_INSUMOS_DIAS
                usado = round(min(base * (1 + (fator - 1) * progresso) * self.rng.uniform(0.75, 1.25), saldo), 2)
                if usado <= 0:
                    continue
                saldo -= usado
                self._movimentar_insumo(insumo, estoque.Tipo.SAIDA_MANUAL, usado, self._momento(dias_atras, 9),
                                        'Preparo da solução nutritiva' if tipo == 'FE' else 'Uso nas mesas')
            if nome == 'Óleo de Neem' and saldo > 0.5:
                self._movimentar_insumo(insumo, estoque.Tipo.PERDA, 0.5, self._momento(18, 15),
                                        'Frasco danificado no transporte', quem='bruna.lima')

    def _eventos(self):
        """Anomalias planejadas: (mesas, início, fim, efeito). As do fim do período ficam com alerta ativo."""
        return [
            (('A1', 'A3'), self._momento(4, 12), self._momento(4, 16), 'calor'),
            (('B1', 'B2', 'B3'), self._momento(2, 3), self._momento(2, 6), 'frio'),
            (('C1',), self._momento(1, 13), self._momento(1, 15), 'ar_seco'),
            (('A2',), self.agora - timedelta(hours=2), self.agora, 'calor_leve'),
            (('C1',), self.agora - timedelta(hours=3), self.agora, 'ar_seco_forte'),
        ]

    def _previsao(self, momento, cidade):
        """Previsão de chuva das 6 h seguintes: seca no período, com uma frente de chuva ontem."""
        if self._momento(1, 6) <= momento <= self._momento(1, 18):
            return PrevisaoChuva(9.5, 85, 6, True, cidade)
        return PrevisaoChuva(0.0, self.rng.randint(0, 15), 6, True, cidade)

    def _criar_historico_clima(self, dias):
        eventos = self._eventos()
        resolvedores = [User.objects.get(username=u) for u in ('rafael.souza', 'bruna.lima', 'carla.mendes')]
        momentos = [self.agora - timedelta(hours=h) for h in range(dias * 24, -1, -1)]
        total_leituras = total_irrigacoes = total_decisoes = 0
        pacote = carregar_modelo()
        localizacao = LocalizacaoPropriedade.atual()
        cidade = str(localizacao) if localizacao else None
        automatico = ModoIrrigacao.Modo.AUTOMATICO_IA

        for identificacao, mesa in self.mesas.items():
            if not mesa.lote_em_cultivo() and identificacao != 'C2':
                continue
            faixa, _ = faixa_da_mesa(mesa)
            centro = (faixa['temp_min'] + faixa['temp_max']) / 2
            amplitude = (faixa['temp_max'] - faixa['temp_min']) / 2 * 0.5
            # Faixa de umidade do solo da cultura plantada (a mesma que a IA usa)
            faixa_solo = faixa_solo_da_mesa(mesa) or FaixaSolo(40, 65)
            solo = self.rng.uniform(faixa_solo.minima + 10, faixa_solo.maxima + 3) if mesa.tem_solo else None
            secagem = self.rng.uniform(0.3, 0.4)
            valvula, estado = f'VLV-{identificacao}', 'inativa'
            ph = self.rng.uniform(5.9, 6.3)

            for momento in momentos:
                local = timezone.localtime(momento)
                hora = local.hour + local.minute / 60
                ciclo_dia = math.sin(2 * math.pi * (hora - 9) / 24)  # pico às 15h, mínimo às 3h
                efeito = next((e for m, ini, fim, e in eventos if identificacao in m and ini <= momento <= fim), None)

                temperatura = min(max(centro + amplitude * ciclo_dia + self.rng.gauss(0, 0.4),
                                      faixa['temp_min'] + 0.3), faixa['temp_max'] - 0.3)
                umidade = min(max(faixa['umidade_ideal'] - 6 * ciclo_dia + self.rng.gauss(0, 2),
                                  faixa['umidade_ideal'] - 12), faixa['umidade_ideal'] + 12)
                if efeito == 'calor':
                    temperatura, umidade = faixa['temp_max'] + self.rng.uniform(4.5, 6.5), umidade - 6
                elif efeito == 'calor_leve':
                    temperatura = faixa['temp_max'] + self.rng.uniform(1, 2)
                elif efeito == 'frio':
                    temperatura = faixa['temp_min'] - self.rng.uniform(2, 3.5)
                elif efeito == 'ar_seco':
                    umidade = faixa['umidade_ideal'] - self.rng.uniform(17, 22)
                elif efeito == 'ar_seco_forte':
                    umidade = faixa['umidade_ideal'] - self.rng.uniform(26, 30)

                sol = max(0.0, math.sin(math.pi * (hora - 6) / 12))
                if solo is not None:
                    solo = max(solo - secagem * (1.4 if sol else 0.6), 20)
                    if identificacao == 'B2' and momento == self.agora:
                        solo = faixa_solo.minima - 8.6  # termina com o solo seco e a válvula recém-aberta

                leitura = RegistroClima.objects.create(
                    mesa_id=mesa, data_registro=momento,
                    temperatura=round(temperatura, 2), umidade=round(umidade, 2),
                    luminosidade=round(sol * self.rng.uniform(32000, 48000) + self.rng.uniform(0, 40), 2),
                    ventilacao=90 if efeito in ('calor', 'calor_leve') else int(25 + 35 * (ciclo_dia + 1) / 2),
                    umidade_solo=round(solo, 2) if solo is not None else None,
                    co2=round((self.rng.uniform(420, 520) if sol else self.rng.uniform(650, 820)), 2),
                    ph=round(ph + self.rng.gauss(0, 0.05), 2),
                    simulado=True,
                    observacoes=f'{PREFIXO_SIMULADO} Histórico gerado para demonstração'
                                + (f' (evento: {efeito})' if efeito else ''),
                )
                total_leituras += 1
                abertos = {a.parametro for a in gerar_alertas(leitura)}

                # Problema que sumiu na leitura nova: a equipe confere e resolve (os das últimas 2 h ainda não,
                # para a tela mostrar o aviso de "voltou ao normal")
                if momento <= self.agora - timedelta(hours=2):
                    for alerta in Alerta.objects.filter(mesa_id=mesa, status=Alerta.Status.ATIVO).exclude(
                            parametro__in=abertos):
                        alerta.status = Alerta.Status.RESOLVIDO
                        alerta.resolvido_em = min(momento + timedelta(minutes=self.rng.randint(5, 40)), self.agora)
                        alerta.resolvido_por = self.rng.choice(resolvedores)
                        alerta.save()

                if solo is None:
                    continue
                # A árvore de decisão (RF10) comanda a válvula a cada leitura
                previsao = self._previsao(momento, cidade)
                decisao = registrar_decisao(
                    mesa, umidade_solo=solo, temperatura=temperatura, umidade_ar=umidade, valvula_id=valvula,
                    aberta=estado == 'ativa', previsao=previsao, modo=automatico, leitura=leitura,
                    simulado=True, agora=momento, pacote=pacote, faixa_solo=faixa_solo,
                )
                total_decisoes += 1
                if decisao.acao == DecisaoIrrigacao.Acao.ABRIR:
                    fluxo = round(self.rng.uniform(6, 10), 2)
                    duracao = self.rng.randint(15, 22)
                    executar_decisao(decisao, fluxo, 0, agora=momento + timedelta(minutes=1))
                    estado = 'ativa'
                    total_irrigacoes += 1
                    if momento == self.agora:
                        continue  # irrigação em andamento
                    # Ao fim do ciclo o solo está úmido e a IA manda fechar
                    solo = max(solo + duracao * self.rng.uniform(1.6, 1.9), faixa_solo.maxima + 0.5 + self.rng.uniform(0, 4))
                    fim = momento + timedelta(minutes=1 + duracao)
                    fechamento = registrar_decisao(
                        mesa, umidade_solo=solo, temperatura=temperatura, umidade_ar=umidade, valvula_id=valvula,
                        aberta=True, previsao=previsao, modo=automatico, simulado=True, agora=fim, pacote=pacote,
                        faixa_solo=faixa_solo,
                    )
                    total_decisoes += 1
                    if fechamento.acao == DecisaoIrrigacao.Acao.FECHAR:
                        executar_decisao(fechamento, 0, round(fluxo * duracao, 2), agora=fim)
                        estado = 'inativa'
                        total_irrigacoes += 1
                elif decisao.acao == DecisaoIrrigacao.Acao.FECHAR:
                    executar_decisao(decisao, 0, 0, agora=momento)
                    estado = 'inativa'
                    total_irrigacoes += 1
                elif momento == momentos[0]:
                    self._registrar_irrigacao(mesa, valvula, momento, 'inativa', 0, 0, 'válvula fechada no início')
                    total_irrigacoes += 1

        return total_leituras, total_irrigacoes, total_decisoes

    def _registrar_irrigacao(self, mesa, valvula, quando, status, fluxo, consumo, motivo):
        RegistroIrrigacao.objects.create(
            mesa_id=mesa, valvula_id=valvula, data_registro=quando, status_atual=status,
            fluxo_l_min=fluxo, consumo_ciclo_l=consumo, simulado=True,
            observacoes=f'{PREFIXO_SIMULADO} {motivo}',
        )
