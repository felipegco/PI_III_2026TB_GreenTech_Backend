
from django.conf import settings
from django.db import migrations, models
import django.db.models.deletion
import django.utils.timezone


class Migration(migrations.Migration):
    initial = True

    dependencies = [
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
        ('mesa', '0001_initial'),
        ('registroClima', '0003_marca_registros_simulados'),
    ]

    operations = [
        migrations.CreateModel(
            name='Alerta',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('parametro', models.CharField(choices=[('temperatura', 'Temperatura'), ('umidade', 'Umidade'), ('umidade_solo', 'Umidade do solo')], max_length=20)),
                ('gravidade', models.CharField(choices=[('atencao', 'Atenção'), ('critico', 'Crítico')], max_length=10)),
                ('valor_lido', models.DecimalField(decimal_places=2, max_digits=8)),
                ('faixa_esperada', models.CharField(max_length=50)),
                ('mensagem', models.CharField(max_length=255)),
                ('acao_sugerida', models.CharField(max_length=255)),
                ('limite_padrao', models.BooleanField(default=False)),
                ('status', models.CharField(choices=[('ativo', 'Ativo'), ('resolvido', 'Resolvido')], default='ativo', max_length=10)),
                ('data_hora', models.DateTimeField(default=django.utils.timezone.now)),
                ('atualizado_em', models.DateTimeField(default=django.utils.timezone.now)),
                ('resolvido_em', models.DateTimeField(blank=True, null=True)),
                ('leitura', models.ForeignKey(null=True, on_delete=django.db.models.deletion.SET_NULL, related_name='alertas', to='registroClima.registroclima')),
                ('mesa_id', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='alertas', to='mesa.mesa')),
                ('resolvido_por', models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name='alertas_resolvidos', to=settings.AUTH_USER_MODEL)),
            ],
            options={
                'db_table': 'alerta',
                'ordering': ['-atualizado_em'],
            },
        ),
    ]
