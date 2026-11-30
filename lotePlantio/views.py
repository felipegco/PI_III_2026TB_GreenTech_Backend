from datetime import datetime, time

from django.db import transaction
from django.db.models import Count, Q, Sum
from django.utils import timezone
from django.utils.dateparse import parse_date
from rest_framework import mixins, status, viewsets
from rest_framework.decorators import action
from rest_framework.response import Response
from rest_framework.views import APIView

from auditoria import services as auditoria
from auditoria.models import LogAuditoria
from colheita.models import Colheita
from estufa.models import Estufa
from funcionarios.permissoes import eh_gestor
from GrennTech_backend.regras import RegraDeNegocio
from insumo import services as estoque
from insumo.models import MovimentacaoInsumo
from . import previsao, services
from .models import STATUS_EM_CULTIVO, LotePlantio, ManejoExecucao, PerdaProducao
from .serializers import (AplicacaoSerializer, DisponibilidadeSerializer, LotePlantioSerializer,
                          ManejoExecucaoSerializer, PerdaProducaoSerializer, PlantioSerializer, PrevisaoSafraSerializer,
                          PreviaAplicacaoSerializer, PularManejoSerializer, RegistrarPerdaSerializer)

Status = LotePlantio.StatusPlantio
ORDENACOES = {'plantio': 'data_plantio', '-plantio': '-data_plantio', 'colheita': 'data_prevista_colheita',
              '-colheita': '-data_prevista_colheita', 'area': 'area_m2', '-area': '-area_m2'}
# Pronto há mais que isso sem colheita conta como atrasado
DIAS_DE_TOLERANCIA = 3


def contexto_de_lotes(lotes):
    """Previsão de safra dos lotes em cultivo, calculada uma vez para a lista inteira."""
    hoje = timezone.localdate()
    em_cultivo = [lote for lote in lotes if lote.status in STATUS_EM_CULTIVO]
    colhidos = previsao.colhido_em_andamento(em_cultivo)
    modelo = previsao.preditor()
    return {'previsoes': {lote.pk: previsao.previsao_do_lote(lote, modelo, hoje, colhidos.get(lote.pk))
                          for lote in em_cultivo},
            'pendentes': services.manejos_pendentes(em_cultivo, hoje),
            'hoje': hoje}


def filtro_de_status(status_pedidos, hoje):
    """AT e PR não são gravados separados: PR é o lote em cultivo que já chegou à data prevista."""
    condicao = Q(pk__in=[])
    for codigo in status_pedidos:
        if codigo == Status.ATIVO:
            condicao |= Q(status=Status.ATIVO, data_prevista_colheita__gt=hoje)
        elif codigo == Status.PRONTO:
            condicao |= Q(status=Status.ATIVO, data_prevista_colheita__lte=hoje)
        else:
            condicao |= Q(status=codigo)
    return condicao


