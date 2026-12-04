
from django.db import migrations, models


def normalizar_status(apps, schema_editor):
    Mesa = apps.get_model('mesa', 'Mesa')
    Mesa.objects.exclude(status_mesa__in=['livre', 'manutencao']).update(status_mesa='livre')


class Migration(migrations.Migration):
    dependencies = [
        ('mesa', '0001_initial'),
    ]

    operations = [
        migrations.AlterField(
            model_name='mesa',
            name='status_mesa',
            field=models.CharField(choices=[('livre', 'Livre'), ('manutencao', 'Em manutenção'), ('ocupada', 'Ocupada')], default='livre', max_length=30),
        ),
        migrations.RunPython(normalizar_status, migrations.RunPython.noop),
    ]
