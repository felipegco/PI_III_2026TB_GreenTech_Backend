
from django.conf import settings
from django.db import migrations, models
import django.db.models.deletion
import django.utils.timezone


class Migration(migrations.Migration):
    dependencies = [
        ('mesa', '0002_status_mesa_com_opcoes'),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
        ('registroClima', '0003_marca_registros_simulados'),
    ]

    operations = [
        migrations.CreateModel(
            name='ModoIrrigacao',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('modo', models.CharField(choices=[('MANUAL', 'Manual'), ('AUTOMATICO_IA', 'Automático (IA)')], default='MANUAL', max_length=20)),
                ('atualizado_em', models.DateTimeField(auto_now=True)),
                ('atualizado_por', models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name='+', to=settings.AUTH_USER_MODEL)),
            ],
            options={
                'verbose_name': 'Modo de irrigação',
                'verbose_name_plural': 'Modo de irrigação',
                'db_table': 'Modo_Irrigacao',
            },
        ),
        migrations.CreateModel(
            name='DecisaoIrrigacao',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('valvula_id', models.CharField(max_length=50)),
                ('data_decisao', models.DateTimeField(default=django.utils.timezone.now)),
                ('acao', models.CharField(choices=[('abrir', 'Abrir válvula'), ('fechar', 'Fechar válvula'), ('manter_aberta', 'Manter aberta'), ('manter_fechada', 'Manter fechada')], max_length=20)),
                ('irrigar', models.BooleanField()),
                ('confianca', models.DecimalField(decimal_places=4, max_digits=5)),
                ('justificativa', models.TextField()),
                ('umidade_solo', models.DecimalField(decimal_places=2, max_digits=5)),
                ('temperatura', models.DecimalField(decimal_places=2, max_digits=5)),
                ('umidade_ar', models.DecimalField(decimal_places=2, max_digits=10)),
                ('chuva_prevista_mm', models.DecimalField(decimal_places=1, default=0, max_digits=6)),
                ('previsao_disponivel', models.BooleanField(default=False)),
                ('valvula_estava_aberta', models.BooleanField(default=False)),
                ('modo', models.CharField(choices=[('MANUAL', 'Manual'), ('AUTOMATICO_IA', 'Automático (IA)')], max_length=20)),
                ('executada', models.BooleanField(default=False)),
                ('modelo_treinado_em', models.CharField(blank=True, default='', max_length=40)),
                ('simulado', models.BooleanField(default=False)),
                ('leitura', models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name='+', to='registroClima.registroclima')),
                ('mesa_id', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='decisoes_irrigacao', to='mesa.mesa')),
                ('registro_irrigacao', models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name='decisoes', to='registroClima.registroirrigacao')),
            ],
            options={
                'db_table': 'Decisao_Irrigacao',
                'ordering': ['-data_decisao', '-id'],
            },
        ),
    ]