class LotePlantioViewSet(mixins.CreateModelMixin, mixins.UpdateModelMixin, mixins.DestroyModelMixin,
                         viewsets.ReadOnlyModelViewSet):
    """
    Produção. Filtros: ?status=AT,PR &cultura= &mesa= &estufa= &busca= &plantio_de= &plantio_ate=
    &colheita_de= &colheita_ate= &ordering=plantio|-plantio|colheita|-colheita|area|-area
    POST planta (baixa os insumos do plantio); PATCH só altera observações.
    """
    serializer_class = LotePlantioSerializer
    queryset = LotePlantio.objects.all()

    def get_queryset(self):
        p = self.request.query_params
        queryset = LotePlantio.objects.select_related('cultura_id', 'mesa_id__estufa').prefetch_related('ordens_colheita')
        if p.get('status'):
            queryset = queryset.filter(filtro_de_status(p['status'].split(','), timezone.localdate()))
        for parametro, campo in (('cultura', 'cultura_id'), ('mesa', 'mesa_id'), ('estufa', 'mesa_id__estufa')):
            if p.get(parametro):
                queryset = queryset.filter(**{campo: p[parametro]})
        if p.get('busca'):
            queryset = queryset.filter(Q(codigo__icontains=p['busca']) | Q(cultura_id__nome_cultura__icontains=p['busca']))
        for parametro, filtro in (('plantio_de', 'data_plantio__gte'), ('plantio_ate', 'data_plantio__lte'),
                                  ('colheita_de', 'data_prevista_colheita__gte'),
                                  ('colheita_ate', 'data_prevista_colheita__lte')):
            if parse_date(p.get(parametro) or ''):
                queryset = queryset.filter(**{filtro: p[parametro]})
        return queryset.order_by(ORDENACOES.get(p.get('ordering'), 'data_prevista_colheita'), 'id')

    def list(self, request, *args, **kwargs):
        lotes = list(self.get_queryset())
        return Response(self.get_serializer(lotes, many=True, context=contexto_de_lotes(lotes)).data)

    def retrieve(self, request, *args, **kwargs):
        lote = self.get_object()
        return Response(self.get_serializer(lote, context=contexto_de_lotes([lote])).data)

    def create(self, request, *args, **kwargs):
        entrada = PlantioSerializer(data=request.data)
        entrada.is_valid(raise_exception=True)
        d = entrada.validated_data
        lote = services.criar_lote(cultura=d['cultura_id'], mesa=d['mesa_id'], area_m2=d['area_m2'],
                                   data_plantio=d['data_plantio'], observacoes=d['observacoes'], usuario=request.user)
        return Response(self.get_serializer(lote, context=contexto_de_lotes([lote])).data, status=status.HTTP_201_CREATED)

    def perform_update(self, serializer):
        antes = serializer.instance.observacoes
        lote = serializer.save()
        if antes != lote.observacoes:
            auditoria.registrar(auditoria.Tipo.ALTERACAO_CADASTRO, self.request.user, lote,
                                f'Alterou as observações do lote {lote.codigo}', antes={'observacoes': antes},
                                depois={'observacoes': lote.observacoes}, detalhes={'acao': 'alterou'})

    @transaction.atomic
    def destroy(self, request, *args, **kwargs):
        """Cancela um plantio lançado por engano: estorna as baixas de insumo e apaga o lote."""
        if not eh_gestor(request.user):
            raise RegraDeNegocio('Apenas gerentes e administradores cancelam plantios.', status.HTTP_403_FORBIDDEN)
        lote = LotePlantio.objects.select_for_update().get(pk=self.get_object().pk)
        if lote.status not in STATUS_EM_CULTIVO or lote.colheita_set.exists():
            raise RegraDeNegocio(f'O lote {lote.codigo} já tem histórico ({lote.get_status_display()}) '
                                 'e não pode ser cancelado.')
        baixas = MovimentacaoInsumo.objects.filter(origem_tipo='lote', origem_id=lote.pk, estornada_por__isnull=True)
        for movimento in baixas.exclude(tipo_movimentacao=estoque.Tipo.ESTORNO):
            estoque.estornar(movimento, usuario=request.user, motivo=f'Cancelamento do plantio {lote.codigo}')
        foto, codigo, pk = auditoria.foto(lote), lote.codigo, lote.pk
        lote.delete()
        auditoria.registrar(auditoria.Tipo.PLANTIO, request.user, None, f'Cancelou o plantio {codigo}',
                            antes=foto, detalhes={'acao': 'excluiu'}, entidade_tipo='loteplantio', entidade_id=pk)
        return Response(status=status.HTTP_204_NO_CONTENT)

    @action(detail=True, methods=['post'])
    def registrar_perda(self, request, pk=None):
        """Perda no cultivo: parcial (abate do esperado) ou total (lote perdido)."""
        entrada = RegistrarPerdaSerializer(data=request.data)
        entrada.is_valid(raise_exception=True)
        d = entrada.validated_data
        services.registrar_perda(self.get_object(), motivo=d['motivo'], descricao=d['descricao'], usuario=request.user,
                                 quantidade=d.get('quantidade'), unidade=d.get('unidade'), total=d['total'],
                                 data=d.get('data'), confirmar_encerramento=d['confirmar_encerramento'])
        lote = self.get_queryset().get(pk=pk)
        return Response(self.get_serializer(lote, context=contexto_de_lotes([lote])).data)

    @action(detail=True)
    def manejos(self, request, pk=None):
        """Manejo do lote: o que a ficha sugere e ninguém respondeu, o que vem nos próximos 14 dias e o histórico."""
        lote = self.get_object()
        hoje = timezone.localdate()
        em_cultivo = lote.status in STATUS_EM_CULTIVO
        return Response({
            'pendentes': services.manejos_pendentes([lote], hoje).get(lote.pk, []),
            'proximos': services.proximos_manejos(lote, hoje) if em_cultivo else [],
            'historico': ManejoExecucaoSerializer(
                ManejoExecucao.objects.filter(lote=lote).select_related('insumo', 'item_padrao__insumo', 'funcionario'),
                many=True).data,
        })

    @action(detail=True, methods=['post'])
    def aplicar(self, request, pk=None):
        """O operador registra o que aplicou (mistura ou produto individual); a baixa sai na hora."""
        entrada = AplicacaoSerializer(data=request.data)
        entrada.is_valid(raise_exception=True)
        d = entrada.validated_data
        manejo = services.registrar_aplicacao(
            self.get_object(), insumo=d['insumo'], quantidade=d['quantidade'], usuario=request.user,
            item_padrao=d.get('item_padrao'), data_prevista=d.get('data_prevista'), aplicado_em=d.get('aplicado_em'),
            observacao=d['observacao'])
        return Response(ManejoExecucaoSerializer(manejo).data, status=status.HTTP_201_CREATED)

    @action(detail=True, methods=['post'], url_path='pular-manejo')
    def pular_manejo(self, request, pk=None):
        entrada = PularManejoSerializer(data=request.data)
        entrada.is_valid(raise_exception=True)
        d = entrada.validated_data
        manejo = services.pular_manejo(self.get_object(), item_padrao=d['item_padrao'],
                                       data_prevista=d['data_prevista'], usuario=request.user, motivo=d['motivo'])
        return Response(ManejoExecucaoSerializer(manejo).data, status=status.HTTP_201_CREATED)

    @action(detail=True)
    def historico(self, request, pk=None):
        """Linha do tempo do lote: plantio (com as baixas dele), manejos aplicados ou pulados, alterações,
        perdas e colheitas. A baixa do manejo aparece uma vez, como aplicação, e não por componente da mistura."""
        lote = self.get_object()
        unidade = lote.get_unidade_producao_display().lower()
        ao_meio_dia = lambda dia: timezone.make_aware(datetime.combine(dia, time(12)))  # noqa: E731
        logs = list(LogAuditoria.objects.filter(entidade_tipo='loteplantio', entidade_id=lote.pk).select_related('usuario'))
        eventos = [{'data_hora': log.data_hora, 'tipo': log.tipo, 'tipo_nome': log.get_tipo_display(),
                    'descricao': log.descricao, 'usuario': log.usuario.get_username() if log.usuario else 'Sistema'}
                   for log in logs if not log.descricao.startswith('Pulou o manejo')]  # o pulo vem dos manejos
        if not any(log.tipo == LogAuditoria.Tipo.PLANTIO for log in logs):
            eventos.append({'data_hora': ao_meio_dia(lote.data_plantio), 'tipo': 'PLANTIO', 'tipo_nome': 'Plantio',
                            'descricao': f'{estoque.formatar(lote.area_m2)} m² de {lote.cultura_id} na mesa '
                                         f'{lote.mesa_id.identificacao}', 'usuario': 'Sistema'})
        # Só as baixas do plantio e os estornos: as do manejo entram pelo registro da aplicação
        movimentos = (MovimentacaoInsumo.objects.filter(origem_tipo='lote', origem_id=lote.pk)
                      .exclude(tipo_movimentacao=estoque.Tipo.SAIDA_MANUTENCAO).select_related('insumo_id', 'funcionario_id'))
        eventos += [{'data_hora': m.data_movimentacao, 'tipo': m.tipo_movimentacao,
                     'tipo_nome': m.get_tipo_movimentacao_display(),
                     'descricao': f'{estoque.formatar(-m.quantidade, m.insumo_id.unidade)} de {m.insumo_id.nome}',
                     'usuario': m.funcionario_id.nome_completo if m.funcionario_id else 'Sistema'}
                    for m in movimentos]
        for manejo in ManejoExecucao.objects.filter(lote=lote).select_related('insumo', 'item_padrao__insumo', 'funcionario'):
            quem = manejo.funcionario.nome_completo if manejo.funcionario else 'Sistema'
            if manejo.status == ManejoExecucao.Status.PULADO:
                eventos.append({'data_hora': ao_meio_dia(manejo.data), 'tipo': 'MANEJO_PULADO', 'tipo_nome': 'Manejo pulado',
                                'descricao': f'{manejo.item_padrao.insumo.nome}: {manejo.observacao}', 'usuario': quem})
            else:
                avulsa = '' if manejo.item_padrao_id else ' (fora da agenda)'
                eventos.append({'data_hora': ao_meio_dia(manejo.aplicado_em or manejo.data), 'tipo': 'MANEJO',
                                'tipo_nome': f'Manejo{avulsa}',
                                'descricao': f'{estoque.formatar(manejo.quantidade, manejo.insumo.unidade)} de '
                                             f'{manejo.insumo.nome}' + (f' · {manejo.observacao}' if manejo.observacao else ''),
                                'usuario': quem})
        colheitas = Colheita.objects.filter(lote_id=lote).select_related('funcionario_id')
        eventos += [{'data_hora': ao_meio_dia(c.data_colheita), 'tipo': 'COLHEITA', 'tipo_nome': 'Colheita',
                     'descricao': f'Colhido {estoque.formatar(c.quantidade_colhida)} ({unidade})',
                     'usuario': c.funcionario_id.nome_completo if c.funcionario_id else 'Sistema'}
                    for c in colheitas]
        return Response(sorted(eventos, key=lambda e: e['data_hora'], reverse=True))


