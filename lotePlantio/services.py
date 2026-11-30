"""Regras da produção: estimativa pela ficha técnica, capacidade da mesa em m², plantio com baixa
automática dos insumos, manejo periódico e rotina diária. Tudo que grava roda em uma transação e audita.
"""
import unicodedata
from dataclasses import asdict, dataclass
from datetime import date, datetime, time, timedelta
from decimal import Decimal

from django.db import transaction
from django.db.models import Sum
from django.utils import timezone

from auditoria import services as auditoria
from cultura import services as ficha
from cultura.models import Cultura, CulturaInsumoPadrao
from GrennTech_backend.regras import RegraDeNegocio
from insumo import services as estoque
from mesa.models import Mesa
from funcionarios.models import Funcionario
from .models import STATUS_EM_CULTIVO, LotePlantio, ManejoExecucao, PerdaProducao

Status = LotePlantio.StatusPlantio
TRES_CASAS = Decimal('0.001')
HORA_DO_MANEJO = time(7)
# Quantos lotes encerrados recentes entram na conta do aproveitamento histórico
LOTES_NO_HISTORICO = 10
# O histórico só corrige a ficha dentro desses limites (um lote muito fora da curva não distorce tudo)
APROVEITAMENTO_MIN, APROVEITAMENTO_MAX = Decimal('0.3'), Decimal('1.3')


@dataclass
class Estimativa:
    plantas: int
    expectativa: Decimal          # pela ficha técnica, na unidade de venda da cultura
    unidade: str
    data_prevista: date
    aproveitamento: Decimal       # fração do esperado que costuma ser colhida
    origem_aproveitamento: str    # 'historico' ou 'ficha'
    lotes_no_historico: int
    expectativa_ajustada: Decimal

    def como_dict(self):
        return asdict(self)


def aproveitamento_da_cultura(cultura: Cultura) -> tuple[Decimal, str, int]:
    """Quanto do esperado a cultura rende de verdade nesta estufa.

    Aprende com as últimas colheitas encerradas (colhido / esperado). Sem histórico, usa a perda
    padrão da ficha técnica. É a base que um modelo de ML pode substituir quando houver mais dados.
    """
    encerrados = (LotePlantio.objects.filter(cultura_id=cultura, status=Status.COLHIDO, expectativa_producao__gt=0)
                  .annotate(colhido=Sum('colheita__quantidade_colhida'))
                  .order_by('-data_prevista_colheita')[:LOTES_NO_HISTORICO])
    pares = [(lote.colhido or Decimal(0), lote.expectativa_producao) for lote in encerrados]
    if pares:
        fator = sum(c for c, _ in pares) / sum(e for _, e in pares)
        fator = min(max(fator, APROVEITAMENTO_MIN), APROVEITAMENTO_MAX)
        return fator.quantize(TRES_CASAS), 'historico', len(pares)
    perda = estoque.decimal(cultura.fator_perda_padrao_pct, 'perda padrão')
    return (1 - perda / 100).quantize(TRES_CASAS), 'ficha', 0


def estimar(cultura: Cultura, area_m2: Decimal, data_plantio: date) -> Estimativa:
    plantas = ficha.plantas_estimadas(cultura, area_m2)
    if cultura.unidade_base == Cultura.UnidadeBase.UN:
        expectativa = Decimal(plantas)  # vende por unidade: cada planta é uma unidade
    else:
        produtividade = estoque.decimal(cultura.produtividade_media_kg_m2, 'produtividade')
        expectativa = (area_m2 * produtividade).quantize(TRES_CASAS)
    fator, origem, lotes = aproveitamento_da_cultura(cultura)
    return Estimativa(
        plantas=plantas, expectativa=expectativa, unidade=cultura.unidade_base,
        data_prevista=data_plantio + timedelta(days=cultura.tempo_medio_colheita),
        aproveitamento=fator, origem_aproveitamento=origem, lotes_no_historico=lotes,
        expectativa_ajustada=(expectativa * fator).quantize(Decimal('1') if cultura.unidade_base == 'UN' else TRES_CASAS),
    )


def area_ocupada(mesa: Mesa, ignorar_lote=None) -> Decimal:
    lotes = mesa.lotes_plantio.filter(status__in=STATUS_EM_CULTIVO)
    if ignorar_lote is not None:
        lotes = lotes.exclude(pk=ignorar_lote.pk)
    return lotes.aggregate(total=Sum('area_m2'))['total'] or Decimal(0)


