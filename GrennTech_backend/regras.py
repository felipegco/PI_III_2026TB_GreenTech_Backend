from django.core.exceptions import ValidationError as DjangoValidationError
from rest_framework import status
from rest_framework.response import Response
from rest_framework.views import exception_handler


class RegraDeNegocio(Exception):
    def __init__(self, mensagem, status_http=status.HTTP_400_BAD_REQUEST):
        super().__init__(mensagem)
        self.mensagem = mensagem
        self.status_http = status_http


def tratar_excecao(exc, context):
    if isinstance(exc, RegraDeNegocio):
        return Response({'error': exc.mensagem}, status=exc.status_http)
    if isinstance(exc, DjangoValidationError):
        return Response({'error': ' '.join(exc.messages)}, status=status.HTTP_400_BAD_REQUEST)
    return exception_handler(exc, context)
