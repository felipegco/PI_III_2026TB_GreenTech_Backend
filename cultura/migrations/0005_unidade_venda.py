
from decimal import Decimal
import django.core.validators
from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):
    dependencies = [
        ('cultura', '0004_ficha_tecnica'),
    ]

    operations = [
        migrations.CreateModel(
            name='UnidadeVenda',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('nome', models.CharField(max_length=60)),
                ('quantidade_base', models.DecimalField(decimal_places=3, max_digits=10, validators=[django.core.validators.MinValueValidator(Decimal('0.001'))])),
                ('padrao', models.BooleanField(default=False)),
                ('ativa', models.BooleanField(default=True)),
                ('cultura', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='unidades_venda', to='cultura.cultura')),
            ],
            options={
                'db_table': 'unidade_venda',
                'ordering': ['-padrao', 'quantidade_base'],
            },
        ),
        migrations.AddConstraint(
            model_name='unidadevenda',
            constraint=models.UniqueConstraint(fields=('cultura', 'nome'), name='unidade_venda_unica_na_cultura'),
        ),
        migrations.AddConstraint(
            model_name='unidadevenda',
            constraint=models.UniqueConstraint(condition=models.Q(('padrao', True)), fields=('cultura',), name='uma_unidade_venda_padrao_por_cultura'),
        ),
    ]
