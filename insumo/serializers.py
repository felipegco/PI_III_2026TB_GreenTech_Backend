from decimal import Decimal

from rest_framework import serializers
from .models import Insumo, MovimentacaoInsumo, PrevisaoEstoque


class InsumoSerializer(serializers.ModelSerializer):
    """O saldo é só leitura: muda pelas movimentações. `saldo_inicial` lança a primeira entrada no cadastro."""
    quantidade_atual = serializers.DecimalField(max_digits=12, decimal_places=3, read_only=True)
    abaixo_do_minimo = serializers.SerializerMethodField()
    tipo_nome = serializers.CharField(source='get_tipo_display', read_only=True)
    saldo_inicial = serializers.DecimalField(max_digits=12, decimal_places=3, min_value=Decimal(0), write_only=True,
                                             required=False)

    class Meta:
        model = Insumo
        fields = ['id', 'nome', 'tipo', 'tipo_nome', 'unidade', 'quantidade_atual', 'estoque_minimo',
                  'abaixo_do_minimo', 'validade', 'fornecedor', 'saldo_inicial']

    def get_abaixo_do_minimo(self, insumo):
        return insumo.quantidade_atual <= insumo.estoque_minimo


# Rótulos que o front antigo envia
TIPOS_LEGADOS = {
    'entrada': MovimentacaoInsumo.Tipo.ENTRADA_MANUAL,
    'saída': MovimentacaoInsumo.Tipo.SAIDA_MANUAL,
    'saida': MovimentacaoInsumo.Tipo.SAIDA_MANUAL,
    'perda': MovimentacaoInsumo.Tipo.PERDA,
    'ajuste': MovimentacaoInsumo.Tipo.AJUSTE,
}
# Tipos que alguém lança à mão; os demais nascem de plantio, manejo, nota ou estorno
TIPOS_MANUAIS = (MovimentacaoInsumo.Tipo.ENTRADA_MANUAL, MovimentacaoInsumo.Tipo.SAIDA_MANUAL,
                 MovimentacaoInsumo.Tipo.PERDA, MovimentacaoInsumo.Tipo.AJUSTE)


class TipoMovimentacaoField(serializers.ChoiceField):
    def to_internal_value(self, data):
        return super().to_internal_value(TIPOS_LEGADOS.get(str(data).strip().lower(), data))


class MovimentacaoInsumoSerializer(serializers.ModelSerializer):
    """Leitura do histórico e entrada do lançamento manual. Quantidade positiva; no ajuste, com sinal."""
    tipo_movimentacao = TipoMovimentacaoField(choices=[(t, t.label) for t in TIPOS_MANUAIS])
    tipo_nome = serializers.CharField(source='get_tipo_movimentacao_display', read_only=True)
    insumo_nome = serializers.CharField(source='insumo_id.nome', read_only=True)
    unidade = serializers.CharField(source='insumo_id.unidade', read_only=True)
    funcionario_nome = serializers.CharField(source='funcionario_id.nome_completo', read_only=True, default=None)
    estornada = serializers.SerializerMethodField()

    class Meta:
        model = MovimentacaoInsumo
        fields = ['id', 'insumo_id', 'insumo_nome', 'unidade', 'funcionario_id', 'funcionario_nome',
                  'data_movimentacao', 'tipo_movimentacao', 'tipo_nome', 'quantidade', 'saldo_apos',
                  'origem_tipo', 'origem_id', 'estorno_de', 'estornada', 'motivo', 'observacoes']
        read_only_fields = ['funcionario_id', 'data_movimentacao', 'saldo_apos', 'origem_tipo', 'origem_id',
                            'estorno_de']

    def get_estornada(self, movimento):
        return hasattr(movimento, 'estornada_por')

class PrevisaoEstoqueSerializer(serializers.ModelSerializer):
    """Formato do PrevisaoEstoqueWidget: id e dados do insumo, dias restantes, percentual e data estimada."""
    id = serializers.IntegerField(source='insumo.id', read_only=True)
    nome = serializers.CharField(source='insumo.nome', read_only=True)
    categoria = serializers.CharField(source='insumo.get_tipo_display', read_only=True)
    unidade = serializers.CharField(source='insumo.unidade', read_only=True)
    quantidadeAtual = serializers.FloatField(source='insumo.quantidade_atual', read_only=True)
    estoqueMinimo = serializers.FloatField(source='insumo.estoque_minimo', read_only=True)
    diasRestantes = serializers.IntegerField(source='dias_restantes', read_only=True)
    dataEstimada = serializers.DateField(source='data_esgotamento', read_only=True)
    diasAteMinimo = serializers.IntegerField(source='dias_ate_minimo', read_only=True)
    estoqueMinimoEm = serializers.DateField(source='data_estoque_minimo', read_only=True)
    percentualRestante = serializers.FloatField(source='percentual_restante', read_only=True)
    consumoMedioDiario = serializers.FloatField(source='consumo_medio_diario', read_only=True)
    modeloNome = serializers.CharField(source='get_modelo_display', read_only=True)
    diasHistorico = serializers.IntegerField(source='dias_historico', read_only=True)
    geradaEm = serializers.DateTimeField(source='gerada_em', read_only=True)

    class Meta:
        model = PrevisaoEstoque
        fields = [
            'id', 'nome', 'categoria', 'unidade', 'quantidadeAtual', 'estoqueMinimo', 'diasRestantes',
            'dataEstimada', 'diasAteMinimo', 'estoqueMinimoEm', 'percentualRestante', 'consumoMedioDiario',
            'modelo', 'modeloNome', 'diasHistorico', 'observacao', 'geradaEm',
        ]
