from decimal import Decimal

from rest_framework import serializers
from .models import Insumo, InsumoComponente, MovimentacaoInsumo, PrevisaoEstoque


class InsumoComponenteSerializer(serializers.ModelSerializer):
    componente_nome = serializers.CharField(source='componente.nome', read_only=True)
    unidade = serializers.CharField(source='componente.unidade', read_only=True)
    quantidade_por_unidade = serializers.DecimalField(max_digits=12, decimal_places=4,
                                                      min_value=Decimal('0.0001'))

    class Meta:
        model = InsumoComponente
        fields = ['componente', 'componente_nome', 'unidade', 'quantidade_por_unidade']


class InsumoSerializer(serializers.ModelSerializer):
    """O saldo é só leitura: muda pelas movimentações. `saldo_inicial` lança a primeira entrada no cadastro.
    Mistura (tipo MI) traz a receita em `componentes` e é gravada inteira junto com o insumo."""
    quantidade_atual = serializers.DecimalField(max_digits=12, decimal_places=3, read_only=True)
    abaixo_do_minimo = serializers.SerializerMethodField()
    tipo_nome = serializers.CharField(source='get_tipo_display', read_only=True)
    saldo_inicial = serializers.DecimalField(max_digits=12, decimal_places=3, min_value=Decimal(0), write_only=True,
                                             required=False)
    componentes = InsumoComponenteSerializer(many=True, required=False)

    class Meta:
        model = Insumo
        fields = ['id', 'nome', 'tipo', 'tipo_nome', 'unidade', 'quantidade_atual', 'estoque_minimo',
                  'abaixo_do_minimo', 'validade', 'fornecedor', 'saldo_inicial', 'componentes']

    def get_abaixo_do_minimo(self, insumo):
        return not insumo.eh_mistura and insumo.quantidade_atual <= insumo.estoque_minimo

    def validate(self, attrs):
        attrs = super().validate(attrs)
        tipo = attrs.get('tipo', getattr(self.instance, 'tipo', None))
        componentes = attrs.get('componentes')
        if tipo == Insumo.TipoInsumo.MISTURA:
            if componentes is None and self.instance is None or componentes == []:
                raise serializers.ValidationError({'componentes': 'Informe os componentes da mistura.'})
            if attrs.get('saldo_inicial'):
                raise serializers.ValidationError({'saldo_inicial': 'Mistura não tem saldo próprio.'})
            ids = [c['componente'].pk for c in componentes or []]
            if len(ids) != len(set(ids)):
                raise serializers.ValidationError({'componentes': 'Um componente aparece mais de uma vez.'})
            for linha in componentes or []:
                if linha['componente'].eh_mistura or (self.instance and linha['componente'].pk == self.instance.pk):
                    raise serializers.ValidationError(
                        {'componentes': f'"{linha["componente"]}" é uma mistura; use insumos simples na receita.'})
        elif componentes:
            raise serializers.ValidationError({'componentes': 'Só misturas (tipo MI) têm componentes.'})
        elif self.instance is not None and self.instance.eh_mistura and tipo != Insumo.TipoInsumo.MISTURA:
            raise serializers.ValidationError({'tipo': 'Uma mistura não vira insumo simples; cadastre um novo.'})
        return attrs

    def _gravar_receita(self, insumo, componentes):
        if componentes is None:
            return
        insumo.componentes.all().delete()
        InsumoComponente.objects.bulk_create(InsumoComponente(mistura=insumo, **linha) for linha in componentes)

    def create(self, validated_data):
        componentes = validated_data.pop('componentes', None)
        insumo = super().create(validated_data)
        self._gravar_receita(insumo, componentes)
        return insumo

    def update(self, instance, validated_data):
        componentes = validated_data.pop('componentes', None)
        insumo = super().update(instance, validated_data)
        self._gravar_receita(insumo, componentes)
        return insumo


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
