from rest_framework import serializers
from .models import Estoque, MovimentoProduto, ProdutoEstoque

class EstoqueSerializer(serializers.ModelSerializer):
    class Meta:
        model = Estoque
        fields = '__all__'

class ProdutoEstoqueSerializer(serializers.ModelSerializer):
    cultura_nome = serializers.CharField(source='cultura.nome_cultura', read_only=True)
    categoria = serializers.CharField(source='cultura.categoria', read_only=True)
    unidade_base = serializers.CharField(source='cultura.unidade_base', read_only=True)
    unidade_venda_nome = serializers.CharField(source='unidade_venda.nome', read_only=True, default=None)
    quantidade_base_por_unidade = serializers.DecimalField(source='unidade_venda.quantidade_base', max_digits=10,
                                                           decimal_places=3, read_only=True, default=None)
    # Saldo convertido para kg (ou unidades) da cultura, para somar embalagens diferentes
    saldo_na_unidade_base = serializers.SerializerMethodField()

    class Meta:
        model = ProdutoEstoque
        fields = ['id', 'cultura', 'cultura_nome', 'categoria', 'unidade_base', 'unidade_venda', 'unidade_venda_nome',
                  'quantidade_base_por_unidade', 'saldo', 'saldo_na_unidade_base']

    def get_saldo_na_unidade_base(self, produto):
        fator = produto.unidade_venda.quantidade_base if produto.unidade_venda_id else 1
        return produto.saldo * fator


class MovimentoProdutoSerializer(serializers.ModelSerializer):
    produto_nome = serializers.SerializerMethodField()
    tipo_nome = serializers.CharField(source='get_tipo_display', read_only=True)
    funcionario_nome = serializers.CharField(source='funcionario.nome_completo', read_only=True, default=None)
    lote_codigo = serializers.CharField(source='colheita.lote_id.codigo', read_only=True, default=None)
    estornado = serializers.SerializerMethodField()

    class Meta:
        model = MovimentoProduto
        fields = ['id', 'produto', 'produto_nome', 'tipo', 'tipo_nome', 'quantidade', 'saldo_apos', 'colheita',
                  'lote_codigo', 'estorno_de', 'estornado', 'justificativa', 'funcionario_nome', 'data_hora']
        read_only_fields = fields

    def get_produto_nome(self, movimento):
        produto = movimento.produto
        return f'{produto.cultura.nome_cultura} · {produto.unidade_venda.nome if produto.unidade_venda_id else "a granel"}'

    def get_estornado(self, movimento):
        return hasattr(movimento, 'estornado_por')


class SaidaProdutoSerializer(serializers.Serializer):
    produto = serializers.PrimaryKeyRelatedField(queryset=ProdutoEstoque.objects.all())
    tipo = serializers.ChoiceField(choices=[MovimentoProduto.Tipo.SAIDA_VENDA, MovimentoProduto.Tipo.SAIDA_PERDA])
    quantidade = serializers.DecimalField(max_digits=12, decimal_places=3)
    justificativa = serializers.CharField(required=False, allow_blank=True, default='')
