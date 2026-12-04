
from django.conf import settings
import django.core.serializers.json
from django.db import migrations, models
import django.db.models.deletion
import django.utils.timezone


class Migration(migrations.Migration):
    initial = True

    dependencies = [
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.CreateModel(
            name='LogAuditoria',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('data_hora', models.DateTimeField(db_index=True, default=django.utils.timezone.now)),
                ('tipo', models.CharField(choices=[('ENTRADA_NOTA', 'Entrada por nota fiscal'), ('ENTRADA_MANUAL', 'Entrada manual'), ('BAIXA_AUTOMATICA', 'Baixa automática'), ('SAIDA_MANUAL', 'Saída manual'), ('PERDA_INSUMO', 'Perda de insumo'), ('AJUSTE', 'Ajuste de inventário'), ('ESTORNO', 'Estorno'), ('PLANTIO', 'Plantio'), ('COLHEITA', 'Colheita'), ('PERDA', 'Perda na produção'), ('CONVERSAO_VENDA', 'Venda de produto'), ('ALERTA', 'Alerta'), ('ALTERACAO_CADASTRO', 'Alteração de cadastro')], db_index=True, max_length=20)),
                ('entidade_tipo', models.CharField(db_index=True, max_length=60)),
                ('entidade_id', models.PositiveBigIntegerField(blank=True, null=True)),
                ('descricao', models.CharField(max_length=255)),
                ('antes', models.JSONField(blank=True, encoder=django.core.serializers.json.DjangoJSONEncoder, null=True)),
                ('depois', models.JSONField(blank=True, encoder=django.core.serializers.json.DjangoJSONEncoder, null=True)),
                ('detalhes', models.JSONField(blank=True, encoder=django.core.serializers.json.DjangoJSONEncoder, null=True)),
                ('usuario', models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name='logs_auditoria', to=settings.AUTH_USER_MODEL)),
            ],
            options={
                'db_table': 'log_auditoria',
                'ordering': ['-data_hora', '-id'],
                'indexes': [models.Index(fields=['entidade_tipo', 'entidade_id'], name='log_auditor_entidad_06d5f3_idx')],
            },
        ),
    ]
