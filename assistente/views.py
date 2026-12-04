from rest_framework import serializers, status
from rest_framework.response import Response
from rest_framework.views import APIView

from .llm import AssistenteIndisponivel, responder

MAXIMO_DA_MENSAGEM = 2000
MAXIMO_DO_HISTORICO = 10


class ItemHistoricoSerializer(serializers.Serializer):
    papel = serializers.ChoiceField(choices=['usuario', 'assistente'])
    texto = serializers.CharField(max_length=6000, trim_whitespace=True)


class PerguntaSerializer(serializers.Serializer):
    mensagem = serializers.CharField(max_length=MAXIMO_DA_MENSAGEM, trim_whitespace=True)
    historico = ItemHistoricoSerializer(many=True, required=False, default=list)


class ChatAssistenteView(APIView):
    """
    POST /api/ia/chat-assistant/ {mensagem, historico?: [{papel: usuario|assistente, texto}]}
    → {mensagem, consultas}. Só consulta (rotas GET da própria API, com as permissões do cargo de quem pergunta).
    503 quando o modelo de linguagem não está configurado ou não responde.
    """

    def post(self, request):
        entrada = PerguntaSerializer(data=request.data)
        entrada.is_valid(raise_exception=True)
        dados = entrada.validated_data
        try:
            resposta = responder(request.user, dados['mensagem'], dados['historico'][-MAXIMO_DO_HISTORICO:])
        except AssistenteIndisponivel as erro:
            return Response({'error': str(erro)}, status=status.HTTP_503_SERVICE_UNAVAILABLE)
        return Response({'mensagem': resposta.texto, 'consultas': resposta.consultas})
