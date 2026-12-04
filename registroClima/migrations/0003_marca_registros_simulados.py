
from django.db import migrations, models
from django.db.models import F, Value
from django.db.models.functions import Concat, Substr


def marcar_leituras_antigas_do_simulador(apps, schema_editor):
    RegistroClima = apps.get_model('registroClima', 'RegistroClima')
    RegistroClima.objects.filter(observacoes__startswith='Leitura simulada').update(
        simulado=True,
        observacoes=Concat(
            Value('[SIMULADO] Leitura gerada pelo simulador'),
            Substr(F('observacoes'), len('Leitura simulada') + 1),
        ),
    )


class Migration(migrations.Migration):
    dependencies = [
        ('registroClima', '0002_sensores_adicionais_e_ordenacao'),
    ]

    operations = [
        migrations.AddField(
            model_name='registroclima',
            name='simulado',
            field=models.BooleanField(default=False),
        ),
        migrations.AddField(
            model_name='registroirrigacao',
            name='simulado',
            field=models.BooleanField(default=False),
        ),
        migrations.RunPython(marcar_leituras_antigas_do_simulador, migrations.RunPython.noop),
    ]
