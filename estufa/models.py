from django.db import models

class Estufa(models.Model):
    nome_setor = models.CharField(max_length=100)
    tipo_cultivo = models.CharField(max_length=50)
    area_m2 = models.DecimalField(max_digits=8, decimal_places=2, default=0)  # área útil de cultivo

    def __str__(self):
        return f"{self.nome_setor} ({self.tipo_cultivo})"

    class Meta:
        db_table = 'estufa'