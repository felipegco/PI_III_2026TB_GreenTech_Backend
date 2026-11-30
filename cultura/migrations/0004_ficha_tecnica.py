from decimal import Decimal

import django.core.validators
import django.db.models.deletion
from django.db import migrations, models

# A umidade ideal virou faixa. Os alertas aceitavam ±15 pontos em torno da ideal; a faixa nova mantém isso.
TOLERANCIA_UMIDADE = Decimal('15')
POSITIVO = django.core.validators.MinValueValidator(Decimal('0.01'))
PORCENTAGEM = [django.core.validators.MinValueValidator(0), django.core.validators.MaxValueValidator(100)]


def ideal_para_faixa(apps, schema_editor):
    for cultura in apps.get_model('cultura', 'Cultura').objects.all():
        cultura.umidade_minima = max(cultura.umidade_ideal - TOLERANCIA_UMIDADE, Decimal(0))
        cultura.umidade_maxima = min(cultura.umidade_ideal + TOLERANCIA_UMIDADE, Decimal(100))
        cultura.save(update_fields=['umidade_minima', 'umidade_maxima'])


def faixa_para_ideal(apps, schema_editor):
    for cultura in apps.get_model('cultura', 'Cultura').objects.all():
        cultura.umidade_ideal = (cultura.umidade_minima + cultura.umidade_maxima) / 2
        cultura.save(update_fields=['umidade_ideal'])


class Migration(migrations.Migration):

    dependencies = [
        ('cultura', '0003_categoria'),
        ('insumo', '0004_misturas'),
    ]

    operations = [
        migrations.AlterModelOptions(name='cultura', options={'ordering': ['nome_cultura']}),
        migrations.AlterField(model_name='cultura', name='nome_cultura',
                              field=models.CharField(max_length=100, unique=True)),
        migrations.AlterField(model_name='cultura', name='tempo_medio_colheita',
                              field=models.PositiveIntegerField(
                                  validators=[django.core.validators.MinValueValidator(1)])),
        migrations.AddField(model_name='cultura', name='umidade_minima',
                            field=models.DecimalField(decimal_places=2, default=0, max_digits=5, validators=PORCENTAGEM),
                            preserve_default=False),
        migrations.AddField(model_name='cultura', name='umidade_maxima',
                            field=models.DecimalField(decimal_places=2, default=0, max_digits=5, validators=PORCENTAGEM),
                            preserve_default=False),
        # Nulo só durante a troca: ao desfazer, a coluna volta vazia e é preenchida pela faixa
        migrations.AlterField(model_name='cultura', name='umidade_ideal',
                              field=models.DecimalField(decimal_places=2, max_digits=5, null=True)),
        migrations.RunPython(ideal_para_faixa, faixa_para_ideal),
        migrations.RemoveField(model_name='cultura', name='umidade_ideal'),
        # Culturas já cadastradas recebem valores médios; o cadastro mostra e deixa corrigir
        migrations.AddField(model_name='cultura', name='espacamento_entre_plantas_cm',
                            field=models.DecimalField(decimal_places=2, default=Decimal('25'), max_digits=6,
                                                      validators=[POSITIVO]),
                            preserve_default=False),
        migrations.AddField(model_name='cultura', name='espacamento_entre_linhas_cm',
                            field=models.DecimalField(decimal_places=2, default=Decimal('25'), max_digits=6,
                                                      validators=[POSITIVO]),
                            preserve_default=False),
        migrations.AddField(model_name='cultura', name='produtividade_media_kg_m2',
                            field=models.DecimalField(decimal_places=3, default=Decimal('2'), max_digits=8,
                                                      validators=[POSITIVO]),
                            preserve_default=False),
        migrations.AddField(model_name='cultura', name='fator_perda_padrao_pct',
                            field=models.DecimalField(decimal_places=2, default=Decimal('10'), max_digits=5,
                                                      validators=PORCENTAGEM)),
        migrations.AddField(model_name='cultura', name='unidade_base',
                            field=models.CharField(choices=[('KG', 'Quilo'), ('UN', 'Unidade')], default='KG',
                                                   max_length=2)),
        migrations.CreateModel(
            name='CulturaInsumoPadrao',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('quantidade_por_m2', models.DecimalField(decimal_places=4, max_digits=10, validators=[
                    django.core.validators.MinValueValidator(Decimal('0.0001'))])),
                ('fase', models.CharField(choices=[('PLANTIO', 'Plantio'), ('MANUTENCAO', 'Manejo periódico')],
                                          max_length=10)),
                ('periodicidade_dias', models.PositiveIntegerField(blank=True, null=True, validators=[
                    django.core.validators.MinValueValidator(1)])),
                ('ativo', models.BooleanField(default=True)),
                ('cultura', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE,
                                              related_name='insumos_padrao', to='cultura.cultura')),
                ('insumo', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT,
                                             related_name='usos_em_culturas', to='insumo.insumo')),
            ],
            options={'db_table': 'cultura_insumo_padrao', 'ordering': ['-fase', 'id']},
        ),
        migrations.AddConstraint(
            model_name='culturainsumopadrao',
            constraint=models.UniqueConstraint(fields=('cultura', 'insumo', 'fase'),
                                               name='insumo_unico_por_fase_da_cultura'),
        ),
    ]
