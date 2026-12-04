
from django.db import migrations, models
import django.db.models.deletion
import django.utils.timezone


class Migration(migrations.Migration):
    dependencies = [
        ('lotePlantio', '0004_producao_estrutura'),
        ('cultura', '0005_unidade_venda'),
        ('colheita', '0002_colheita_decimal'),
    ]

    operations = [
        migrations.AddField(
            model_name='colheita',
            name='quantidade_unidades',
            field=models.DecimalField(blank=True, decimal_places=3, max_digits=12, null=True),
        ),
        migrations.AddField(
            model_name='colheita',
            name='unidade_venda',
            field=models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, to='cultura.unidadevenda'),
        ),
        migrations.CreateModel(
            name='OrdemColheita',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('data_prevista', models.DateField(db_index=True)),
                ('status', models.CharField(choices=[('PENDENTE', 'Pendente'), ('REALIZADA', 'Realizada'), ('CANCELADA', 'Cancelada')], db_index=True, default='PENDENTE', max_length=10)),
                ('criada_em', models.DateTimeField(default=django.utils.timezone.now)),
                ('encerrada_em', models.DateTimeField(blank=True, null=True)),
                ('esperado', models.DecimalField(blank=True, decimal_places=3, max_digits=12, null=True)),
                ('colhido', models.DecimalField(blank=True, decimal_places=3, max_digits=12, null=True)),
                ('perda', models.DecimalField(blank=True, decimal_places=3, max_digits=12, null=True)),
                ('perda_pct', models.DecimalField(blank=True, decimal_places=2, max_digits=6, null=True)),
                ('observacao', models.TextField(blank=True, default='')),
                ('lote', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name='ordens_colheita', to='lotePlantio.loteplantio')),
            ],
            options={
                'db_table': 'ordem_colheita',
                'ordering': ['data_prevista', 'id'],
            },
        ),
        migrations.AddField(
            model_name='colheita',
            name='ordem',
            field=models.ForeignKey(null=True, on_delete=django.db.models.deletion.PROTECT, related_name='colheitas', to='colheita.ordemcolheita'),
        ),
        migrations.AddConstraint(
            model_name='ordemcolheita',
            constraint=models.UniqueConstraint(condition=models.Q(('status', 'PENDENTE')), fields=('lote',), name='uma_ordem_pendente_por_lote'),
        ),
    ]
