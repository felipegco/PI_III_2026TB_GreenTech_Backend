from auditoria.mixins import AuditoriaCadastroMixin
from rest_framework import viewsets
from estufa.models import Estufa
from estufa.serializers import EstufaSerializer

class EstufaViewSet(AuditoriaCadastroMixin, viewsets.ModelViewSet):
    queryset = Estufa.objects.all()
    serializer_class = EstufaSerializer