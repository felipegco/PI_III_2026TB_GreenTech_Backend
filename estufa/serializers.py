from decimal import Decimal

from django.db.models import Sum
from rest_framework import serializers

from .models import Estufa


class EstufaSerializer(serializers.ModelSerializer):
    # m² já ocupados pelas mesas e o que sobra para novas mesas
    area_alocada = serializers.SerializerMethodField()
    area_disponivel = serializers.SerializerMethodField()

    class Meta:
        model = Estufa
        fields = '__all__'

    def _alocada(self, obj):
        total = obj.mesas.aggregate(total=Sum('area_m2'))['total']
        return total or Decimal('0')

    def get_area_alocada(self, obj):
        return self._alocada(obj)

    def get_area_disponivel(self, obj):
        return obj.area_m2 - self._alocada(obj)

    def validate_area_m2(self, value):
        if value is None or value <= 0:
            raise serializers.ValidationError('Informe a área da estufa em m² (maior que zero).')

        # Não deixa reduzir a estufa abaixo do que as mesas já ocupam.
        if self.instance is not None:
            alocada = self._alocada(self.instance)
            if value < alocada:
                raise serializers.ValidationError(
                    f'As mesas desta estufa já somam {alocada} m². '
                    f'A área não pode ser menor que isso (informado: {value} m²).'
                )
        return value
