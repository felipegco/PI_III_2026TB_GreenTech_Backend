from datetime import date
from decimal import Decimal

from django.utils import timezone
from rest_framework import serializers

from cultura.models import Cultura, UnidadeVenda
from mesa.models import Mesa
from insumo.models import Insumo
from cultura.models import CulturaInsumoPadrao
from .models import LotePlantio, ManejoExecucao, PerdaProducao, status_atual


class LotePlantioSerializer(serializers.ModelSerializer):
    """Leitura do lote de produção, com os campos calculados que a tela usa."""
    cultura_nome = serializers.CharField(source='cultura_id.nome_cultura', read_only=True)
    categoria = serializers.CharField(source='cultura_id.categoria', read_only=True)
    mesa = serializers.CharField(source='mesa_id.identificacao', read_only=True)
    estufa_id = serializers.IntegerField(source='mesa_id.estufa_id', read_only=True)
    estufa_nome = serializers.CharField(source='mesa_id.estufa.nome_setor', read_only=True, default=None)
    status = serializers.SerializerMethodField()
    status_nome = serializers.SerializerMethodField()
    ciclo_dias = serializers.IntegerField(source='cultura_id.tempo_medio_colheita', read_only=True)
    dias_restantes = serializers.SerializerMethodField()
    percentual_ciclo = serializers.SerializerMethodField()
    expectativa_ajustada = serializers.SerializerMethodField()
    ordem_pendente = serializers.SerializerMethodField()
    previsao = serializers.SerializerMethodField()
    manejos_pendentes = serializers.SerializerMethodField()
    manejo_atrasado = serializers.SerializerMethodField()

    class Meta:
        model = LotePlantio
        fields = ['id', 'codigo', 'cultura_id', 'cultura_nome', 'categoria', 'mesa_id', 'mesa', 'estufa_id',
                  'estufa_nome', 'area_m2', 'data_plantio', 'data_prevista_colheita', 'ciclo_dias', 'dias_restantes',
                  'percentual_ciclo', 'quantidade_plantas_estimada', 'expectativa_producao', 'perda_acumulada',
                  'expectativa_ajustada', 'previsao', 'manejos_pendentes', 'manejo_atrasado', 'unidade_producao', 'status', 'status_nome', 'ordem_pendente',
                  'observacoes']
        read_only_fields = [c for c in fields if c != 'observacoes']

    def _hoje(self):
        return self.context.get('hoje') or timezone.localdate()

    def get_status(self, lote):
        return status_atual(lote, self._hoje())

    def get_status_nome(self, lote):
        return LotePlantio.StatusPlantio(self.get_status(lote)).label

    def get_dias_restantes(self, lote):
        return (lote.data_prevista_colheita - self._hoje()).days

    def get_percentual_ciclo(self, lote):
        total = (lote.data_prevista_colheita - lote.data_plantio).days or 1
        decorrido = (self._hoje() - lote.data_plantio).days
        return max(0, min(100, round(decorrido * 100 / total)))

    def _previsao(self, lote):
        # Calculada uma vez para a lista na view (contexto_de_lotes); só existe para lotes em cultivo
        return self.context.get('previsoes', {}).get(lote.pk)

    def get_expectativa_ajustada(self, lote):
        """Total previsto para o lote: esperado pela ficha, menos as perdas do cultivo, vezes o aproveitamento."""
        p = self._previsao(lote)
        return p['total'] if p else None

    def get_previsao(self, lote):
        p = self._previsao(lote)
        if not p:
            return None
        return {k: p[k] for k in ('inicio', 'fim', 'total', 'total_minimo', 'total_maximo', 'colhido')} | {
            'restante': round(p['restante'], 3), 'origem': p['rendimento']['origem'],
            'amostras': p['rendimento']['amostras']}

    def _pendentes(self, lote):
        return self.context.get('pendentes', {}).get(lote.pk, [])

    def get_manejos_pendentes(self, lote):
        return len(self._pendentes(lote))

    def get_manejo_atrasado(self, lote):
        return any(p['atrasado'] for p in self._pendentes(lote))

    def get_ordem_pendente(self, lote):
        ordem = next((o for o in lote.ordens_colheita.all() if o.status == 'PENDENTE'), None)
        return ordem.pk if ordem else None


class PlantioSerializer(serializers.Serializer):
    """Entrada do plantio e da prévia."""
    cultura_id = serializers.PrimaryKeyRelatedField(queryset=Cultura.objects.all())
    mesa_id = serializers.PrimaryKeyRelatedField(queryset=Mesa.objects.select_related('estufa'))
    area_m2 = serializers.DecimalField(max_digits=8, decimal_places=2)
    data_plantio = serializers.DateField(default=date.today)
    observacoes = serializers.CharField(required=False, allow_blank=True, default='')

    def validate_data_plantio(self, valor):
        if valor > timezone.localdate():
            raise serializers.ValidationError('O plantio não pode ser numa data futura.')
        return valor


