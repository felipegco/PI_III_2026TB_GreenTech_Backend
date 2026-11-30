from django.db import models
from django.utils import timezone
from funcionarios.models import Funcionario


class Insumo(models.Model):
    class TipoInsumo(models.TextChoices):
        FERTILIZANTE = 'FE', 'Fertilizante'
        DEFENSIVO = 'DF', 'Defensivo agrícola'
        SUBSTRATO = 'SB', 'Substrato'
        MUDA = 'MU', 'Muda ou semente'
        # Receita (ex.: solução nutritiva): não tem saldo próprio, usar a mistura baixa os componentes
        MISTURA = 'MI', 'Mistura (receita)'
        OUTRO = 'OU', 'Outro'

    nome = models.CharField(max_length=150)
    tipo = models.CharField(max_length=2, choices=TipoInsumo.choices, default=TipoInsumo.OUTRO)
    unidade = models.CharField(max_length=20)
    # Saldo: só o EstoqueService (insumo/services.py) altera, sempre junto de uma MovimentacaoInsumo
    quantidade_atual = models.DecimalField(max_digits=12, decimal_places=3, default=0)
    estoque_minimo = models.DecimalField(max_digits=12, decimal_places=3, default=0)
    validade = models.DateField(blank=True, null=True)
    fornecedor = models.CharField(max_length=150, blank=True, null=True)

    class Meta:
        db_table = 'insumo'

    def __str__(self):
        return self.nome

    @property
    def eh_mistura(self):
        return self.tipo == self.TipoInsumo.MISTURA


class InsumoComponente(models.Model):
    """Uma linha da receita: cada unidade da mistura leva `quantidade_por_unidade` do componente."""
    mistura = models.ForeignKey(Insumo, on_delete=models.CASCADE, related_name='componentes')
    componente = models.ForeignKey(Insumo, on_delete=models.PROTECT, related_name='usado_em_misturas')
    quantidade_por_unidade = models.DecimalField(max_digits=12, decimal_places=4)

    class Meta:
        db_table = 'insumo_componente'
        constraints = [models.UniqueConstraint(fields=['mistura', 'componente'], name='componente_unico_na_mistura')]

    def __str__(self):
        return f'{self.mistura}: {self.quantidade_por_unidade} {self.componente.unidade} de {self.componente}'


class MovimentacaoInsumo(models.Model):
    """Histórico imutável do saldo: nada se edita ou apaga, um engano se corrige com estorno."""

    class Tipo(models.TextChoices):
        ENTRADA_NOTA = 'ENTRADA_NOTA', 'Entrada por nota fiscal'
        ENTRADA_MANUAL = 'ENTRADA_MANUAL', 'Entrada manual'
        SAIDA_PLANTIO = 'SAIDA_PLANTIO', 'Baixa no plantio'
        SAIDA_MANUTENCAO = 'SAIDA_MANUTENCAO', 'Baixa de manejo'
        SAIDA_MANUAL = 'SAIDA_MANUAL', 'Saída manual'
        PERDA = 'PERDA', 'Perda'
        AJUSTE = 'AJUSTE', 'Ajuste de inventário'
        ESTORNO = 'ESTORNO', 'Estorno'

    insumo_id = models.ForeignKey(Insumo, on_delete=models.PROTECT, related_name='movimentacoes')
    funcionario_id = models.ForeignKey(Funcionario, on_delete=models.SET_NULL, null=True, blank=True)
    data_movimentacao = models.DateTimeField(default=timezone.now, db_index=True)
    tipo_movimentacao = models.CharField(max_length=20, choices=Tipo.choices)
    # Com sinal: entrada positiva, saída negativa; ajuste e estorno podem ser dos dois
    quantidade = models.DecimalField(max_digits=12, decimal_places=3)
    saldo_apos = models.DecimalField(max_digits=12, decimal_places=3, null=True, blank=True)
    # O que causou a movimentação (ex.: 'lote' 12, 'nota' 3)
    origem_tipo = models.CharField(max_length=30, blank=True, default='')
    origem_id = models.PositiveBigIntegerField(null=True, blank=True)
    estorno_de = models.OneToOneField('self', on_delete=models.RESTRICT, null=True, blank=True,
                                      related_name='estornada_por')
    motivo = models.TextField(blank=True, null=True)
    observacoes = models.TextField(blank=True, null=True)

    class Meta:
        db_table = 'movimentacao_insumo'
        ordering = ['-data_movimentacao', '-id']

    def save(self, *args, **kwargs):
        if not self._state.adding:
            raise PermissionError('Movimentação de estoque não pode ser alterada; faça um estorno.')
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise PermissionError('Movimentação de estoque não pode ser excluída; faça um estorno.')

    def __str__(self):
        return f'{self.get_tipo_movimentacao_display()} {self.quantidade:+} {self.insumo_id}'


class PrevisaoEstoque(models.Model):
    """Última previsão de fim de estoque de um insumo (RF09). Recalculada quando o insumo se movimenta."""

    class Modelo(models.TextChoices):
        PROPHET = 'prophet', 'Prophet'
        MEDIA_MOVEL = 'media_movel', 'Média móvel'
        SEM_CONSUMO = 'sem_consumo', 'Sem consumo registrado'

    insumo = models.OneToOneField(Insumo, on_delete=models.CASCADE, related_name='previsao')
    modelo = models.CharField(max_length=15, choices=Modelo.choices)
    saldo_considerado = models.FloatField()
    consumo_medio_diario = models.FloatField(default=0.0)
    dias_restantes = models.IntegerField(blank=True, null=True)
    data_esgotamento = models.DateField(blank=True, null=True)
    dias_ate_minimo = models.IntegerField(blank=True, null=True)
    data_estoque_minimo = models.DateField(blank=True, null=True)
    percentual_restante = models.FloatField(default=0.0)
    dias_historico = models.IntegerField(default=0)
    observacao = models.CharField(max_length=255, blank=True, default='')
    ultima_movimentacao_id = models.IntegerField(blank=True, null=True)
    gerada_em = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = 'previsao_estoque'

    def __str__(self):
        return f'{self.insumo} esgota em {self.data_esgotamento or "?"} ({self.modelo})'
