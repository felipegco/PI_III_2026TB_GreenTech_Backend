from datetime import date
from decimal import Decimal

from django.utils import timezone
from rest_framework import serializers

from cultura.models import Cultura
from mesa.models import Mesa
from .models import LotePlantio, PerdaProducao


class LotePlantioSerializer(serializers.ModelSerializer):
    """Leitura do lote de produção, com os campos calculados que a tela usa."""
    cultura_nome = serializers.CharField(source='cultura_id.nome_cultura', read_only=True)
    categoria = serializers.CharField(source='cultura_id.categoria', read_only=True)
    mesa = serializers.CharField(source='mesa_id.identificacao', read_only=True)
    estufa_id = serializers.IntegerField(source='mesa_id.estufa_id', read_only=True)
    estufa_nome = serializers.CharField(source='mesa_id.estufa.nome_setor', read_only=True, default=None)
    status_nome = serializers.CharField(source='get_status_display', read_only=True)
    ciclo_dias = serializers.IntegerField(source='cultura_id.tempo_medio_colheita', read_only=True)
    dias_restantes = serializers.SerializerMethodField()
    percentual_ciclo = serializers.SerializerMethodField()
    expectativa_ajustada = serializers.SerializerMethodField()
    ordem_pendente = serializers.SerializerMethodField()

    class Meta:
        model = LotePlantio
        fields = ['id', 'codigo', 'cultura_id', 'cultura_nome', 'categoria', 'mesa_id', 'mesa', 'estufa_id',
                  'estufa_nome', 'area_m2', 'data_plantio', 'data_prevista_colheita', 'ciclo_dias', 'dias_restantes',
                  'percentual_ciclo', 'quantidade_plantas_estimada', 'expectativa_producao', 'perda_acumulada',
                  'expectativa_ajustada', 'unidade_producao', 'status', 'status_nome', 'ordem_pendente',
                  'observacoes']
        read_only_fields = [c for c in fields if c != 'observacoes']

    def _hoje(self):
        return self.context.get('hoje') or timezone.localdate()

    def get_dias_restantes(self, lote):
        return (lote.data_prevista_colheita - self._hoje()).days

    def get_percentual_ciclo(self, lote):
        total = (lote.data_prevista_colheita - lote.data_plantio).days or 1
        decorrido = (self._hoje() - lote.data_plantio).days
        return max(0, min(100, round(decorrido * 100 / total)))

    def get_expectativa_ajustada(self, lote):
        # Fator por cultura calculado uma vez na view (evita uma consulta por lote)
        fator = self.context.get('aproveitamento', {}).get(lote.cultura_id_id)
        if fator is None:
            return None
        casas = Decimal('1') if lote.unidade_producao == 'UN' else Decimal('0.001')
        # Esperado pela ficha, menos as perdas do cultivo, vezes o aproveitamento histórico
        restante = max(lote.expectativa_producao - lote.perda_acumulada, Decimal(0))
        return (restante * fator).quantize(casas)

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