def area_disponivel(mesa: Mesa, ignorar_lote=None) -> Decimal:
    return max(mesa.area_m2 - area_ocupada(mesa, ignorar_lote), Decimal(0))


def problemas_do_plantio(cultura: Cultura, mesa: Mesa, area_m2: Decimal) -> list[str]:
    """Por que não dá para plantar (lista vazia = pode). A prévia mostra; a criação recusa."""
    problemas = []
    if mesa.estufa_id is None:
        problemas.append('Escolha uma mesa que fique em uma estufa.')
    if mesa.status_mesa == Mesa.Status.MANUTENCAO:
        problemas.append(f'A mesa {mesa.identificacao} está em manutenção.')
    if area_m2 <= 0:
        problemas.append('Informe a área do plantio em m².')
    else:
        livre = area_disponivel(mesa)
        if area_m2 > livre:
            problemas.append(f'A mesa {mesa.identificacao} tem {estoque.formatar(livre)} m² livres; '
                             f'o plantio pede {estoque.formatar(area_m2)} m².')
    if cultura.tempo_medio_colheita < 1:
        problemas.append(f'Complete a ficha técnica de "{cultura}" (ciclo) antes de plantar.')
    return problemas


def necessidades_do_plantio(cultura: Cultura, area_m2: Decimal) -> list[tuple]:
    itens = cultura.insumos_padrao.filter(ativo=True, fase=CulturaInsumoPadrao.Fase.PLANTIO).select_related('insumo')
    return [(item.insumo, (item.quantidade_por_m2 * area_m2).quantize(TRES_CASAS)) for item in itens]


def previa(cultura: Cultura, mesa: Mesa, area_m2, data_plantio: date) -> dict:
    """O que o plantio vai gerar e consumir, sem gravar nada."""
    area_m2 = estoque.decimal(area_m2, 'área')
    necessidades = necessidades_do_plantio(cultura, area_m2) if area_m2 > 0 else []
    faltando = estoque.faltantes(necessidades)
    problemas = problemas_do_plantio(cultura, mesa, area_m2)
    if faltando:
        problemas.append('Estoque insuficiente: ' + estoque.descrever_faltantes(faltando))
    estimativa = estimar(cultura, area_m2, data_plantio) if area_m2 > 0 else None
    return {
        'estimativa': estimativa.como_dict() if estimativa else None,
        'area_livre_m2': area_disponivel(mesa),
        'insumos': [{'insumo_id': insumo.pk, 'insumo': insumo.nome, 'unidade': insumo.unidade,
                     'quantidade': quantidade, 'mistura': insumo.eh_mistura}
                    for insumo, quantidade in necessidades],
        'faltantes': faltando,
        'problemas': problemas,
        'pode_plantar': not problemas,
    }


def _sigla(nome: str) -> str:
    sem_acento = unicodedata.normalize('NFKD', nome).encode('ascii', 'ignore').decode()
    letras = ''.join(c for c in sem_acento.upper() if c.isalpha())
    return (letras[:3] or 'LOT').ljust(3, 'X')


def gerar_codigo(cultura: Cultura, data_plantio: date) -> str:
    """Ex.: TOM-2026-0007 (sigla da cultura, ano do plantio e sequência)."""
    prefixo = f'{_sigla(cultura.nome_cultura)}-{data_plantio.year}-'
    ultimo = (LotePlantio.objects.filter(codigo__startswith=prefixo).order_by('-codigo')
              .values_list('codigo', flat=True).first())
    sequencia = int(ultimo.rsplit('-', 1)[1]) + 1 if ultimo else 1
    return f'{prefixo}{sequencia:04d}'


