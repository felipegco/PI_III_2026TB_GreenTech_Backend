from django.core.exceptions import ValidationError as DjangoValidationError
from rest_framework import serializers

from . import services
from .models import Cultura, CulturaInsumoPadrao, UnidadeVenda


class CulturaInsumoPadraoSerializer(serializers.ModelSerializer):
    insumo_nome = serializers.CharField(source='insumo.nome', read_only=True)
    unidade = serializers.CharField(source='insumo.unidade', read_only=True)
    mistura = serializers.BooleanField(source='insumo.eh_mistura', read_only=True)

    class Meta:
        model = CulturaInsumoPadrao
        fields = ['id', 'insumo', 'insumo_nome', 'unidade', 'mistura', 'quantidade_por_m2', 'fase',
                  'periodicidade_dias', 'ativo']


class UnidadeVendaSerializer(serializers.ModelSerializer):
    id = serializers.IntegerField(required=False)

    class Meta:
        model = UnidadeVenda
        fields = ['id', 'nome', 'quantidade_base', 'padrao', 'ativa']
        read_only_fields = ['ativa']
        # A unicidade (cultura, nome) é conferida no service, que conhece a cultura
        validators = []


class CulturaSerializer(serializers.ModelSerializer):
    """Ficha técnica completa. `insumos_padrao` grava junto (enviar a lista substitui a anterior)."""
    categoria_nome = serializers.CharField(source='get_categoria_display', read_only=True)
    unidade_base_nome = serializers.CharField(source='get_unidade_base_display', read_only=True)
    plantas_por_m2 = serializers.DecimalField(max_digits=10, decimal_places=2, read_only=True)
    insumos_padrao = CulturaInsumoPadraoSerializer(many=True, required=False)
    unidades_venda = UnidadeVendaSerializer(many=True, required=False)

    class Meta:
        model = Cultura
        fields = ['id', 'nome_cultura', 'categoria', 'categoria_nome', 'descricao', 'tempo_medio_colheita',
                  'temperatura_minima', 'temperatura_maxima', 'umidade_minima', 'umidade_maxima',
                  'umidade_solo_minima', 'umidade_solo_maxima', 'espacamento_entre_plantas_cm', 'espacamento_entre_linhas_cm', 'plantas_por_m2',
                  'produtividade_media_kg_m2', 'fator_perda_padrao_pct', 'unidade_base', 'unidade_base_nome',
                  'observacoes', 'insumos_padrao', 'unidades_venda']

    def to_representation(self, cultura):
        dados = super().to_representation(cultura)
        # Só os ativos: desativados continuam valendo no histórico (colheitas, estoque, manejos)
        dados['unidades_venda'] = [u for u in dados['unidades_venda'] if u['ativa']]
        dados['insumos_padrao'] = [i for i in dados['insumos_padrao'] if i['ativo']]
        return dados

    def validate_insumos_padrao(self, itens):
        chaves = [(item['insumo'].pk, item['fase']) for item in itens]
        if len(chaves) != len(set(chaves)):
            raise serializers.ValidationError('O mesmo insumo aparece duas vezes na mesma fase.')
        return itens

    def _salvar(self, dados, instancia=None):
        insumos = dados.pop('insumos_padrao', None)
        unidades = dados.pop('unidades_venda', None)
        try:
            return services.salvar_ficha(dados, insumos, instancia, unidades)
        except DjangoValidationError as erro:
            raise serializers.ValidationError(erro.message_dict if hasattr(erro, 'message_dict') else erro.messages)

    def create(self, validated_data):
        return self._salvar(validated_data)

    def update(self, instance, validated_data):
        return self._salvar(validated_data, instance)
