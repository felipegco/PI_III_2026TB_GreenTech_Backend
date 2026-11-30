from rest_framework import serializers

from .models import LogAuditoria


class LogAuditoriaSerializer(serializers.ModelSerializer):
    tipo_nome = serializers.CharField(source='get_tipo_display', read_only=True)
    usuario_nome = serializers.SerializerMethodField()

    class Meta:
        model = LogAuditoria
        fields = ['id', 'data_hora', 'usuario', 'usuario_nome', 'tipo', 'tipo_nome', 'entidade_tipo',
                  'entidade_id', 'descricao', 'antes', 'depois', 'detalhes']

    def get_usuario_nome(self, log):
        return log.usuario.get_username() if log.usuario else 'Sistema'
