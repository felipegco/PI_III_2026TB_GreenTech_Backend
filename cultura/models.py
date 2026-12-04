from decimal import Decimal

from django.core.exceptions import ValidationError
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models

POSITIVO = MinValueValidator(Decimal('0.01'))


class Cultura(models.Model):
    class Categoria(models.TextChoices):
        FOLHOSA = 'folhosa', 'Folhosa'
        FRUTIFERA = 'frutifera', 'Frutífera'
        ERVA = 'erva', 'Erva'
        HORTALICA_FRUTO = 'hortalica_fruto', 'Hortaliça de fruto'
        OUTRA = 'outra', 'Outra'

    class UnidadeBase(models.TextChoices):
        KG = 'KG', 'Quilo'
        UN = 'UN', 'Unidade'

    nome_cultura = models.CharField(max_length=100, unique=True)
    categoria = models.CharField(max_length=20, choices=Categoria.choices, default=Categoria.OUTRA)
    descricao = models.TextField(blank=True, null=True)
    tempo_medio_colheita = models.PositiveIntegerField(validators=[MinValueValidator(1)])
    temperatura_minima = models.DecimalField(max_digits=5, decimal_places=2)
    temperatura_maxima = models.DecimalField(max_digits=5, decimal_places=2)
    umidade_minima = models.DecimalField(max_digits=5, decimal_places=2,
                                         validators=[MinValueValidator(0), MaxValueValidator(100)])
    umidade_maxima = models.DecimalField(max_digits=5, decimal_places=2,
                                         validators=[MinValueValidator(0), MaxValueValidator(100)])
    umidade_solo_minima = models.DecimalField(max_digits=5, decimal_places=2, default=Decimal('40'),
                                              validators=[MinValueValidator(0), MaxValueValidator(100)])
    umidade_solo_maxima = models.DecimalField(max_digits=5, decimal_places=2, default=Decimal('65'),
                                              validators=[MinValueValidator(0), MaxValueValidator(100)])
    espacamento_entre_plantas_cm = models.DecimalField(max_digits=6, decimal_places=2, validators=[POSITIVO])
    espacamento_entre_linhas_cm = models.DecimalField(max_digits=6, decimal_places=2, validators=[POSITIVO])
    produtividade_media_kg_m2 = models.DecimalField(max_digits=8, decimal_places=3, validators=[POSITIVO])
    fator_perda_padrao_pct = models.DecimalField(max_digits=5, decimal_places=2, default=Decimal('10'),
                                                 validators=[MinValueValidator(0), MaxValueValidator(100)])
    unidade_base = models.CharField(max_length=2, choices=UnidadeBase.choices, default=UnidadeBase.KG)
    observacoes = models.TextField(blank=True, null=True)

    class Meta:
        db_table = 'cultura'
        ordering = ['nome_cultura']

    def __str__(self):
        return self.nome_cultura

    def clean(self):
        erros = {}
        if None not in (self.temperatura_minima, self.temperatura_maxima) and \
                self.temperatura_minima >= self.temperatura_maxima:
            erros['temperatura_minima'] = 'A temperatura mínima deve ser menor que a máxima.'
        if None not in (self.umidade_minima, self.umidade_maxima) and self.umidade_minima >= self.umidade_maxima:
            erros['umidade_minima'] = 'A umidade mínima deve ser menor que a máxima.'
        if None not in (self.umidade_solo_minima, self.umidade_solo_maxima) and \
                self.umidade_solo_maxima - self.umidade_solo_minima < 5:
            erros['umidade_solo_minima'] = 'A faixa de umidade do solo precisa de pelo menos 5 pontos entre a mínima e a máxima.'
        if erros:
            raise ValidationError(erros)

    @property
    def plantas_por_m2(self) -> Decimal:
        area_planta = self.espacamento_entre_plantas_cm * self.espacamento_entre_linhas_cm / Decimal(10000)
        return (Decimal(1) / area_planta).quantize(Decimal('0.01'))


class CulturaInsumoPadrao(models.Model):
    class Fase(models.TextChoices):
        PLANTIO = 'PLANTIO', 'Plantio'
        MANUTENCAO = 'MANUTENCAO', 'Manejo periódico'

    cultura = models.ForeignKey(Cultura, on_delete=models.CASCADE, related_name='insumos_padrao')
    insumo = models.ForeignKey('insumo.Insumo', on_delete=models.PROTECT, related_name='usos_em_culturas')
    quantidade_por_m2 = models.DecimalField(max_digits=10, decimal_places=4,
                                            validators=[MinValueValidator(Decimal('0.0001'))])
    fase = models.CharField(max_length=10, choices=Fase.choices)
    periodicidade_dias = models.PositiveIntegerField(null=True, blank=True, validators=[MinValueValidator(1)])
    ativo = models.BooleanField(default=True)

    class Meta:
        db_table = 'cultura_insumo_padrao'
        ordering = ['-fase', 'id']
        constraints = [
            models.UniqueConstraint(fields=['cultura', 'insumo', 'fase'], name='insumo_unico_por_fase_da_cultura'),
        ]

    def __str__(self):
        return f'{self.cultura}: {self.quantidade_por_m2} {self.insumo.unidade}/m² de {self.insumo} ({self.fase})'

    def clean(self):
        if self.fase == self.Fase.MANUTENCAO and not self.periodicidade_dias:
            raise ValidationError({'periodicidade_dias': 'Informe de quantos em quantos dias o manejo se repete.'})
        if self.fase == self.Fase.PLANTIO and self.periodicidade_dias:
            raise ValidationError({'periodicidade_dias': 'Insumo do plantio é aplicado uma vez só, sem periodicidade.'})


class UnidadeVenda(models.Model):
    cultura = models.ForeignKey(Cultura, on_delete=models.CASCADE, related_name='unidades_venda')
    nome = models.CharField(max_length=60)
    quantidade_base = models.DecimalField(max_digits=10, decimal_places=3, validators=[MinValueValidator(Decimal('0.001'))])
    padrao = models.BooleanField(default=False)
    ativa = models.BooleanField(default=True)

    class Meta:
        db_table = 'unidade_venda'
        ordering = ['-padrao', 'quantidade_base']
        constraints = [
            models.UniqueConstraint(fields=['cultura', 'nome'], name='unidade_venda_unica_na_cultura'),
            models.UniqueConstraint(fields=['cultura'], condition=models.Q(padrao=True),
                                    name='uma_unidade_venda_padrao_por_cultura'),
        ]

    def __str__(self):
        return f'{self.nome} ({self.quantidade_base} {self.cultura.get_unidade_base_display().lower()})'
