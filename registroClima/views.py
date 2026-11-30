import hmac

from django.conf import settings
from django.db.models import OuterRef, Subquery
from django.utils import timezone
from rest_framework import viewsets, status
from rest_framework.permissions import BasePermission
from rest_framework.response import Response
from rest_framework.decorators import action
from alerta.services import gerar_alertas
from configuracao.models import LocalizacaoPropriedade
from configuracao.previsao import previsao_chuva
from configuracao.views import pode_configurar
from . import controle
from .ia.servico import PREFIXO_IA, ao_receber_leitura, decidir_todas
from .models import DecisaoIrrigacao, ModoIrrigacao, RegistroClima, RegistroIrrigacao
from .serializers import (
    AcionarValvulaSerializer, DecisaoIrrigacaoSerializer, ModoIrrigacaoSerializer, RegistroClimaSerializer, RegistroIrrigacaoSerializer,
)

LIMITE_DECISOES_PADRAO = 50
LIMITE_DECISOES_MAXIMO = 200

API_KEY_PREFIX = 'Api-Key '

# Permissão por API Key para evitar expiração de JWT nos microcontroladores.
# A chave vem da variável de ambiente IOT_API_KEY; sem ela configurada, a ingestão fica bloqueada.
class HasAPIKey(BasePermission):
    def has_permission(self, request, view):
        chave_esperada = settings.IOT_API_KEY
        cabecalho = request.headers.get('Authorization', '')
        if not chave_esperada or not cabecalho.startswith(API_KEY_PREFIX):
            return False
        chave_recebida = cabecalho[len(API_KEY_PREFIX):]
        return hmac.compare_digest(chave_recebida.encode(), chave_esperada.encode())

class RegistroClimaViewSet(viewsets.ModelViewSet):
    queryset = RegistroClima.objects.all()
    serializer_class = RegistroClimaSerializer

    def perform_create(self, serializer):
        # Toda leitura nova, manual ou dos sensores, passa pelos alertas e, com umidade do solo, pela IA da irrigação
        leitura = serializer.save()
        gerar_alertas(leitura)
        ao_receber_leitura(leitura)

    @action(detail=False, methods=['get'])
    def ultimas(self, request):
        """Leitura mais recente de cada mesa, para o dashboard em tempo real."""
        mais_recente_da_mesa = RegistroClima.objects.filter(
            mesa_id=OuterRef('mesa_id')
        ).order_by('-data_registro', '-id').values('id')[:1]
        leituras = RegistroClima.objects.filter(id=Subquery(mais_recente_da_mesa))
        return Response(self.get_serializer(leituras, many=True).data)

    @action(detail=False, methods=['post'], permission_classes=[HasAPIKey])
    def receber_dados_iot(self, request):
        serializer = self.get_serializer(data=request.data)
        if serializer.is_valid():
            self.perform_create(serializer)
            return Response({"status": "Dados de clima registrados com sucesso!"}, status=status.HTTP_201_CREATED)
        return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)


