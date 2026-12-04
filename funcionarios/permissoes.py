"""Quem pode o quê. Gestor = superusuário ou membro dos grupos 'gerente' ou 'admin'."""
from rest_framework.permissions import SAFE_METHODS, BasePermission

GRUPOS_GESTORES = ('gerente', 'admin')
GRUPOS_ADMINISTRADORES = ('admin',)


def _no_grupo(usuario, grupos) -> bool:
    if not usuario or not usuario.is_authenticated:
        return False
    if usuario.is_superuser:
        return True
    return usuario.groups.filter(name__iregex=r'^(%s)$' % '|'.join(grupos)).exists()


def eh_gestor(usuario) -> bool:
    return _no_grupo(usuario, GRUPOS_GESTORES)


def eh_admin(usuario) -> bool:
    return _no_grupo(usuario, GRUPOS_ADMINISTRADORES)


class SomenteGestor(BasePermission):
    message = 'Acesso restrito a gerentes e administradores.'

    def has_permission(self, request, view):
        return eh_gestor(request.user)


class GestorEscreveTodosLeem(BasePermission):
    message = 'Apenas gerentes e administradores alteram cadastros.'

    def has_permission(self, request, view):
        return request.method in SAFE_METHODS or eh_gestor(request.user)


class AdminEscreveTodosLeem(BasePermission):
    message = 'Apenas administradores cadastram, alteram ou removem usuários.'

    def has_permission(self, request, view):
        return request.method in SAFE_METHODS or eh_admin(request.user)
