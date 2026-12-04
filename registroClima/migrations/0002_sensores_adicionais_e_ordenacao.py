
import django.core.validators
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ('registroClima', '0001_initial'),
    ]

    operations = [
        migrations.AlterModelOptions(
            name='registroclima',
            options={'ordering': ['-data_registro']},
        ),
        migrations.AlterModelOptions(
            name='registroirrigacao',
            options={'ordering': ['-data_registro']},
        ),
        migrations.AddField(
            model_name='registroclima',
            name='co2',
            field=models.DecimalField(blank=True, decimal_places=2, max_digits=7, null=True, validators=[django.core.validators.MinValueValidator(0)]),
        ),
        migrations.AddField(
            model_name='registroclima',
            name='ph',
            field=models.DecimalField(blank=True, decimal_places=2, max_digits=4, null=True, validators=[django.core.validators.MinValueValidator(0), django.core.validators.MaxValueValidator(14)]),
        ),
        migrations.AddField(
            model_name='registroclima',
            name='umidade_solo',
            field=models.DecimalField(blank=True, decimal_places=2, max_digits=5, null=True, validators=[django.core.validators.MinValueValidator(0), django.core.validators.MaxValueValidator(100)]),
        ),
        migrations.AlterField(
            model_name='registroclima',
            name='luminosidade',
            field=models.DecimalField(decimal_places=2, max_digits=8),
        ),
    ]