def filtrar_perdas(params):
    queryset = PerdaProducao.objects.select_related('lote__cultura_id', 'lote__mesa_id', 'funcionario')
    for parametro, campo in (('lote', 'lote'), ('cultura', 'lote__cultura_id'), ('motivo', 'motivo')):
        if params.get(parametro):
            queryset = queryset.filter(**{campo: params[parametro]})
    if parse_date(params.get('inicio') or ''):
        queryset = queryset.filter(data__gte=params['inicio'])
    if parse_date(params.get('fim') or ''):
        queryset = queryset.filter(data__lte=params['fim'])
    return queryset


class PerdaProducaoViewSet(viewsets.ReadOnlyModelViewSet):
    """Perdas no cultivo (?lote=&cultura=&motivo=&inicio=&fim=). Registrar: POST /lotes/{id}/registrar_perda/.
    GET /perdas/resumo/ soma por motivo e por cultura, nas duas unidades (kg e unidade)."""
    serializer_class = PerdaProducaoSerializer
    queryset = PerdaProducao.objects.all()

    def get_queryset(self):
        return filtrar_perdas(self.request.query_params)

    @action(detail=False)
    def resumo(self, request):
        perdas = self.get_queryset()
        def somar(campo):
            linhas = perdas.values(campo, 'lote__unidade_producao').annotate(total=Sum('quantidade_base'), registros=Count('id'))
            return [{'chave': l[campo], 'unidade': l['lote__unidade_producao'], 'total': l['total'],
                     'registros': l['registros']} for l in linhas.order_by('-total')]
        nomes_motivo = dict(PerdaProducao.Motivo.choices)
        por_motivo = [{**l, 'nome': nomes_motivo.get(l['chave'], l['chave'])} for l in somar('motivo')]
        por_cultura = [{**l, 'nome': l['chave']} for l in somar('lote__cultura_id__nome_cultura')]
        return Response({'por_motivo': por_motivo, 'por_cultura': por_cultura, 'registros': perdas.count()})


