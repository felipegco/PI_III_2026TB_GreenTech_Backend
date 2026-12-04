from auditoria.mixins import AuditoriaCadastroMixin
from rest_framework import viewsets
from rest_framework.permissions import IsAuthenticated

from funcionarios.permissoes import GestorEscreveTodosLeem
from estufa.models import Estufa
from estufa.serializers import EstufaSerializer

class EstufaViewSet(AuditoriaCadastroMixin, viewsets.ModelViewSet):
    queryset = Estufa.objects.all()
    serializer_class = EstufaSerializer
    permission_classes = [IsAuthenticated, GestorEscreveTodosLeem]