@transaction.atomic
def criar_lote(*, cultura: Cultura, mesa: Mesa, area_m2, data_plantio: date, usuario, observacoes='',
               momento=None) -> LotePlantio:
    """Planta: valida a área livre, calcula a estimativa, baixa os insumos do plantio e audita.
    Se faltar qualquer insumo, nada é gravado."""
    area_m2 = estoque.decimal(area_m2, 'área')
    mesa = Mesa.objects.select_for_update().get(pk=mesa.pk)  # duas pessoas plantando na mesma mesa
    problemas = problemas_do_plantio(cultura, mesa, area_m2)
    if problemas:
        raise RegraDeNegocio(' '.join(problemas))
    necessidades = necessidades_do_plantio(cultura, area_m2)
    faltando = estoque.faltantes(necessidades)
    if faltando:
        raise RegraDeNegocio('Estoque insuficiente para o plantio: ' + estoque.descrever_faltantes(faltando))

    estimativa = estimar(cultura, area_m2, data_plantio)
    lote = LotePlantio.objects.create(
        codigo=gerar_codigo(cultura, data_plantio), cultura_id=cultura, mesa_id=mesa, area_m2=area_m2,
        data_plantio=data_plantio, data_prevista_colheita=estimativa.data_prevista,
        quantidade_plantas_estimada=estimativa.plantas, expectativa_producao=estimativa.expectativa,
        unidade_producao=estimativa.unidade, observacoes=observacoes or '',
    )
    origem = estoque.Origem('lote', lote.pk)
    for insumo, quantidade in necessidades:
        estoque.registrar_saida(insumo, quantidade, usuario=usuario, tipo=estoque.Tipo.SAIDA_PLANTIO, origem=origem,
                                motivo=f'Plantio do lote {lote.codigo}', momento=momento)
    auditoria.registrar(
        auditoria.Tipo.PLANTIO, usuario, lote,
        f'Plantou {lote.codigo}: {estoque.formatar(area_m2)} m² de {cultura} na mesa {mesa.identificacao}',
        depois=auditoria.foto(lote),
        detalhes={'estimativa': estimativa.como_dict(),
                  'insumos': [{'insumo': i.nome, 'quantidade': q, 'unidade': i.unidade} for i, q in necessidades]},
        momento=momento,
    )
    return lote


def esperado_restante(lote: LotePlantio) -> Decimal:
    """Produção esperada pela ficha menos as perdas já registradas no cultivo."""
    return max(lote.expectativa_producao - lote.perda_acumulada, Decimal(0))


def converter_perda(lote: LotePlantio, quantidade: Decimal, unidade: str) -> Decimal:
    """Perda em kg ou em plantas -> unidade da produção do lote.

    Plantas sempre convertem (cada planta vale esperado / plantas estimadas). Quilos só fazem sentido
    quando o lote é medido em kg; para cultura vendida por unidade, informe em plantas."""
    if unidade == PerdaProducao.Unidade.PLANTAS:
        por_planta = lote.expectativa_producao / max(lote.quantidade_plantas_estimada, 1)
        return (quantidade * por_planta).quantize(TRES_CASAS)
    if lote.unidade_producao != Cultura.UnidadeBase.KG:
        raise RegraDeNegocio(f'{lote.cultura_id} é medida por unidade: informe a perda em plantas.')
    return quantidade.quantize(TRES_CASAS)


@transaction.atomic
def registrar_perda(lote: LotePlantio, *, motivo: str, usuario, quantidade=None, unidade=None, total=False,
                    descricao='', data=None) -> PerdaProducao:
    """Perda durante o cultivo. Parcial: abate da produção esperada e o lote segue em cultivo.
    Total (ou quando as perdas somam todo o esperado): o lote vira perdido e a ordem aberta é cancelada."""
    lote = LotePlantio.objects.select_for_update().get(pk=lote.pk)
    if lote.status not in STATUS_EM_CULTIVO:
        raise RegraDeNegocio(f'O lote {lote.codigo} já está encerrado ({lote.get_status_display()}).')
    if motivo not in PerdaProducao.Motivo.values:
        raise RegraDeNegocio('Escolha o motivo da perda.')
    data = data or timezone.localdate()
    if data < lote.data_plantio or data > timezone.localdate():
        raise RegraDeNegocio('A data da perda precisa estar entre o plantio e hoje.')

    restante = esperado_restante(lote)
    if total:
        quantidade, unidade, base = restante, lote.unidade_producao, restante
    else:
        quantidade = estoque.decimal(quantidade)
        if quantidade <= 0:
            raise RegraDeNegocio('A quantidade perdida deve ser maior que zero.')
        base = min(converter_perda(lote, quantidade, unidade), restante)

    perda = PerdaProducao.objects.create(
        lote=lote, quantidade=quantidade, unidade=unidade, quantidade_base=base, motivo=motivo,
        descricao=descricao or '', data=data, funcionario=Funcionario.do_usuario(usuario) if usuario else None,
    )
    lote.perda_acumulada += base
    perdeu_tudo = total or lote.perda_acumulada >= lote.expectativa_producao
    campos = ['perda_acumulada']
    if perdeu_tudo:
        lote.status = Status.PERDIDO
        campos.append('status')
        lote.ordens_colheita.filter(status='PENDENTE').update(status='CANCELADA', encerrada_em=timezone.now(),
                                                              observacao='Cancelada: lote perdido.')
    lote.save(update_fields=campos)
    unidade_lote = lote.get_unidade_producao_display().lower()
    auditoria.registrar(
        auditoria.Tipo.PERDA, usuario, lote,
        f'{"Perda total" if perdeu_tudo else "Perda parcial"} no lote {lote.codigo}: '
        f'{estoque.formatar(base)} ({unidade_lote}), {perda.get_motivo_display().lower()}'
        + (f' - {descricao}' if descricao else ''),
        detalhes={'perda_id': perda.pk, 'quantidade': quantidade, 'unidade': unidade, 'convertida': base,
                  'perda_acumulada': lote.perda_acumulada, 'lote_perdido': perdeu_tudo},
    )
    return perda


