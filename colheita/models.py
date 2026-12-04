from django.db import models
from django.utils import timezone

from funcionarios.models import Funcionario
from lotePlantio.models import LotePlantio


class OrdemColheita(models.Model):
    class Status(models.TextChoices):
        PENDENTE = 'PENDENTE', 'Pendente'
        REALIZADA = 'REALIZADA', 'Realizada'
        CANCELADA = 'CANCELADA', 'Cancelada'

    lote = models.ForeignKey(LotePlantio, on_delete=models.PROTECT, related_name='ordens_colheita')
    data_prevista = models.DateField(db_index=True)
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.PENDENTE, db_index=True)
    criada_em = models.DateTimeField(default=timezone.now)
    encerrada_em = models.DateTimeField(null=True, blank=True)
    esperado = models.DecimalField(max_digits=12, decimal_places=3, null=True, blank=True)
    colhido = models.DecimalField(max_digits=12, decimal_places=3, null=True, blank=True)
    perda = models.DecimalField(max_digits=12, decimal_places=3, null=True, blank=True)
    perda_pct = models.DecimalField(max_digits=6, decimal_places=2, null=True, blank=True)
    observacao = models.TextField(blank=True, default='')

    class Meta:
        db_table = 'ordem_colheita'
        ordering = ['data_prevista', 'id']
        constraints = [
            models.UniqueConstraint(fields=['lote'], condition=models.Q(status='PENDENTE'),
                                    name='uma_ordem_pendente_por_lote'),
        ]

    def __str__(self):
        return f'Ordem de colheita do {self.lote} ({self.get_status_display()})'


class Colheita(models.Model):
    ordem = models.ForeignKey(OrdemColheita, on_delete=models.PROTECT, related_name='colheitas', null=True)
    lote_id = models.ForeignKey(LotePlantio, on_delete=models.PROTECT)
    funcionario_id = models.ForeignKey(Funcionario, on_delete=models.SET_NULL, null=True, blank=True)
    data_colheita = models.DateField(default=timezone.localdate)
    quantidade_colhida = models.DecimalField(max_digits=12, decimal_places=3)
    unidade_venda = models.ForeignKey('cultura.UnidadeVenda', on_delete=models.PROTECT, null=True, blank=True)
    quantidade_unidades = models.DecimalField(max_digits=12, decimal_places=3, null=True, blank=True)
    quantidade_perda = models.DecimalField(max_digits=12, decimal_places=3, default=0)
    observacao = models.TextField(blank=True, default='')

    class Meta:
        db_table = 'colheita'
        ordering = ['-data_colheita', '-id']

    def __str__(self):
        return f'Colheita de {self.quantidade_colhida} do {self.lote_id}'
