from rest_framework import serializers

from cultura.models import UnidadeVenda
from lotePlantio.models import LotePlantio
from .models import Colheita, OrdemColheita


class ColheitaSerializer(serializers.ModelSerializer):
    lote_codigo = serializers.CharField(source='lote_id.codigo', read_only=True)
    cultura_nome = serializers.CharField(source='lote_id.cultura_id.nome_cultura', read_only=True)
    mesa = serializers.CharField(source='lote_id.mesa_id.identificacao', read_only=True)
    unidade = serializers.CharField(source='lote_id.unidade_producao', read_only=True)
    unidade_venda_nome = serializers.CharField(source='unidade_venda.nome', read_only=True, default=None)
    funcionario_nome = serializers.CharField(source='funcionario_id.nome_completo', read_only=True, default=None)

    class Meta:
        model = Colheita
        fields = ['id', 'ordem', 'lote_id', 'lote_codigo', 'cultura_nome', 'mesa', 'unidade', 'data_colheita',
                  'quantidade_colhida', 'unidade_venda', 'unidade_venda_nome', 'quantidade_unidades', 'observacao',
                  'funcionario_id', 'funcionario_nome']
        read_only_fields = fields


class RegistrarColheitaSerializer(serializers.Serializer):
    """Informe a ordem (ou o lote: a ordem aberta é usada ou criada) e o colhido: o total na unidade da
    cultura, ou a embalagem e quantas saíram. `encerrar` fecha a ordem nesta mesma colheita."""
    ordem = serializers.PrimaryKeyRelatedField(queryset=OrdemColheita.objects.all(), required=False)
    lote_id = serializers.PrimaryKeyRelatedField(queryset=LotePlantio.objects.all(), required=False)
    quantidade_colhida = serializers.DecimalField(max_digits=12, decimal_places=3, required=False)
    unidade_venda = serializers.PrimaryKeyRelatedField(queryset=UnidadeVenda.objects.all(), required=False,
                                                       allow_null=True)
    quantidade_unidades = serializers.DecimalField(max_digits=12, decimal_places=3, required=False)
    data_colheita = serializers.DateField(required=False)
    observacao = serializers.CharField(required=False, allow_blank=True, default='')
    encerrar = serializers.BooleanField(default=False)

    def validate(self, attrs):
        if not attrs.get('ordem') and not attrs.get('lote_id'):
            raise serializers.ValidationError('Informe a ordem de colheita ou o lote.')
        if attrs.get('quantidade_colhida') is None and attrs.get('quantidade_unidades') is None:
            raise serializers.ValidationError('Informe quanto foi colhido.')
        return attrs


class OrdemColheitaSerializer(serializers.ModelSerializer):
    lote_codigo = serializers.CharField(source='lote.codigo', read_only=True)
    cultura_id = serializers.IntegerField(source='lote.cultura_id_id', read_only=True)
    cultura_nome = serializers.CharField(source='lote.cultura_id.nome_cultura', read_only=True)
    categoria = serializers.CharField(source='lote.cultura_id.categoria', read_only=True)
    mesa = serializers.CharField(source='lote.mesa_id.identificacao', read_only=True)
    estufa_nome = serializers.CharField(source='lote.mesa_id.estufa.nome_setor', read_only=True, default=None)
    unidade = serializers.CharField(source='lote.unidade_producao', read_only=True)
    lote_status = serializers.CharField(source='lote.status', read_only=True)
    esperado_lote = serializers.DecimalField(source='lote.expectativa_producao', max_digits=12, decimal_places=3,
                                             read_only=True)
    perda_no_cultivo = serializers.DecimalField(source='lote.perda_acumulada', max_digits=12, decimal_places=3,
                                                read_only=True)
    fator_perda_padrao_pct = serializers.DecimalField(source='lote.cultura_id.fator_perda_padrao_pct',
                                                      max_digits=5, decimal_places=2, read_only=True)
    status_nome = serializers.CharField(source='get_status_display', read_only=True)
    colhido_ate_agora = serializers.SerializerMethodField()
    colheitas = ColheitaSerializer(many=True, read_only=True)

    class Meta:
        model = OrdemColheita
        fields = ['id', 'lote', 'lote_codigo', 'cultura_id', 'cultura_nome', 'categoria', 'mesa', 'estufa_nome',
                  'unidade', 'lote_status', 'data_prevista', 'status', 'status_nome', 'criada_em', 'encerrada_em',
                  'esperado_lote', 'perda_no_cultivo', 'fator_perda_padrao_pct', 'colhido_ate_agora', 'esperado',
                  'colhido', 'perda', 'perda_pct', 'observacao', 'colheitas']
        read_only_fields = [c for c in fields if c not in ('lote', 'data_prevista')]

    def get_colhido_ate_agora(self, ordem):
        return sum((c.quantidade_colhida for c in ordem.colheitas.all()), start=0)
