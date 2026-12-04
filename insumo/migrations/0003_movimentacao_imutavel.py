
from django.db import migrations, models
import django.db.models.deletion
import django.utils.timezone


DE_PARA = {'Entrada': ('ENTRADA_MANUAL', 1), 'Saída': ('SAIDA_MANUAL', -1), 'Saida': ('SAIDA_MANUAL', -1),
           'Perda': ('PERDA', -1), 'Ajuste': ('AJUSTE', 1)}


def converter_tipos(apps, schema_editor):
    Movimentacao = apps.get_model('insumo', 'MovimentacaoInsumo')
    for antigo, (novo, sinal) in DE_PARA.items():
        for mov in Movimentacao.objects.filter(tipo_movimentacao=antigo):
            nota = (mov.motivo or '').lower().startswith('entrada via nota fiscal')
            Movimentacao.objects.filter(pk=mov.pk).update(
                tipo_movimentacao='ENTRADA_NOTA' if nota and sinal > 0 else novo,
                quantidade=abs(mov.quantidade) * sinal,
            )
    saldos = {}
    for mov in Movimentacao.objects.order_by('data_movimentacao', 'id'):
        saldos[mov.insumo_id_id] = saldos.get(mov.insumo_id_id, 0) + mov.quantidade
        Movimentacao.objects.filter(pk=mov.pk).update(saldo_apos=saldos[mov.insumo_id_id])


def voltar_tipos(apps, schema_editor):
    Movimentacao = apps.get_model('insumo', 'MovimentacaoInsumo')
    antigos = {'ENTRADA_NOTA': 'Entrada', 'ENTRADA_MANUAL': 'Entrada', 'SAIDA_PLANTIO': 'Saída',
               'SAIDA_MANUTENCAO': 'Saída', 'SAIDA_MANUAL': 'Saída', 'PERDA': 'Perda', 'AJUSTE': 'Ajuste',
               'ESTORNO': 'Ajuste'}
    for mov in Movimentacao.objects.all():
        Movimentacao.objects.filter(pk=mov.pk).update(
            tipo_movimentacao=antigos[mov.tipo_movimentacao], quantidade=abs(mov.quantidade))


class Migration(migrations.Migration):
    dependencies = [
        ('funcionarios', '0004_criar_cargos_padrao'),
        ('insumo', '0002_previsao_estoque'),
    ]

    operations = [
        migrations.AlterModelOptions(
            name='movimentacaoinsumo',
            options={'ordering': ['-data_movimentacao', '-id']},
        ),
        migrations.AddField(
            model_name='movimentacaoinsumo',
            name='estorno_de',
            field=models.OneToOneField(blank=True, null=True, on_delete=django.db.models.deletion.RESTRICT, related_name='estornada_por', to='insumo.movimentacaoinsumo'),
        ),
        migrations.AddField(
            model_name='movimentacaoinsumo',
            name='origem_id',
            field=models.PositiveBigIntegerField(blank=True, null=True),
        ),
        migrations.AddField(
            model_name='movimentacaoinsumo',
            name='origem_tipo',
            field=models.CharField(blank=True, default='', max_length=30),
        ),
        migrations.AddField(
            model_name='movimentacaoinsumo',
            name='saldo_apos',
            field=models.DecimalField(blank=True, decimal_places=3, max_digits=12, null=True),
        ),
        migrations.AlterField(
            model_name='insumo',
            name='estoque_minimo',
            field=models.DecimalField(decimal_places=3, default=0, max_digits=12),
        ),
        migrations.AlterField(
            model_name='insumo',
            name='quantidade_atual',
            field=models.DecimalField(decimal_places=3, default=0, max_digits=12),
        ),
        migrations.AlterField(
            model_name='insumo',
            name='tipo',
            field=models.CharField(choices=[('FE', 'Fertilizante'), ('DF', 'Defensivo agrícola'), ('SB', 'Substrato'), ('MU', 'Muda ou semente'), ('OU', 'Outro')], default='OU', max_length=2),
        ),
        migrations.AlterField(
            model_name='movimentacaoinsumo',
            name='data_movimentacao',
            field=models.DateTimeField(db_index=True, default=django.utils.timezone.now),
        ),
        migrations.AlterField(
            model_name='movimentacaoinsumo',
            name='funcionario_id',
            field=models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, to='funcionarios.funcionario'),
        ),
        migrations.AlterField(
            model_name='movimentacaoinsumo',
            name='insumo_id',
            field=models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name='movimentacoes', to='insumo.insumo'),
        ),
        migrations.AlterField(
            model_name='movimentacaoinsumo',
            name='quantidade',
            field=models.DecimalField(decimal_places=3, max_digits=12),
        ),
        migrations.AlterField(
            model_name='movimentacaoinsumo',
            name='tipo_movimentacao',
            field=models.CharField(choices=[('ENTRADA_NOTA', 'Entrada por nota fiscal'), ('ENTRADA_MANUAL', 'Entrada manual'), ('SAIDA_PLANTIO', 'Baixa no plantio'), ('SAIDA_MANUTENCAO', 'Baixa de manejo'), ('SAIDA_MANUAL', 'Saída manual'), ('PERDA', 'Perda'), ('AJUSTE', 'Ajuste de inventário'), ('ESTORNO', 'Estorno')], max_length=20),
        ),
        migrations.RunPython(converter_tipos, voltar_tipos),
    ]