class RegistroIrrigacaoViewSet(viewsets.ModelViewSet):
    queryset = RegistroIrrigacao.objects.all()
    serializer_class = RegistroIrrigacaoSerializer

    @action(detail=False, methods=['post'], permission_classes=[HasAPIKey])
    def atualizar_status(self, request):
        serializer = self.get_serializer(data=request.data)
        if serializer.is_valid():
            serializer.save()
            return Response({"status": "Telemetria de irrigação atualizada com sucesso!"}, status=status.HTTP_201_CREATED)
        return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)

    # --- Irrigação inteligente (RF10). detail=False: sem isso o router trataria "status" como id ---

    @action(detail=False, methods=['get'])
    def status(self, request):
        """Modo, previsão de chuva e o painel de cada válvula (estado, consumo de hoje, umidade do solo, cultura
        plantada e a última decisão da IA). Mesas sem válvula (NFT) vêm à parte."""
        modo = ModoIrrigacao.atual()
        agora = timezone.now()
        com_valvula, sem_valvula = controle.mesas_com_valvula()
        valvulas = []
        for mesa in com_valvula:
            painel = controle.painel_da_mesa(mesa, agora)
            decisao = painel['ultima_decisao']
            painel['ultima_decisao'] = DecisaoIrrigacaoSerializer(decisao).data if decisao else None
            valvulas.append(painel)
        manual = modo.modo == ModoIrrigacao.Modo.MANUAL
        return Response({
            'modo': modo.modo,
            'modo_nome': modo.get_modo_display(),
            'modo_atualizado_em': modo.atualizado_em,
            'modo_atualizado_por': (modo.atualizado_por.get_full_name() or modo.atualizado_por.get_username())
            if modo.atualizado_por else None,
            'pode_alterar_modo': pode_configurar(request.user),
            'pode_acionar': manual,
            'localizacao_configurada': LocalizacaoPropriedade.atual() is not None,
            'previsao_chuva': previsao_chuva().para_dict(),
            'resumo': {'abertas': sum(1 for v in valvulas if v['aberta']), 'total': len(valvulas),
                       'consumo_hoje_l': round(sum(v['consumo_hoje_l'] for v in valvulas), 1)},
            'valvulas': valvulas,
            'mesas_sem_valvula': [{'mesa_id': m.id, 'mesa': m.identificacao, 'estufa': m.estufa.nome_setor}
                                  for m in sem_valvula],
        })

    @action(detail=False, methods=['post'])
    def acionar(self, request):
        """POST {mesa, abrir: true|false, motivo?}: abre ou fecha a válvula pelo site (só no modo manual)."""
        entrada = AcionarValvulaSerializer(data=request.data)
        entrada.is_valid(raise_exception=True)
        d = entrada.validated_data
        controle.acionar_manual(d['mesa'], abrir=d['abrir'], usuario=request.user, motivo=d['motivo'])
        return Response(controle.painel_da_mesa(d['mesa']) | {'ultima_decisao': None}, status=status.HTTP_201_CREATED)

    @action(detail=False, methods=['get'])
    def acionamentos(self, request):
        """Histórico de comandos das válvulas (?mesa=&origem=IA|MANUAL|DISPOSITIVO&limite=), mais recentes primeiro."""
        registros = RegistroIrrigacao.objects.select_related('mesa_id').order_by('-data_registro', '-id')
        mesa = request.query_params.get('mesa')
        if mesa:
            if not mesa.isdigit():
                return Response({'error': 'mesa deve ser o id numérico da mesa.'}, status=status.HTTP_400_BAD_REQUEST)
            registros = registros.filter(mesa_id=int(mesa))
        filtro_origem = request.query_params.get('origem')
        if filtro_origem == 'IA':
            registros = registros.filter(observacoes__contains=PREFIXO_IA)
        elif filtro_origem == 'MANUAL':
            registros = registros.filter(observacoes__contains=controle.PREFIXO_MANUAL)
        elif filtro_origem == 'DISPOSITIVO':
            registros = registros.exclude(observacoes__contains=PREFIXO_IA).exclude(
                observacoes__contains=controle.PREFIXO_MANUAL)
        try:
            limite = max(1, min(int(request.query_params.get('limite', LIMITE_DECISOES_PADRAO)), LIMITE_DECISOES_MAXIMO))
        except ValueError:
            limite = LIMITE_DECISOES_PADRAO
        return Response([{**RegistroIrrigacaoSerializer(r).data, 'mesa': r.mesa_id.identificacao,
                          'origem': controle.origem(r)} for r in registros[:limite]])

    @action(detail=False, methods=['get'], url_path='decisoes-ia')
    def decisoes_ia(self, request):
        """
        Decisões mais recentes da IA. Filtros: ?mesa=<id>, ?limite=<n> (padrão 50, máximo 200) e
        ?so_mudancas=1 (só abrir e fechar, sem os "manter" de cada leitura).
        """
        decisoes = DecisaoIrrigacao.objects.select_related('mesa_id')
        if request.query_params.get('so_mudancas') in ('1', 'true'):
            decisoes = decisoes.filter(acao__in=[DecisaoIrrigacao.Acao.ABRIR, DecisaoIrrigacao.Acao.FECHAR])
        mesa = request.query_params.get('mesa')
        if mesa:
            if not mesa.isdigit():
                return Response({'error': 'mesa deve ser o id numérico da mesa.'}, status=status.HTTP_400_BAD_REQUEST)
            decisoes = decisoes.filter(mesa_id=int(mesa))
        try:
            limite = int(request.query_params.get('limite', LIMITE_DECISOES_PADRAO))
        except ValueError:
            limite = LIMITE_DECISOES_PADRAO
        limite = max(1, min(limite, LIMITE_DECISOES_MAXIMO))
        return Response(DecisaoIrrigacaoSerializer(decisoes[:limite], many=True).data)

    @action(detail=False, methods=['post'])
    def modo(self, request):
        """Troca entre MANUAL (IA só sugere) e AUTOMATICO_IA (IA aciona as válvulas). Gerentes e admins."""
        if not pode_configurar(request.user):
            return Response({'error': 'Só gerentes e administradores alteram o modo de irrigação.'},
                            status=status.HTTP_403_FORBIDDEN)
        entrada = ModoIrrigacaoSerializer(data=request.data)
        entrada.is_valid(raise_exception=True)
        modo = ModoIrrigacao.atual()
        modo.modo = entrada.validated_data['modo']
        modo.atualizado_por = request.user
        modo.save()
        return Response({'modo': modo.modo, 'modo_nome': modo.get_modo_display()})

    @action(detail=False, methods=['post'])
    def avaliar(self, request):
        """Roda a árvore agora para todas as mesas. No automático, abre e fecha as válvulas. Gerentes e admins."""
        if not pode_configurar(request.user):
            return Response({'error': 'Só gerentes e administradores disparam a avaliação da irrigação.'},
                            status=status.HTTP_403_FORBIDDEN)
        decisoes = decidir_todas()
        return Response(DecisaoIrrigacaoSerializer(decisoes, many=True).data, status=status.HTTP_201_CREATED)
