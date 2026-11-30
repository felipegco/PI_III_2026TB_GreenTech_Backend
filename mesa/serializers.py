from decimal import Decimal

from django.db.models import Sum
from rest_framework import serializers

from estufa.models import Estufa
from .models import Mesa


class MesaSerializer(serializers.ModelSerializer):
    estufa_nome = serializers.ReadOnlyField(source='estufa.nome_setor')
    lote_em_cultivo = serializers.SerializerMethodField()

    class Meta:
        model = Mesa
        fields = '__all__'

    def get_lote_em_cultivo(self, obj):
        lote = obj.lote_em_cultivo()
        return lote.id if lote else None

    def to_representation(self, instance):
        dados = super().to_representation(instance)
        if dados['lote_em_cultivo']:
            dados['status_mesa'] = Mesa.Status.OCUPADA
        return dados

    def validate_status_mesa(self, value):
        # "ocupada" vem do lote em cultivo; à mão só dá para liberar ou colocar em manutenção
        if value not in (Mesa.Status.LIVRE, Mesa.Status.MANUTENCAO):
            raise serializers.ValidationError('Escolha "livre" ou "manutencao". A mesa fica ocupada ao receber um plantio.')
        if value == Mesa.Status.MANUTENCAO and self.instance and self.instance.lote_em_cultivo():
            raise serializers.ValidationError('A mesa tem um plantio em andamento. Colha ou registre a perda antes da manutenção.')
        return value

    def validate_area_m2(self, value):
        if value is None or value <= 0:
            raise serializers.ValidationError('Informe a área da mesa em m² (maior que zero).')
        return value

    def validate(self, attrs):
        attrs = super().validate(attrs)

        instance = self.instance
        estufa = attrs.get('estufa', instance.estufa if instance else None)
        capacidade = attrs.get(
            'area_m2',
            instance.area_m2 if instance else Decimal('0'),
        )

        # Mesa sem estufa vinculada não consome capacidade de nenhum setor.
        if estufa is None:
            return attrs

        # Em edição, só revalida se a estufa ou a capacidade mudaram. Assim uma
        # mesa antiga (já acima do limite) ainda pode ter observações/status editados.
        if instance and estufa == instance.estufa and capacidade == instance.area_m2:
            return attrs

        # Trava a linha da estufa para duas requisições simultâneas não estourarem o limite.
        estufa = Estufa.objects.select_for_update().get(pk=estufa.pk)

        outras_mesas = Mesa.objects.filter(estufa=estufa)
        if instance:
            outras_mesas = outras_mesas.exclude(pk=instance.pk)
        ja_alocado = outras_mesas.aggregate(total=Sum('area_m2'))['total'] or Decimal('0')
        disponivel = estufa.area_m2 - ja_alocado

        if capacidade > disponivel:
            raise serializers.ValidationError({
                'area_m2': (
                    f'A estufa "{estufa.nome_setor}" tem {estufa.area_m2} m², '
                    f'as outras mesas já ocupam {ja_alocado} m² e sobram {max(disponivel, Decimal("0"))} m². '
                    f'A mesa não pode ter {capacidade} m².'
                )
            })

        return attrs
