from django.db import models

from cultura.models import Cultura
from mesa.models import Mesa


class LotePlantio(models.Model):
    class StatusPlantio(models.TextChoices):
        ATIVO = 'AT', 'Em cultivo'
        PRONTO = 'PR', 'Pronto para colher'
        COLHIDO = 'CO', 'Colhido'
        PERDIDO = 'PE', 'Perdido'

    codigo = models.CharField(max_length=20, unique=True)
    cultura_id = models.ForeignKey(Cultura, on_delete=models.PROTECT, related_name='lotes_plantio')
    mesa_id = models.ForeignKey(Mesa, on_delete=models.PROTECT, related_name='lotes_plantio')
    area_m2 = models.DecimalField(max_digits=8, decimal_places=2)
    data_plantio = models.DateField(db_index=True)
    data_prevista_colheita = models.DateField(db_index=True)
    quantidade_plantas_estimada = models.PositiveIntegerField()
    expectativa_producao = models.DecimalField(max_digits=12, decimal_places=3)
    unidade_producao = models.CharField(max_length=2, choices=Cultura.UnidadeBase.choices)
    status = models.CharField(max_length=2, choices=StatusPlantio.choices, default=StatusPlantio.ATIVO,
                              db_index=True)
    perda_acumulada = models.DecimalField(max_digits=12, decimal_places=3, default=0)
    observacoes = models.TextField(blank=True, default='')

    class Meta:
        db_table = 'lote_plantio'
        ordering = ['data_prevista_colheita', 'id']

    def __str__(self):
        return f'{self.codigo} - {self.cultura_id}'


class PerdaProducao(models.Model):
    class Motivo(models.TextChoices):
        PRAGA = 'PRAGA', 'Praga'
        DOENCA = 'DOENCA', 'Doença'
        CLIMA = 'CLIMA', 'Clima'
        MANUSEIO = 'MANUSEIO', 'Manuseio'
        IRRIGACAO = 'IRRIGACAO', 'Irrigação'
        OUTRO = 'OUTRO', 'Outro'

    class Unidade(models.TextChoices):
        KG = 'KG', 'kg'
        PLANTAS = 'UN', 'plantas'

    lote = models.ForeignKey(LotePlantio, on_delete=models.PROTECT, related_name='perdas')
    quantidade = models.DecimalField(max_digits=12, decimal_places=3)
    unidade = models.CharField(max_length=2, choices=Unidade.choices)
    quantidade_base = models.DecimalField(max_digits=12, decimal_places=3)
    motivo = models.CharField(max_length=10, choices=Motivo.choices, db_index=True)
    descricao = models.TextField(blank=True, default='')
    data = models.DateField(db_index=True)
    funcionario = models.ForeignKey('funcionarios.Funcionario', on_delete=models.SET_NULL, null=True, blank=True)
    registrada_em = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = 'perda_producao'
        ordering = ['-data', '-id']


class ManejoExecucao(models.Model):
    class Status(models.TextChoices):
        APLICADO = 'APLICADO', 'Aplicado'
        PULADO = 'PULADO', 'Pulado'

    lote = models.ForeignKey(LotePlantio, on_delete=models.CASCADE, related_name='manejos')
    item_padrao = models.ForeignKey('cultura.CulturaInsumoPadrao', on_delete=models.PROTECT, related_name='execucoes',
                                    null=True, blank=True)
    data = models.DateField()
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.APLICADO)
    insumo = models.ForeignKey('insumo.Insumo', on_delete=models.PROTECT, related_name='aplicacoes',
                               null=True, blank=True)
    quantidade = models.DecimalField(max_digits=12, decimal_places=3, null=True, blank=True)
    aplicado_em = models.DateField(null=True, blank=True)
    funcionario = models.ForeignKey('funcionarios.Funcionario', on_delete=models.SET_NULL, null=True, blank=True)
    observacao = models.TextField(blank=True, default='')
    executado_em = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = 'manejo_execucao'
        ordering = ['-data', '-id']
        constraints = [models.UniqueConstraint(fields=['lote', 'item_padrao', 'data'],
                                               condition=models.Q(item_padrao__isnull=False),
                                               name='manejo_unico_por_dia')]


STATUS_EM_CULTIVO = [LotePlantio.StatusPlantio.ATIVO, LotePlantio.StatusPlantio.PRONTO]
STATUS_ENCERRADOS = [LotePlantio.StatusPlantio.COLHIDO, LotePlantio.StatusPlantio.PERDIDO]


def status_atual(lote, hoje):
    if lote.status == LotePlantio.StatusPlantio.ATIVO and lote.data_prevista_colheita <= hoje:
        return LotePlantio.StatusPlantio.PRONTO
    return lote.status
