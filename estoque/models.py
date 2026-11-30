from django.db import models
from django.utils import timezone

from funcionarios.models import Funcionario
from lotePlantio.models import LotePlantio


class Estoque(models.Model):
    lote_id = models.ForeignKey(LotePlantio, on_delete=models.CASCADE)
    funcionario_id = models.ForeignKey(Funcionario, on_delete=models.CASCADE)
    data_movimentacao = models.DateTimeField(auto_now_add=True)

    MOVIMENTACAO_CHOICES = [
        ('Entrada', 'Entrada'),
        ('Saída', 'Saída'),
        ('Perda', 'Perda'),
        ('Ajuste', 'Ajuste')
    ]
    tipo_movimentacao = models.CharField(max_length=15, choices=MOVIMENTACAO_CHOICES)

    quantidade = models.FloatField()
    unidade = models.CharField(max_length=20)
    motivo = models.TextField(blank=True, null=True)
    observacoes = models.TextField(blank=True, null=True)

    class Meta:
        db_table = 'estoque'

    def __str__(self):
        return f"Movimentação Lote {self.lote.id} - {self.tipo_movimentacao}"

class NotaFiscalImportada(models.Model):
    """Nota já lançada no estoque pela importação; impede importar a mesma nota duas vezes."""

    class Origem(models.TextChoices):
        XML = 'xml', 'XML da NF-e'
        DANFE = 'danfe', 'PDF (DANFE)'
        TEXTO = 'texto', 'PDF (leitura aproximada)'
        MANUAL = 'manual', 'Digitada'

    chave_acesso = models.CharField(max_length=44, unique=True, null=True, blank=True)
    numero = models.CharField(max_length=20, blank=True)
    serie = models.CharField(max_length=5, blank=True)
    cnpj_fornecedor = models.CharField(max_length=14, blank=True)
    fornecedor = models.CharField(max_length=150, blank=True)
    data_emissao = models.DateField(null=True, blank=True)
    valor_total = models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True)
    origem = models.CharField(max_length=10, choices=Origem.choices, default=Origem.MANUAL)
    funcionario = models.ForeignKey(Funcionario, on_delete=models.SET_NULL, null=True, blank=True)
    importada_em = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = 'nota_fiscal_importada'
        ordering = ['-importada_em']

    def __str__(self):
        return f"NF {self.numero or '?'} - {self.fornecedor or self.cnpj_fornecedor}"

    @classmethod
    def ja_importada(cls, chave=None, cnpj=None, numero=None, serie=None):
        """Pela chave de acesso; sem ela, pelo CNPJ do fornecedor + série + número."""
        chave = ''.join(c for c in str(chave or '') if c.isdigit())
        if len(chave) == 44:
            return cls.objects.filter(chave_acesso=chave).select_related('funcionario').first()
        cnpj = ''.join(c for c in str(cnpj or '') if c.isdigit())
        numero = str(numero or '').lstrip('0')
        if cnpj and numero:
            return cls.objects.filter(
                cnpj_fornecedor=cnpj, numero=numero, serie=str(serie or '').lstrip('0') or '0',
            ).select_related('funcionario').first()
        return None

    def mensagem_duplicada(self):
        quem = f" por {self.funcionario.nome_completo}" if self.funcionario else ""
        return (f"A nota {self.numero or ''} de {self.fornecedor or self.cnpj_fornecedor} já foi importada "
                f"em {self.importada_em:%d/%m/%Y}{quem}. Nada foi lançado de novo.").replace("nota  de", "nota de")


class ProdutoEstoque(models.Model):
    """Saldo do produto colhido de uma cultura numa embalagem (unidade_venda) ou a granel (sem embalagem,
    na unidade base da cultura). Só o ProdutoEstoqueService (estoque/services.py) altera o saldo."""
    cultura = models.ForeignKey('cultura.Cultura', on_delete=models.PROTECT, related_name='produtos_estoque')
    unidade_venda = models.ForeignKey('cultura.UnidadeVenda', on_delete=models.PROTECT, null=True, blank=True)
    saldo = models.DecimalField(max_digits=12, decimal_places=3, default=0)

    class Meta:
        db_table = 'produto_estoque'
        constraints = [
            models.UniqueConstraint(fields=['cultura', 'unidade_venda'], name='produto_unico_por_embalagem'),
            models.UniqueConstraint(fields=['cultura'], condition=models.Q(unidade_venda__isnull=True),
                                    name='produto_a_granel_unico'),
        ]

    def __str__(self):
        return f'{self.cultura} - {self.unidade_venda or "a granel"}'


class MovimentoProduto(models.Model):
    """Histórico imutável do produto colhido: entra na colheita, sai na venda ou na perda pós-colheita."""

    class Tipo(models.TextChoices):
        ENTRADA_COLHEITA = 'ENTRADA_COLHEITA', 'Entrada da colheita'
        SAIDA_VENDA = 'SAIDA_VENDA', 'Venda'
        SAIDA_PERDA = 'SAIDA_PERDA', 'Perda pós-colheita'
        ESTORNO = 'ESTORNO', 'Estorno'

    produto = models.ForeignKey(ProdutoEstoque, on_delete=models.PROTECT, related_name='movimentos')
    tipo = models.CharField(max_length=20, choices=Tipo.choices)
    quantidade = models.DecimalField(max_digits=12, decimal_places=3)  # com sinal
    saldo_apos = models.DecimalField(max_digits=12, decimal_places=3)
    colheita = models.ForeignKey('colheita.Colheita', on_delete=models.PROTECT, null=True, blank=True,
                                 related_name='movimentos_produto')
    estorno_de = models.OneToOneField('self', on_delete=models.RESTRICT, null=True, blank=True,
                                      related_name='estornado_por')
    justificativa = models.TextField(blank=True, default='')
    funcionario = models.ForeignKey(Funcionario, on_delete=models.SET_NULL, null=True, blank=True)
    data_hora = models.DateTimeField(default=timezone.now, db_index=True)

    class Meta:
        db_table = 'movimento_produto'
        ordering = ['-data_hora', '-id']

    def save(self, *args, **kwargs):
        if not self._state.adding:
            raise PermissionError('Movimento de produto não pode ser alterado; faça um estorno.')
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise PermissionError('Movimento de produto não pode ser excluído; faça um estorno.')
