
from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):
    dependencies = [
        ('insumo', '0001_initial'),
    ]

    operations = [
        migrations.CreateModel(
            name='PrevisaoEstoque',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('modelo', models.CharField(choices=[('prophet', 'Prophet'), ('media_movel', 'Média móvel'), ('sem_consumo', 'Sem consumo registrado')], max_length=15)),
                ('saldo_considerado', models.FloatField()),
                ('consumo_medio_diario', models.FloatField(default=0.0)),
                ('dias_restantes', models.IntegerField(blank=True, null=True)),
                ('data_esgotamento', models.DateField(blank=True, null=True)),
                ('dias_ate_minimo', models.IntegerField(blank=True, null=True)),
                ('data_estoque_minimo', models.DateField(blank=True, null=True)),
                ('percentual_restante', models.FloatField(default=0.0)),
                ('dias_historico', models.IntegerField(default=0)),
                ('observacao', models.CharField(blank=True, default='', max_length=255)),
                ('ultima_movimentacao_id', models.IntegerField(blank=True, null=True)),
                ('gerada_em', models.DateTimeField(auto_now=True)),
                ('insumo', models.OneToOneField(on_delete=django.db.models.deletion.CASCADE, related_name='previsao', to='insumo.insumo')),
            ],
            options={
                'db_table': 'previsao_estoque',
            },
        ),
    ]
