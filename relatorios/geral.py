from collections import defaultdict
from dataclasses import dataclass
from decimal import Decimal
from statistics import mean
from typing import Callable

from django.utils import timezone

from funcionarios.permissoes import eh_admin, eh_gestor
from GrennTech_backend.consulta_interna import ConsultaNegada, consultar
from .formatos import data, data_hora, numero, percentual, sim_nao, unidade

SEMANAS_DE_PREVISAO = 8
GRAVIDADES = {'critico': 'Crítico', 'atencao': 'Atenção', 'info': 'Informativo'}


@dataclass
class Secao:
    titulo: str
    colunas: tuple
    linhas: Callable
    so_gestor: bool = False


def _resumo(usuario):
    r = consultar(usuario, '/api/producao/resumo/')
    linhas = [
        ['Área total das mesas (m²)', numero(r['area_total_m2'])],
        ['Área ocupada (m²)', numero(r['area_ocupada_m2'])],
        ['Área livre (m²)', numero(r['area_livre_m2'])],
        ['Lotes em cultivo', r['lotes_em_cultivo']],
        ['Lotes prontos para colher', r['prontos_para_colher']],
        ['Colheitas atrasadas', r['atrasados']],
        ['Manejos pendentes', r['manejos_pendentes']],
        ['Manejos atrasados', r['manejos_atrasados']],
    ]
    for dias, por_unidade in r['previsao_colheita'].items():
        for codigo, total in por_unidade.items():
            linhas.append([f'Colheita prevista em {dias} dias ({unidade(codigo)})', numero(total)])
    return linhas


def _estufas(usuario):
    return [[e['estufa'], numero(e['area_estufa']), numero(e['area_total']), numero(e['area_ocupada']),
             numero(e['area_livre']), e['percentual_ocupacao']]
            for e in consultar(usuario, '/api/estrutura/capacidade/')]


def _mesas(usuario):
    return [[e['estufa'], m['mesa'], m['status_mesa'], numero(m['area_total']), numero(m['area_ocupada']),
             numero(m['area_livre']), ', '.join(f"{l['codigo']} ({l['cultura']})" for l in m['lotes'])]
            for e in consultar(usuario, '/api/estrutura/capacidade/') for m in e['mesas']]


def _culturas(usuario):
    return [[c['nome_cultura'], c['categoria_nome'], c['tempo_medio_colheita'],
             f"{numero(c['temperatura_minima'])} a {numero(c['temperatura_maxima'])}",
             f"{numero(c['umidade_minima'])} a {numero(c['umidade_maxima'])}",
             f"{numero(c['umidade_solo_minima'])} a {numero(c['umidade_solo_maxima'])}"
             if c['umidade_solo_minima'] is not None else '',
             numero(c['plantas_por_m2']), numero(c['produtividade_media_kg_m2']),
             numero(c['fator_perda_padrao_pct']), c['unidade_base_nome']]
            for c in consultar(usuario, '/api/cultura/')]


def _aproveitamento(usuario):
    return [[a['cultura_nome'], percentual(a['aproveitamento']), percentual(a['esperado_pela_ficha']),
             a['colheitas'], a['total_colheitas']]
            for a in consultar(usuario, '/api/cultura/aproveitamento/')]


def _lotes(usuario):
    return [[l['codigo'], l['cultura_nome'], l['estufa_nome'], l['mesa'], numero(l['area_m2']),
             data(l['data_plantio']), data(l['data_prevista_colheita']), l['status_nome'],
             l['quantidade_plantas_estimada'], numero(l['expectativa_ajustada'] or l['expectativa_producao']), numero(l['perda_acumulada']),
             unidade(l['unidade_producao']), l['manejos_pendentes']]
            for l in consultar(usuario, '/api/lotes/')]


def _ordens(usuario):
    return [[o['lote_codigo'], o['cultura_nome'], o['mesa'], o['status_nome'], data(o['data_prevista']),
             data(o['encerrada_em']), numero(o['esperado']), numero(o['colhido_ate_agora']), numero(o['perda']),
             numero(o['perda_pct'], 1), unidade(o['unidade'])]
            for o in consultar(usuario, '/api/ordens-colheita/')]


