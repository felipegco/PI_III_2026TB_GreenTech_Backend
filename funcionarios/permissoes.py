"""Quem pode o quê. Gestor = superusuário ou membro dos grupos 'gerente' ou 'admin'."""
from rest_framework.permissions import BasePermission

GRUPOS_GESTORES = ('gerente', 'admin')


def eh_gestor(usuario) -> bool:
    if not usuario or not usuario.is_authenticated:
        return False
    if usuario.is_superuser:
        return True
    return usuario.groups.filter(name__iregex=r'^(%s)$' % '|'.join(GRUPOS_GESTORES)).exists()


class SomenteGestor(BasePermission):
    message = 'Acesso restrito a gerentes e administradores.'

    def has_permission(self, request, view):
        return eh_gestor(request.user)
