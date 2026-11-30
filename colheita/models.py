from django.db import models
from django.utils import timezone

from funcionarios.models import Funcionario
from lotePlantio.models import LotePlantio


class Colheita(models.Model):
    """O que saiu do lote. O operador informa só o total colhido, na unidade de venda da cultura
    (kg ou unidade); a perda é calculada: esperado pela ficha técnica menos o colhido."""
    lote_id = models.ForeignKey(LotePlantio, on_delete=models.PROTECT)
    funcionario_id = models.ForeignKey(Funcionario, on_delete=models.SET_NULL, null=True, blank=True)
    data_colheita = models.DateField(default=timezone.localdate)
    quantidade_colhida = models.DecimalField(max_digits=12, decimal_places=3)
    quantidade_perda = models.DecimalField(max_digits=12, decimal_places=3, default=0)
    observacao = models.TextField(blank=True, default='')

    class Meta:
        db_table = 'colheita'
        ordering = ['-data_colheita', '-id']

    def __str__(self):
        return f'Colheita de {self.quantidade_colhida} do {self.lote_id}'