class PreviaAplicacaoView(APIView):
    """POST /api/producao/previa-aplicacao/ {insumo, quantidade} — quanto sai de cada produto, sem gravar."""

    def post(self, request):
        entrada = PreviaAplicacaoSerializer(data=request.data)
        entrada.is_valid(raise_exception=True)
        return Response(services.previa_aplicacao(entrada.validated_data['insumo'], entrada.validated_data['quantidade']))


class PreviaPlantioView(APIView):
    """POST /api/producao/preview/ — plantas, produção esperada, data prevista e insumos, sem gravar."""

    def post(self, request):
        entrada = PlantioSerializer(data=request.data)
        entrada.is_valid(raise_exception=True)
        d = entrada.validated_data
        return Response(services.previa(d['cultura_id'], d['mesa_id'], d['area_m2'], d['data_plantio']))


def _capacidade_mesa(mesa, lotes):
    ocupada = sum((lote.area_m2 for lote in lotes), start=0)
    return {'mesa_id': mesa.pk, 'mesa': mesa.identificacao, 'status_mesa': mesa.status_mesa,
            'area_total': mesa.area_m2, 'area_ocupada': ocupada, 'area_livre': max(mesa.area_m2 - ocupada, 0),
            'lotes': [{'id': lote.pk, 'codigo': lote.codigo, 'cultura': lote.cultura_id.nome_cultura,
                       'area_m2': lote.area_m2, 'status': lote.status} for lote in lotes]}


