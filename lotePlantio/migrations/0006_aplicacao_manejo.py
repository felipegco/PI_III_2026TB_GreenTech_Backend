
from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):
    dependencies = [
        ('insumo', '0004_misturas'),
        ('funcionarios', '0004_criar_cargos_padrao'),
        ('cultura', '0006_umidade_do_solo'),
        ('lotePlantio', '0005_perda_producao'),
    ]

    operations = [
        migrations.AlterModelOptions(
            name='manejoexecucao',
            options={'ordering': ['-data', '-id']},
        ),
        migrations.RemoveConstraint(
            model_name='manejoexecucao',
            name='manejo_unico_por_dia',
        ),
        migrations.AddField(
            model_name='manejoexecucao',
            name='aplicado_em',
            field=models.DateField(blank=True, null=True),
        ),
        migrations.AddField(
            model_name='manejoexecucao',
            name='funcionario',
            field=models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, to='funcionarios.funcionario'),
        ),
        migrations.AddField(
            model_name='manejoexecucao',
            name='insumo',
            field=models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name='aplicacoes', to='insumo.insumo'),
        ),
        migrations.AddField(
            model_name='manejoexecucao',
            name='observacao',
            field=models.TextField(blank=True, default=''),
        ),
        migrations.AddField(
            model_name='manejoexecucao',
            name='quantidade',
            field=models.DecimalField(blank=True, decimal_places=3, max_digits=12, null=True),
        ),
        migrations.AddField(
            model_name='manejoexecucao',
            name='status',
            field=models.CharField(choices=[('APLICADO', 'Aplicado'), ('PULADO', 'Pulado')], default='APLICADO', max_length=10),
        ),
        migrations.AlterField(
            model_name='manejoexecucao',
            name='item_padrao',
            field=models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name='execucoes', to='cultura.culturainsumopadrao'),
        ),
        migrations.AddConstraint(
            model_name='manejoexecucao',
            constraint=models.UniqueConstraint(condition=models.Q(('item_padrao__isnull', False)), fields=('lote', 'item_padrao', 'data'), name='manejo_unico_por_dia'),
        ),
    ]
