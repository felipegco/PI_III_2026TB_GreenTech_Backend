"""Controle das válvulas: painel de cada mesa (estado, consumo, umidade do solo, sugestão da IA) e o acionamento
manual pelo site. No modo automático quem aciona é a IA; no manual, a equipe abre e fecha por aqui.
Como ainda não há hardware, o comando é o próprio RegistroIrrigacao (o relé lê o último estado da válvula)."""
from datetime import datetime, time

from django.db import transaction
from django.utils import timezone

from auditoria import services as auditoria
from GrennTech_backend.regras import RegraDeNegocio
from lotePlantio.models import STATUS_EM_CULTIVO
from mesa.models import Mesa
from .ia.servico import FLUXO_PADRAO_L_MIN, PREFIXO_IA, faixa_solo_da_mesa, ultima_leitura_com_solo, valvula_da_mesa
from .ia.dados import SOLO_ABRE, SOLO_FECHA
from .models import DecisaoIrrigacao, ModoIrrigacao, RegistroIrrigacao

PREFIXO_MANUAL = '[MANUAL]'


def origem(registro) -> str:
    """Quem deu o último comando: a IA, alguém pelo site ou o próprio dispositivo."""
    observacoes = registro.observacoes or ''
    if PREFIXO_IA in observacoes:
        return 'IA'
    if PREFIXO_MANUAL in observacoes:
        return 'MANUAL'
    return 'DISPOSITIVO'


def _minutos_desde(momento, agora):
    return max((agora - momento).total_seconds() / 60, 0)


def consumo_hoje(mesa, agora=None) -> float:
    """Litros de hoje: ciclos fechados hoje + o que a válvula aberta já gastou desde a meia-noite (ou desde que abriu)."""
    agora = agora or timezone.now()
    meia_noite = timezone.make_aware(datetime.combine(timezone.localdate(agora), time.min))
    fechados = RegistroIrrigacao.objects.filter(mesa_id=mesa, status_atual='inativa', data_registro__gte=meia_noite)
    total = sum(float(r.consumo_ciclo_l) for r in fechados)
    _, ultimo = valvula_da_mesa(mesa)
    if ultimo and ultimo.status_atual == 'ativa':
        total += _minutos_desde(max(ultimo.data_registro, meia_noite), agora) * float(ultimo.fluxo_l_min)
    return round(total, 1)


def tem_valvula(mesa) -> bool:
    """Mesa com irrigação por válvula: já recebeu comando ou tem sensor de umidade do solo.
    As mesas NFT (solução circulando nos perfis) não têm."""
    return mesa.registros_irrigacao.exists() or ultima_leitura_com_solo(mesa) is not None


def painel_da_mesa(mesa, agora=None) -> dict:
    agora = agora or timezone.now()
    valvula_id, ultimo = valvula_da_mesa(mesa)
    aberta = bool(ultimo and ultimo.status_atual == 'ativa')
    leitura = ultima_leitura_com_solo(mesa)
    decisao = DecisaoIrrigacao.objects.filter(mesa_id=mesa).first()
    culturas = sorted({lote.cultura_id.nome_cultura for lote in
                       mesa.lotes_plantio.filter(status__in=STATUS_EM_CULTIVO).select_related('cultura_id')})
    faixa = faixa_solo_da_mesa(mesa)
    return {
        'valvula_id': valvula_id, 'mesa_id': mesa.id, 'mesa': mesa.identificacao,
        # Faixa de umidade do solo que a IA usa (ficha da cultura plantada; sem cultivo, a padrão)
        'faixa_solo': {'minima': faixa.minima, 'maxima': faixa.maxima, 'cultura': faixa.cultura} if faixa
        else {'minima': SOLO_ABRE, 'maxima': SOLO_FECHA, 'cultura': None},
        'estufa_id': mesa.estufa_id, 'estufa': mesa.estufa.nome_setor, 'culturas': culturas,
        'status_atual': 'ativa' if aberta else 'inativa', 'aberta': aberta,
        'desde': ultimo.data_registro if ultimo else None,
        'minutos_no_estado': round(_minutos_desde(ultimo.data_registro, agora)) if ultimo else None,
        'fluxo_l_min': float(ultimo.fluxo_l_min) if aberta else 0.0,
        'ultimo_comando_por': origem(ultimo) if ultimo else None,
        'consumo_hoje_l': consumo_hoje(mesa, agora),
        'umidade_solo': float(leitura.umidade_solo) if leitura else None,
        'leitura_em': leitura.data_registro if leitura else None,
        'ultima_decisao': decisao,
    }


def mesas_com_valvula():
    mesas = Mesa.objects.filter(estufa__isnull=False).select_related('estufa').order_by('estufa__nome_setor', 'identificacao')
    com, sem = [], []
    for mesa in mesas:
        (com if tem_valvula(mesa) else sem).append(mesa)
    return com, sem


@transaction.atomic
def acionar_manual(mesa: Mesa, *, abrir: bool, usuario, motivo='') -> RegistroIrrigacao:
    """Abre ou fecha a válvula pelo site. Só no modo manual: no automático a IA desfaria o comando."""
    if ModoIrrigacao.atual().modo != ModoIrrigacao.Modo.MANUAL:
        raise RegraDeNegocio('No modo automático quem abre e fecha as válvulas é a IA. Volte ao modo manual '
                             'para acionar pelo site.', 409)
    mesa = Mesa.objects.select_for_update(of=('self',)).select_related('estufa').get(pk=mesa.pk)
    if mesa.estufa_id is None or not tem_valvula(mesa):
        raise RegraDeNegocio(f'A mesa {mesa.identificacao} não tem válvula de irrigação.')
    valvula_id, ultimo = valvula_da_mesa(mesa)
    aberta = bool(ultimo and ultimo.status_atual == 'ativa')
    if abrir == aberta:
        raise RegraDeNegocio(f'A válvula {valvula_id} já está {"aberta" if aberta else "fechada"}.')

    agora = timezone.now()
    # Ao fechar, o ciclo gasta o fluxo da abertura pelo tempo que ficou aberta
    consumo = round(_minutos_desde(ultimo.data_registro, agora) * float(ultimo.fluxo_l_min), 1) if aberta else 0
    quem = usuario.get_full_name() or usuario.get_username()
    acao = 'Abriu' if abrir else 'Fechou'
    registro = RegistroIrrigacao.objects.create(
        mesa_id=mesa, valvula_id=valvula_id, status_atual='ativa' if abrir else 'inativa',
        fluxo_l_min=FLUXO_PADRAO_L_MIN if abrir else 0, consumo_ciclo_l=consumo, data_registro=agora,
        observacoes=f'{PREFIXO_MANUAL} {acao} pelo site ({quem})' + (f': {motivo}' if motivo else ''),
    )
    auditoria.registrar(
        auditoria.Tipo.IRRIGACAO, usuario, mesa,
        f'{acao} a válvula {valvula_id} da mesa {mesa.identificacao} manualmente'
        + (f' ({consumo:.1f} L no ciclo)'.replace('.', ',') if not abrir else '') + (f': {motivo}' if motivo else ''),
        detalhes={'valvula': valvula_id, 'abrir': abrir, 'consumo_ciclo_l': consumo, 'registro_id': registro.pk},
    )
    return registro
