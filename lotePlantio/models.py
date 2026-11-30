from django.db import models

from cultura.models import Cultura
from mesa.models import Mesa


class LotePlantio(models.Model):
    """Lote de produção (na tela: "Produção"): uma área de uma mesa plantada com uma cultura.

    Plantas, produção esperada e data prevista vêm do LoteService (lotePlantio/services.py) a partir da
    ficha técnica; o status muda só por ação: rotina diária (pronto), colheita ou perda.
    """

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
    # Na unidade de venda da cultura (kg ou unidade), pela ficha técnica: o "esperado" da colheita
    expectativa_producao = models.DecimalField(max_digits=12, decimal_places=3)
    unidade_producao = models.CharField(max_length=2, choices=Cultura.UnidadeBase.choices)
    status = models.CharField(max_length=2, choices=StatusPlantio.choices, default=StatusPlantio.ATIVO,
                              db_index=True)
    # Soma das perdas registradas durante o cultivo (PerdaProducao), na unidade da produção
    perda_acumulada = models.DecimalField(max_digits=12, decimal_places=3, default=0)
    observacoes = models.TextField(blank=True, default='')

    class Meta:
        db_table = 'lote_plantio'
        ordering = ['data_prevista_colheita', 'id']

    def __str__(self):
        return f'{self.codigo} - {self.cultura_id}'


class PerdaProducao(models.Model):
    """Perda parcial ou total durante o cultivo. Informada em kg ou em plantas; o service converte para a
    unidade da produção do lote e abate da produção esperada."""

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
    # Convertida para a unidade da produção do lote (kg ou unidade de venda)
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
    """Uma aplicação de manejo já baixada: garante que a rotina diária não baixe duas vezes."""
    lote = models.ForeignKey(LotePlantio, on_delete=models.CASCADE, related_name='manejos')
    item_padrao = models.ForeignKey('cultura.CulturaInsumoPadrao', on_delete=models.PROTECT, related_name='execucoes')
    data = models.DateField()
    executado_em = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = 'manejo_execucao'
        constraints = [models.UniqueConstraint(fields=['lote', 'item_padrao', 'data'], name='manejo_unico_por_dia')]


# Ocupando área da mesa (entra na conta de capacidade e nos limites dos alertas)
STATUS_EM_CULTIVO = [LotePlantio.StatusPlantio.ATIVO, LotePlantio.StatusPlantio.PRONTO]
STATUS_ENCERRADOS = [LotePlantio.StatusPlantio.COLHIDO, LotePlantio.StatusPlantio.PERDIDO]
