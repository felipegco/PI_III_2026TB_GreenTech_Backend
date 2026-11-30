from rest_framework import serializers

from .models import Colheita


class ColheitaSerializer(serializers.ModelSerializer):
    """Entrada: lote_id, quantidade_colhida (total, na unidade da cultura), data_colheita e observação.
    A perda é calculada pelo sistema."""
    lote_codigo = serializers.CharField(source='lote_id.codigo', read_only=True)
    cultura_nome = serializers.CharField(source='lote_id.cultura_id.nome_cultura', read_only=True)
    mesa = serializers.CharField(source='lote_id.mesa_id.identificacao', read_only=True)
    unidade = serializers.CharField(source='lote_id.unidade_producao', read_only=True)
    quantidade_esperada = serializers.DecimalField(source='lote_id.expectativa_producao', max_digits=12,
                                                   decimal_places=3, read_only=True)
    funcionario_nome = serializers.CharField(source='funcionario_id.nome_completo', read_only=True, default=None)
    data_colheita = serializers.DateField(required=False)

    class Meta:
        model = Colheita
        fields = ['id', 'lote_id', 'lote_codigo', 'cultura_nome', 'mesa', 'unidade', 'data_colheita',
                  'quantidade_esperada', 'quantidade_colhida', 'quantidade_perda', 'observacao',
                  'funcionario_id', 'funcionario_nome']
        read_only_fields = ['quantidade_perda', 'funcionario_id']