class RegistrarPerdaSerializer(serializers.Serializer):
    """Parcial: quantidade + unidade (KG ou UN = plantas). Total: total=true, sem quantidade."""
    motivo = serializers.ChoiceField(choices=PerdaProducao.Motivo.choices)
    descricao = serializers.CharField(required=False, allow_blank=True, default='', max_length=500)
    quantidade = serializers.DecimalField(max_digits=12, decimal_places=3, required=False)
    unidade = serializers.ChoiceField(choices=PerdaProducao.Unidade.choices, required=False)
    # Parcial que zera o esperado encerra o lote: a pessoa precisa confirmar
    confirmar_encerramento = serializers.BooleanField(required=False, default=False)
    total = serializers.BooleanField(default=False)
    data = serializers.DateField(required=False)

    def validate(self, attrs):
        if not attrs['total'] and (attrs.get('quantidade') is None or not attrs.get('unidade')):
            raise serializers.ValidationError('Informe a quantidade perdida e a unidade (kg ou plantas).')
        return attrs


class PerdaProducaoSerializer(serializers.ModelSerializer):
    lote_codigo = serializers.CharField(source='lote.codigo', read_only=True)
    cultura_id = serializers.IntegerField(source='lote.cultura_id_id', read_only=True)
    cultura_nome = serializers.CharField(source='lote.cultura_id.nome_cultura', read_only=True)
    mesa = serializers.CharField(source='lote.mesa_id.identificacao', read_only=True)
    unidade_lote = serializers.CharField(source='lote.unidade_producao', read_only=True)
    motivo_nome = serializers.CharField(source='get_motivo_display', read_only=True)
    unidade_nome = serializers.CharField(source='get_unidade_display', read_only=True)
    funcionario_nome = serializers.CharField(source='funcionario.nome_completo', read_only=True, default=None)

    class Meta:
        model = PerdaProducao
        fields = ['id', 'lote', 'lote_codigo', 'cultura_id', 'cultura_nome', 'mesa', 'quantidade', 'unidade',
                  'unidade_nome', 'quantidade_base', 'unidade_lote', 'motivo', 'motivo_nome', 'descricao', 'data',
                  'funcionario_nome']


class PrevisaoSafraSerializer(serializers.Serializer):
    semanas = serializers.IntegerField(min_value=1, max_value=26, default=8)
    cultura = serializers.PrimaryKeyRelatedField(queryset=Cultura.objects.all(), required=False)


class DisponibilidadeSerializer(serializers.Serializer):
    cultura = serializers.PrimaryKeyRelatedField(queryset=Cultura.objects.all())
    quantidade = serializers.DecimalField(max_digits=12, decimal_places=3, min_value=Decimal('0.001'))
    data = serializers.DateField()
    unidade_venda = serializers.PrimaryKeyRelatedField(queryset=UnidadeVenda.objects.filter(ativa=True),
                                                       required=False, allow_null=True)


class ManejoExecucaoSerializer(serializers.ModelSerializer):
    status_nome = serializers.CharField(source='get_status_display', read_only=True)
    insumo_nome = serializers.CharField(source='insumo.nome', read_only=True, default=None)
    unidade = serializers.CharField(source='insumo.unidade', read_only=True, default=None)
    previsto_insumo = serializers.CharField(source='item_padrao.insumo.nome', read_only=True, default=None)
    funcionario_nome = serializers.CharField(source='funcionario.nome_completo', read_only=True, default=None)

    class Meta:
        model = ManejoExecucao
        fields = ['id', 'data', 'status', 'status_nome', 'item_padrao', 'previsto_insumo', 'insumo', 'insumo_nome',
                  'unidade', 'quantidade', 'aplicado_em', 'funcionario_nome', 'observacao']


class AplicacaoSerializer(serializers.Serializer):
    """Aplicação lançada pelo operador. Para confirmar um manejo previsto, mande item_padrao + data_prevista."""
    insumo = serializers.PrimaryKeyRelatedField(queryset=Insumo.objects.all())
    quantidade = serializers.DecimalField(max_digits=12, decimal_places=3)
    item_padrao = serializers.PrimaryKeyRelatedField(queryset=CulturaInsumoPadrao.objects.select_related('insumo'),
                                                     required=False, allow_null=True)
    data_prevista = serializers.DateField(required=False, allow_null=True)
    aplicado_em = serializers.DateField(required=False, allow_null=True)
    observacao = serializers.CharField(required=False, allow_blank=True, default='', max_length=300)


class PularManejoSerializer(serializers.Serializer):
    item_padrao = serializers.PrimaryKeyRelatedField(queryset=CulturaInsumoPadrao.objects.select_related('insumo'))
    data_prevista = serializers.DateField()
    motivo = serializers.CharField(max_length=300)


class PreviaAplicacaoSerializer(serializers.Serializer):
    insumo = serializers.PrimaryKeyRelatedField(queryset=Insumo.objects.all())
    quantidade = serializers.DecimalField(max_digits=12, decimal_places=3)
