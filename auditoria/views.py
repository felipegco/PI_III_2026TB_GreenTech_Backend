import csv

from django.http import HttpResponse
from django.utils.dateparse import parse_date
from rest_framework import viewsets
from rest_framework.decorators import action

from funcionarios.permissoes import SomenteGestor
from .models import LogAuditoria
from .serializers import LogAuditoriaSerializer


def filtrar_logs(queryset, params):
    """?tipo=&usuario=&entidade=&entidade_id=&inicio=AAAA-MM-DD&fim=AAAA-MM-DD&busca=texto"""
    if params.get('tipo'):
        queryset = queryset.filter(tipo__in=params['tipo'].split(','))
    if params.get('usuario'):
        queryset = queryset.filter(usuario_id=params['usuario'])
    if params.get('entidade'):
        queryset = queryset.filter(entidade_tipo=params['entidade'])
    if params.get('entidade_id'):
        queryset = queryset.filter(entidade_id=params['entidade_id'])
    if parse_date(params.get('inicio') or ''):
        queryset = queryset.filter(data_hora__date__gte=params['inicio'])
    if parse_date(params.get('fim') or ''):
        queryset = queryset.filter(data_hora__date__lte=params['fim'])
    if params.get('busca'):
        queryset = queryset.filter(descricao__icontains=params['busca'])
    return queryset


class LogAuditoriaViewSet(viewsets.ReadOnlyModelViewSet):
    """Somente leitura e só para gestores. GET /api/auditoria/ e /api/auditoria/csv/ (mesmos filtros)."""
    serializer_class = LogAuditoriaSerializer
    permission_classes = [SomenteGestor]

    def get_queryset(self):
        base = LogAuditoria.objects.select_related('usuario')
        return filtrar_logs(base, self.request.query_params)[:1000]

    @action(detail=False)
    def csv(self, request):
        resposta = HttpResponse(content_type='text/csv; charset=utf-8')
        resposta['Content-Disposition'] = 'attachment; filename="auditoria.csv"'
        resposta.write('﻿')  # BOM: o Excel abre os acentos certos
        escritor = csv.writer(resposta, delimiter=';')
        escritor.writerow(['Data e hora', 'Usuário', 'Tipo', 'Entidade', 'ID', 'Descrição'])
        for log in self.get_queryset():
            escritor.writerow([log.data_hora.strftime('%d/%m/%Y %H:%M:%S'),
                               log.usuario.get_username() if log.usuario else 'Sistema',
                               log.get_tipo_display(), log.entidade_tipo, log.entidade_id or '', log.descricao])
        return resposta
