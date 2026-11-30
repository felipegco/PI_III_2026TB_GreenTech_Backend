import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [('lotePlantio', '0003_producao')]

    operations = [
        migrations.AlterField(model_name='loteplantio', name='codigo',
                              field=models.CharField(max_length=20, unique=True)),
        migrations.AlterField(model_name='loteplantio', name='area_m2',
                              field=models.DecimalField(decimal_places=2, max_digits=8)),
        migrations.AlterField(model_name='loteplantio', name='data_prevista_colheita',
                              field=models.DateField(db_index=True)),
        migrations.AlterField(model_name='loteplantio', name='quantidade_plantas_estimada',
                              field=models.PositiveIntegerField()),
        migrations.AlterField(model_name='loteplantio', name='expectativa_producao',
                              field=models.DecimalField(decimal_places=3, max_digits=12)),
        migrations.AlterField(model_name='loteplantio', name='unidade_producao',
                              field=models.CharField(choices=[('KG', 'Quilo'), ('UN', 'Unidade')], max_length=2)),
        migrations.RemoveField(model_name='loteplantio', name='quantidade'),
        migrations.RemoveField(model_name='loteplantio', name='unidade'),
        migrations.RemoveField(model_name='loteplantio', name='fornecedor'),
        migrations.RemoveField(model_name='loteplantio', name='validade'),
        migrations.AlterField(model_name='loteplantio', name='data_plantio', field=models.DateField(db_index=True)),
        migrations.AlterField(
            model_name='loteplantio', name='status',
            field=models.CharField(choices=[('AT', 'Em cultivo'), ('PR', 'Pronto para colher'), ('CO', 'Colhido'),
                                            ('PE', 'Perdido')], db_index=True, default='AT', max_length=2)),
        migrations.AlterField(model_name='loteplantio', name='cultura_id',
                              field=models.ForeignKey(on_delete=django.db.models.deletion.PROTECT,
                                                      related_name='lotes_plantio', to='cultura.cultura')),
        migrations.AlterField(model_name='loteplantio', name='mesa_id',
                              field=models.ForeignKey(on_delete=django.db.models.deletion.PROTECT,
                                                      related_name='lotes_plantio', to='mesa.mesa')),
        migrations.AlterModelOptions(name='loteplantio', options={'ordering': ['data_prevista_colheita', 'id']}),
        migrations.CreateModel(
            name='ManejoExecucao',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('data', models.DateField()),
                ('executado_em', models.DateTimeField(auto_now_add=True)),
                ('item_padrao', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name='execucoes',
                                                  to='cultura.culturainsumopadrao')),
                ('lote', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='manejos',
                                           to='lotePlantio.loteplantio')),
            ],
            options={'db_table': 'manejo_execucao'},
        ),
        migrations.AddConstraint(
            model_name='manejoexecucao',
            constraint=models.UniqueConstraint(fields=('lote', 'item_padrao', 'data'), name='manejo_unico_por_dia'),
        ),
    ]