def datas_de_manejo(lote: LotePlantio, item: CulturaInsumoPadrao, ate: date) -> list[date]:
    """Dias de aplicação já vencidos: plantio + n × periodicidade, antes da colheita prevista."""
    datas, n = [], 1
    while True:
        dia = lote.data_plantio + timedelta(days=n * item.periodicidade_dias)
        if dia > ate or dia >= lote.data_prevista_colheita:
            return datas
        datas.append(dia)
        n += 1


def executar_manejo(hoje: date | None = None, usuario=None) -> dict:
    """Baixa os manejos vencidos dos lotes em cultivo. Idempotente: cada (lote, item, dia) uma vez só.
    Sem saldo, a aplicação fica pendente e é tentada de novo na próxima execução."""
    hoje = hoje or timezone.localdate()
    feitas, pendentes = [], []
    lotes = LotePlantio.objects.filter(status=Status.ATIVO).select_related('cultura_id')
    for lote in lotes:
        itens = lote.cultura_id.insumos_padrao.filter(ativo=True, fase=CulturaInsumoPadrao.Fase.MANUTENCAO)
        for item in itens.select_related('insumo'):
            ja_feitas = set(ManejoExecucao.objects.filter(lote=lote, item_padrao=item).values_list('data', flat=True))
            for dia in datas_de_manejo(lote, item, hoje):
                if dia in ja_feitas:
                    continue
                quantidade = (item.quantidade_por_m2 * lote.area_m2).quantize(TRES_CASAS)
                try:
                    with transaction.atomic():
                        ManejoExecucao.objects.create(lote=lote, item_padrao=item, data=dia)
                        estoque.registrar_saida(
                            item.insumo, quantidade, usuario=usuario, tipo=estoque.Tipo.SAIDA_MANUTENCAO,
                            origem=estoque.Origem('lote', lote.pk), motivo=f'Manejo de {dia:%d/%m} do lote {lote.codigo}',
                            # Atrasada (rotina não rodou no dia): fica registrada na data em que venceu
                            momento=timezone.make_aware(datetime.combine(dia, HORA_DO_MANEJO)) if dia < hoje else None,
                        )
                    feitas.append({'lote': lote.codigo, 'insumo': item.insumo.nome, 'data': dia, 'quantidade': quantidade})
                except RegraDeNegocio as erro:
                    pendentes.append({'lote': lote.codigo, 'insumo': item.insumo.nome, 'data': dia, 'erro': erro.mensagem})
    return {'feitas': feitas, 'pendentes': pendentes}


def marcar_prontos(hoje: date | None = None) -> list[str]:
    """Lotes em cultivo que chegaram à data prevista viram "pronto para colher"."""
    hoje = hoje or timezone.localdate()
    from colheita.services import abrir_ordem  # colheita importa este módulo

    prontos = list(LotePlantio.objects.filter(status=Status.ATIVO, data_prevista_colheita__lte=hoje))
    for lote in prontos:
        LotePlantio.objects.filter(pk=lote.pk).update(status=Status.PRONTO)
        abrir_ordem(lote, usuario=None)
        auditoria.registrar(auditoria.Tipo.ALTERACAO_CADASTRO, None, lote,
                            f'Lote {lote.codigo} chegou à data prevista e está pronto para colher',
                            antes={'status': Status.ATIVO}, depois={'status': Status.PRONTO},
                            detalhes={'acao': 'rotina_diaria'})
    return [lote.codigo for lote in prontos]


def rotina_diaria(hoje: date | None = None) -> dict:
    """Manejo antes do "pronto": a última aplicação vencida ainda é baixada no dia em que o lote fica pronto."""
    manejo = executar_manejo(hoje)
    return {**manejo, 'prontos': marcar_prontos(hoje)}
