from decimal import Decimal

from django.db import migrations, models

# A capacidade antiga era contada em plantas. Conversão assumida: 1 planta ocupa 25 cm × 25 cm = 0,0625 m².
M2_POR_PLANTA = Decimal('0.0625')


def plantas_para_m2(apps, schema_editor):
    for estufa in apps.get_model('estufa', 'Estufa').objects.all():
        estufa.area_m2 = (estufa.area_m2 * M2_POR_PLANTA).quantize(Decimal('0.01'))
        estufa.save(update_fields=['area_m2'])


def m2_para_plantas(apps, schema_editor):
    for estufa in apps.get_model('estufa', 'Estufa').objects.all():
        estufa.area_m2 = (estufa.area_m2 / M2_POR_PLANTA).quantize(Decimal('0.01'))
        estufa.save(update_fields=['area_m2'])


class Migration(migrations.Migration):

    dependencies = [('estufa', '0001_initial')]

    operations = [
        migrations.RenameField(model_name='estufa', old_name='capacidade_maxima', new_name='area_m2'),
        migrations.AlterField(model_name='estufa', name='area_m2',
                              field=models.DecimalField(decimal_places=2, default=0, max_digits=10)),
        migrations.RunPython(plantas_para_m2, m2_para_plantas),
        migrations.AlterField(model_name='estufa', name='area_m2',
                              field=models.DecimalField(decimal_places=2, default=0, max_digits=8)),
    ]