def _colheitas(usuario):
    return [[data(c['data_colheita']), c['lote_codigo'], c['cultura_nome'], c['mesa'],
             numero(c['quantidade_colhida']), unidade(c['unidade']),
             numero(c['quantidade_unidades']) if c['unidade_venda'] else '', c['unidade_venda_nome'] or '',
             c['funcionario_nome'] or '']
            for c in consultar(usuario, '/api/colheita/')]


def _perdas(usuario):
    return [[data(p['data']), p['lote_codigo'], p['cultura_nome'], p['mesa'], p['motivo_nome'],
             numero(p['quantidade_base']), unidade(p['unidade_lote']), p['descricao'] or '',
             p['funcionario_nome'] or '']
            for p in consultar(usuario, '/api/perdas/')]


def _previsao_safra(usuario):
    safra = consultar(usuario, '/api/producao/previsao-safra/', semanas=SEMANAS_DE_PREVISAO)
    linhas = []
    for cultura in safra['culturas']:
        for semana, valores in zip(safra['semanas'], cultura['semanas']):
            if valores['esperado']:
                linhas.append([cultura['cultura_nome'], f"{data(semana['inicio'])} a {data(semana['fim'])}",
                               numero(valores['esperado']), numero(valores['minimo']), numero(valores['maximo']),
                               unidade(cultura['unidade'])])
    return linhas


def _insumos(usuario):
    return [[i['nome'], i['tipo_nome'], numero(i['quantidade_atual']), numero(i['estoque_minimo']), i['unidade'],
             sim_nao(i['abaixo_do_minimo']), data(i['validade']), i['fornecedor'] or '']
            for i in consultar(usuario, '/api/insumos/')]


def _fim_de_estoque(usuario):
    return [[p['nome'], numero(p['quantidadeAtual']), p['unidade'], numero(p['consumoMedioDiario']),
             p['diasRestantes'] if p['diasRestantes'] is not None else '', data(p['dataEstimada']),
             data(p['estoqueMinimoEm']), p['modeloNome']]
            for p in consultar(usuario, '/api/estoque/previsao-prophet/', limite=100)]


def _movimentacoes_insumo(usuario):
    return [[data_hora(m['data_movimentacao']), m['insumo_nome'], m['tipo_nome'], numero(m['quantidade']),
             numero(m['saldo_apos']), m['unidade'], m['motivo'] or '', m['funcionario_nome'] or '',
             sim_nao(m['estornada'])]
            for m in consultar(usuario, '/api/movimentacoes-insumo/')]


def _saldos_produto(usuario):
    return [[p['cultura_nome'], p['unidade_venda_nome'], numero(p['saldo']), numero(p['saldo_na_unidade_base']),
             unidade(p['unidade_base'])]
            for p in consultar(usuario, '/api/produtos-estoque/')]


def _movimentos_produto(usuario):
    return [[data_hora(m['data_hora']), m['produto_nome'], m['tipo_nome'], numero(m['quantidade']),
             numero(m['saldo_apos']), m['lote_codigo'] or '', m['justificativa'] or '', m['funcionario_nome'] or '',
             sim_nao(m['estornado'])]
            for m in consultar(usuario, '/api/movimentos-produto/')]


def _alertas(usuario):
    return [[data_hora(a['dataHora']), a['mesaIdentificacao'], a['parametroNome'], GRAVIDADES.get(a['gravidade'], a['gravidade']),
             a['valorLido'], a['faixaEsperada'], a['status'].capitalize(), data_hora(a['resolvidoEm']), a['acaoSugerida'] or '',
             sim_nao(a['simulado'])]
            for a in consultar(usuario, '/api/alertas/')]


def _ultimas_leituras(usuario):
    return [[l['mesa_identificacao'], data_hora(l['data_registro']), numero(l['temperatura'], 1),
             numero(l['umidade'], 1), numero(l['umidade_solo'], 1), numero(l['luminosidade'], 0),
             numero(l['co2'], 0), numero(l['ph'], 2), sim_nao(l['simulado'])]
            for l in consultar(usuario, '/api/clima/ultimas/')]


