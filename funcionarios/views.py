from rest_framework import viewsets, status
from rest_framework.decorators import action
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView
from rest_framework_simplejwt.tokens import RefreshToken

from auditoria.models import LogAuditoria

from .models import Funcionario
from .permissoes import AdminEscreveTodosLeem, SomenteGestor
from .serializers import FuncionarioSerializer, AlterarSenhaSerializer


class FuncionariosViewSet(viewsets.ModelViewSet):
    queryset = Funcionario.objects.all()
    serializer_class = FuncionarioSerializer

    def get_permissions(self):
        if self.action in ('me', 'alterar_senha'):
            return [IsAuthenticated()]
        return [IsAuthenticated(), AdminEscreveTodosLeem()]

    @action(detail=False, methods=['get', 'patch', 'put'], url_path='me')
    def me(self, request):
        try:
            funcionario = Funcionario.objects.get(usuario=request.user)
        except Funcionario.DoesNotExist:
            return Response(
                {"detail": "Funcionário não encontrado para este usuário."},
                status=status.HTTP_404_NOT_FOUND
            )

        if request.method == 'GET':
            serializer = self.get_serializer(funcionario)
            return Response(serializer.data, status=status.HTTP_200_OK)

        elif request.method in ['PATCH', 'PUT']:
            partial = request.method == 'PATCH'
            serializer = self.get_serializer(funcionario, data=request.data, partial=partial)

            if serializer.is_valid():
                serializer.save()
                return Response(serializer.data, status=status.HTTP_200_OK)

            return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)

    @action(detail=False, methods=['post'], url_path='me/alterar-senha')
    def alterar_senha(self, request):
        user = request.user
        serializer = AlterarSenhaSerializer(data=request.data)

        if serializer.is_valid():
            if not user.check_password(serializer.validated_data.get("senha_atual")):
                return Response(
                    {"senha_atual": "A senha atual está incorreta."},
                    status=status.HTTP_400_BAD_REQUEST
                )

            user.set_password(serializer.validated_data.get("nova_senha"))
            user.save()

            return Response({"message": "Senha alterada com sucesso!"}, status=status.HTTP_200_OK)

        return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)


class LogoutView(APIView):

    def post(self, request):
        try:
            refresh_token = request.data["refresh"]

            token = RefreshToken(refresh_token)
            token.blacklist()

            return Response(
                {"message": "Logout realizado com sucesso!"},
                status=status.HTTP_205_RESET_CONTENT
            )
        except Exception:
            return Response(
                {"error": "Token inválido ou já expirado."},
                status=status.HTTP_400_BAD_REQUEST
            )


class AuditoriaGeralView(APIView):
    """Obsoleta: use GET /api/auditoria/ (filtros e CSV). Mantida no formato antigo para a tela de Histórico."""
    permission_classes = [SomenteGestor]

    ACOES = {'criou': 'ADICIONOU', 'alterou': 'MODIFICOU', 'excluiu': 'DELETOU'}

    def get(self, request):
        logs = LogAuditoria.objects.select_related('usuario')[:200]
        return Response([{
            'id_log': log.id,
            'usuario': log.usuario.get_username() if log.usuario else 'Sistema',
            'acao': self.ACOES.get((log.detalhes or {}).get('acao'), log.get_tipo_display().upper()),
            'tabela_afetada': log.entidade_tipo,
            'registro_afetado': f'#{log.entidade_id}' if log.entidade_id else '',
            'detalhes': log.descricao,
            'data_hora': log.data_hora,
        } for log in logs])
