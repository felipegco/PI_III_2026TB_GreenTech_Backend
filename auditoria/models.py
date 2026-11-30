from django.conf import settings
from django.core.serializers.json import DjangoJSONEncoder
from django.db import models
from django.utils import timezone


class LogAuditoria(models.Model):
    """Registro imutável de um evento do sistema: quem fez, quando, em qual registro e o que mudou."""

    class Tipo(models.TextChoices):
        ENTRADA_NOTA = 'ENTRADA_NOTA', 'Entrada por nota fiscal'
        ENTRADA_MANUAL = 'ENTRADA_MANUAL', 'Entrada manual'
        BAIXA_AUTOMATICA = 'BAIXA_AUTOMATICA', 'Baixa automática'
        SAIDA_MANUAL = 'SAIDA_MANUAL', 'Saída manual'
        PERDA_INSUMO = 'PERDA_INSUMO', 'Perda de insumo'
        AJUSTE = 'AJUSTE', 'Ajuste de inventário'
        ESTORNO = 'ESTORNO', 'Estorno'
        PLANTIO = 'PLANTIO', 'Plantio'
        COLHEITA = 'COLHEITA', 'Colheita'
        PERDA = 'PERDA', 'Perda na produção'
        CONVERSAO_VENDA = 'CONVERSAO_VENDA', 'Venda de produto'
        ALERTA = 'ALERTA', 'Alerta'
        IRRIGACAO = 'IRRIGACAO', 'Acionamento de irrigação'
        ALTERACAO_CADASTRO = 'ALTERACAO_CADASTRO', 'Alteração de cadastro'

    data_hora = models.DateTimeField(default=timezone.now, db_index=True)
    usuario = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
                                related_name='logs_auditoria')
    tipo = models.CharField(max_length=20, choices=Tipo.choices, db_index=True)
    entidade_tipo = models.CharField(max_length=60, db_index=True)
    entidade_id = models.PositiveBigIntegerField(null=True, blank=True)
    descricao = models.CharField(max_length=255)
    antes = models.JSONField(null=True, blank=True, encoder=DjangoJSONEncoder)
    depois = models.JSONField(null=True, blank=True, encoder=DjangoJSONEncoder)
    detalhes = models.JSONField(null=True, blank=True, encoder=DjangoJSONEncoder)

    class Meta:
        db_table = 'log_auditoria'
        ordering = ['-data_hora', '-id']
        indexes = [models.Index(fields=['entidade_tipo', 'entidade_id'])]

    def save(self, *args, **kwargs):
        if not self._state.adding:
            raise PermissionError('Log de auditoria não pode ser alterado.')
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise PermissionError('Log de auditoria não pode ser excluído.')

    def __str__(self):
        return f'{self.data_hora:%d/%m/%Y %H:%M} {self.get_tipo_display()}: {self.descricao}'