def _media(valores, casas=1):
    validos = [Decimal(str(v)) for v in valores if v not in (None, '')]
    return numero(mean(validos), casas) if validos else ''


def _leituras_por_dia(usuario):
    grupos = defaultdict(list)
    for leitura in consultar(usuario, '/api/clima/'):
        grupos[(data(leitura['data_registro']), leitura['mesa_identificacao'])].append(leitura)
    linhas = []
    for (dia, mesa), leituras in grupos.items():
        temperaturas = [Decimal(str(l['temperatura'])) for l in leituras if l['temperatura'] not in (None, '')]
        linhas.append([dia, mesa, len(leituras), _media(temperaturas),
                       numero(min(temperaturas), 1) if temperaturas else '',
                       numero(max(temperaturas), 1) if temperaturas else '',
                       _media([l['umidade'] for l in leituras]), _media([l['umidade_solo'] for l in leituras])])
    return sorted(linhas, key=lambda l: (l[0][6:] + l[0][3:5] + l[0][:2], l[1]), reverse=True)


def _acionamentos(usuario):
    return [[data_hora(a['data_registro']), a['mesa'], 'Aberta' if a['status_atual'] else 'Fechada', a['origem'],
             numero(a['fluxo_l_min'], 1), numero(a['consumo_ciclo_l'], 1), sim_nao(a['simulado'])]
            for a in consultar(usuario, '/api/irrigacao/acionamentos/')]


def _decisoes(usuario):
    return [[data_hora(d['horario']), d['mesa'], d['acao_nome'], percentual(d['confianca']), d['justificativa'],
             sim_nao(d['executada']), sim_nao(d['simulado'])]
            for d in consultar(usuario, '/api/irrigacao/decisoes-ia/')]


def _equipe(usuario):
    return [[f['nome_completo'], f.get('username') or 'sem usuário', f.get('cargo_display') or '',
             data(f.get('data_entrada'))]
            for f in consultar(usuario, '/api/funcionarios/')]


def _auditoria(usuario):
    return [[data_hora(l['data_hora']), l['usuario_nome'] or 'Sistema', l['tipo_nome'], l['entidade_tipo'],
             l['descricao']]
            for l in consultar(usuario, '/api/auditoria/')]