def capacidade_por_estufa():
    em_cultivo = {}
    for lote in LotePlantio.objects.filter(status__in=STATUS_EM_CULTIVO).select_related('cultura_id'):
        em_cultivo.setdefault(lote.mesa_id_id, []).append(lote)
    resultado = []
    for estufa in Estufa.objects.prefetch_related('mesas').order_by('nome_setor'):
        mesas = [_capacidade_mesa(m, em_cultivo.get(m.pk, [])) for m in sorted(estufa.mesas.all(), key=lambda m: m.identificacao)]
        total = sum((m['area_total'] for m in mesas), start=0)
        ocupada = sum((m['area_ocupada'] for m in mesas), start=0)
        resultado.append({'estufa_id': estufa.pk, 'estufa': estufa.nome_setor, 'area_estufa': estufa.area_m2,
                          'area_total': total, 'area_ocupada': ocupada, 'area_livre': max(total - ocupada, 0),
                          'percentual_ocupacao': round(ocupada * 100 / total) if total else 0, 'mesas': mesas})
    return resultado


class CapacidadeView(APIView):
    """GET /api/estrutura/capacidade/ — m² totais, ocupados e livres por estufa e mesa."""

    def get(self, request):
        return Response(capacidade_por_estufa())


class ResumoProducaoView(APIView):
    """GET /api/producao/resumo/ — cards do topo da tela de Produção."""
    JANELAS = (7, 15, 30)

    def get(self, request):
        hoje = timezone.localdate()
        estufas = capacidade_por_estufa()
        ativos = list(LotePlantio.objects.filter(status__in=STATUS_EM_CULTIVO))
        previsao_colheita = previsao.previsao_por_janela(hoje, self.JANELAS)
        prontos = [lote for lote in ativos if lote.data_prevista_colheita <= hoje]
        manejos = [p for lista in services.manejos_pendentes(ativos, hoje).values() for p in lista]
        return Response({
            'area_total_m2': sum((e['area_total'] for e in estufas), start=0),
            'area_ocupada_m2': sum((e['area_ocupada'] for e in estufas), start=0),
            'area_livre_m2': sum((e['area_livre'] for e in estufas), start=0),
            'lotes_em_cultivo': len(ativos),
            'prontos_para_colher': len(prontos),
            'atrasados': sum(1 for lote in prontos
                             if (hoje - lote.data_prevista_colheita).days > DIAS_DE_TOLERANCIA),
            'previsao_colheita': previsao_colheita,
            'manejos_pendentes': len(manejos),
            'manejos_atrasados': sum(1 for p in manejos if p['atrasado']),
        })


class PrevisaoSafraView(APIView):
    """GET /api/producao/previsao-safra/?semanas=8&cultura= — previsão por semana e cultura, com a faixa
    provável, os lotes que a compõem e qual modelo fez a conta."""

    def get(self, request):
        entrada = PrevisaoSafraSerializer(data=request.query_params)
        entrada.is_valid(raise_exception=True)
        d = entrada.validated_data
        return Response(previsao.safra(timezone.localdate(), d['semanas'], d.get('cultura')))


class DisponibilidadeView(APIView):
    """GET /api/producao/disponibilidade/?cultura=&quantidade=&data=&unidade_venda= — "o cliente quer 10 kg
    para tal dia": estoque do produto colhido + colheita prevista até a data, no cenário esperado e no pessimista."""

    def get(self, request):
        entrada = DisponibilidadeSerializer(data=request.query_params)
        entrada.is_valid(raise_exception=True)
        d = entrada.validated_data
        return Response(previsao.disponibilidade(d['cultura'], d['quantidade'], d['data'], timezone.localdate(),
                                                 unidade_venda=d.get('unidade_venda')))
