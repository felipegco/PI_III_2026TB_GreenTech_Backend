from django.utils.dateparse import parse_date
from rest_framework import mixins, status, viewsets
from rest_framework.response import Response

from . import services
from .models import Colheita
from .serializers import ColheitaSerializer


class ColheitaViewSet(mixins.CreateModelMixin, viewsets.ReadOnlyModelViewSet):
    """Histórico de colheitas (?lote=&cultura=&inicio=&fim=). POST registra e encerra o lote.
    Sem edição nem exclusão: a colheita já movimentou o lote e a auditoria."""
    serializer_class = ColheitaSerializer
    queryset = Colheita.objects.all()

    def get_queryset(self):
        params = self.request.query_params
        queryset = Colheita.objects.select_related('lote_id__cultura_id', 'lote_id__mesa_id', 'funcionario_id')
        if params.get('lote'):
            queryset = queryset.filter(lote_id=params['lote'])
        if params.get('cultura'):
            queryset = queryset.filter(lote_id__cultura_id=params['cultura'])
        if parse_date(params.get('inicio') or ''):
            queryset = queryset.filter(data_colheita__gte=params['inicio'])
        if parse_date(params.get('fim') or ''):
            queryset = queryset.filter(data_colheita__lte=params['fim'])
        return queryset

    def create(self, request, *args, **kwargs):
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        dados = serializer.validated_data
        colheita = services.registrar_colheita(
            dados['lote_id'], dados['quantidade_colhida'], usuario=request.user,
            data=dados.get('data_colheita'), observacao=dados.get('observacao', ''),
        )
        return Response(self.get_serializer(colheita).data, status=status.HTTP_201_CREATED)