SECOES = (
    Secao('Resumo da produção', ('Indicador', 'Valor'), _resumo),
    Secao('Estufas', ('Estufa', 'Área da estufa (m²)', 'Área das mesas (m²)', 'Ocupada (m²)', 'Livre (m²)',
                      'Ocupação (%)'), _estufas),
    Secao('Mesas', ('Estufa', 'Mesa', 'Status', 'Área (m²)', 'Ocupada (m²)', 'Livre (m²)', 'Lotes em cultivo'),
          _mesas),
    Secao('Culturas', ('Cultura', 'Categoria', 'Ciclo (dias)', 'Temperatura (°C)', 'Umidade do ar (%)',
                       'Umidade do solo (%)', 'Plantas por m²', 'Produtividade (kg/m²)', 'Perda padrão (%)',
                       'Unidade'), _culturas),
    Secao('Aproveitamento por cultura', ('Cultura', 'Aproveitamento real (%)', 'Esperado pela ficha (%)',
                                         'Colheitas consideradas', 'Colheitas no total'), _aproveitamento),
    Secao('Lotes', ('Código', 'Cultura', 'Estufa', 'Mesa', 'Área (m²)', 'Plantio', 'Colheita prevista', 'Status',
                    'Plantas', 'Produção esperada', 'Perda no cultivo', 'Unidade', 'Manejos pendentes'), _lotes),
    Secao('Ordens de colheita', ('Lote', 'Cultura', 'Mesa', 'Status', 'Data prevista', 'Encerrada em', 'Esperado',
                                 'Colhido', 'Perda', 'Perda (%)', 'Unidade'), _ordens),
    Secao('Colheitas registradas', ('Data', 'Lote', 'Cultura', 'Mesa', 'Quantidade', 'Unidade', 'Embalagens',
                                    'Embalagem', 'Responsável'), _colheitas),
    Secao('Perdas no cultivo', ('Data', 'Lote', 'Cultura', 'Mesa', 'Motivo', 'Quantidade', 'Unidade', 'Descrição',
                                'Responsável'), _perdas),
    Secao(f'Previsão de safra ({SEMANAS_DE_PREVISAO} semanas)', ('Cultura', 'Semana', 'Esperado', 'Mínimo',
                                                                  'Máximo', 'Unidade'), _previsao_safra),
    Secao('Insumos', ('Insumo', 'Tipo', 'Saldo', 'Estoque mínimo', 'Unidade', 'Abaixo do mínimo', 'Validade',
                      'Fornecedor'), _insumos),
    Secao('Previsão de fim de estoque', ('Insumo', 'Saldo', 'Unidade', 'Consumo médio por dia', 'Dias restantes',
                                         'Acaba em', 'Chega ao mínimo em', 'Modelo'), _fim_de_estoque),
    Secao('Movimentações de insumo', ('Data e hora', 'Insumo', 'Tipo', 'Quantidade', 'Saldo após', 'Unidade',
                                      'Motivo', 'Responsável', 'Estornada'), _movimentacoes_insumo),
    Secao('Produto colhido em estoque', ('Cultura', 'Embalagem', 'Saldo', 'Saldo na unidade base', 'Unidade base'),
          _saldos_produto),
    Secao('Movimentos de produto colhido', ('Data e hora', 'Produto', 'Tipo', 'Quantidade', 'Saldo após', 'Lote',
                                            'Justificativa', 'Responsável', 'Estornado'), _movimentos_produto),
    Secao('Alertas', ('Data e hora', 'Mesa', 'Parâmetro', 'Gravidade', 'Valor lido', 'Faixa esperada', 'Status',
                      'Resolvido em', 'Ação sugerida', 'Simulado'), _alertas),
    Secao('Últimas leituras por mesa', ('Mesa', 'Data e hora', 'Temperatura (°C)', 'Umidade do ar (%)',
                                        'Umidade do solo (%)', 'Luminosidade (lux)', 'CO2 (ppm)', 'pH', 'Simulado'),
          _ultimas_leituras),
    Secao('Leituras por dia e mesa', ('Dia', 'Mesa', 'Leituras', 'Temperatura média (°C)', 'Temperatura mínima (°C)',
                                      'Temperatura máxima (°C)', 'Umidade do ar média (%)',
                                      'Umidade do solo média (%)'), _leituras_por_dia),
    Secao('Acionamentos de irrigação', ('Data e hora', 'Mesa', 'Válvula', 'Origem', 'Fluxo (L/min)',
                                        'Consumo do ciclo (L)', 'Simulado'), _acionamentos),
    Secao('Decisões da IA de irrigação', ('Data e hora', 'Mesa', 'Ação', 'Confiança (%)', 'Justificativa',
                                          'Executada', 'Simulado'), _decisoes),
    Secao('Equipe', ('Nome', 'Usuário', 'Cargo', 'Entrada'), _equipe, so_gestor=True),
    Secao('Auditoria (últimos 1000 registros)', ('Data e hora', 'Usuário', 'Tipo', 'Entidade', 'Descrição'),
          _auditoria),
)


def _cargo(usuario):
    if eh_admin(usuario):
        return 'administrador'
    if eh_gestor(usuario):
        return 'gerente'
    grupo = usuario.groups.first()
    return grupo.name if grupo else 'sem cargo definido'


def montar(usuario, secoes=SECOES):
    nome = usuario.get_full_name() or usuario.get_username()
    blocos = [[['Relatório geral GreenTech'],
               ['Gerado em', timezone.localtime().strftime('%d/%m/%Y %H:%M')],
               ['Gerado por', f'{nome} ({_cargo(usuario)})']]]
    omitidas = []
    for secao in secoes:
        if secao.so_gestor and not eh_gestor(usuario):
            omitidas.append(secao.titulo)
            continue
        try:
            linhas = secao.linhas(usuario)
        except ConsultaNegada:
            omitidas.append(secao.titulo)
            continue
        blocos.append([[secao.titulo], list(secao.colunas), *(linhas or [['Sem registros']])])
    if omitidas:
        blocos[0].append(['Seções sem acesso para o seu cargo', ', '.join(omitidas)])
    return blocos
