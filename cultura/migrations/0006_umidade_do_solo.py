
from decimal import Decimal
import django.core.validators
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ('cultura', '0005_unidade_venda'),
    ]

    operations = [
        migrations.AddField(
            model_name='cultura',
            name='umidade_solo_maxima',
            field=models.DecimalField(decimal_places=2, default=Decimal('65'), max_digits=5, validators=[django.core.validators.MinValueValidator(0), django.core.validators.MaxValueValidator(100)]),
        ),
        migrations.AddField(
            model_name='cultura',
            name='umidade_solo_minima',
            field=models.DecimalField(decimal_places=2, default=Decimal('40'), max_digits=5, validators=[django.core.validators.MinValueValidator(0), django.core.validators.MaxValueValidator(100)]),
        ),
    ]
