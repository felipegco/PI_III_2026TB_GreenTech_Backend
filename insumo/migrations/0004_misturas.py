import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [('insumo', '0003_movimentacao_imutavel')]

    operations = [
        migrations.AlterField(
            model_name='insumo', name='tipo',
            field=models.CharField(choices=[('FE', 'Fertilizante'), ('DF', 'Defensivo agrícola'), ('SB', 'Substrato'),
                                            ('MU', 'Muda ou semente'), ('MI', 'Mistura (receita)'), ('OU', 'Outro')],
                                   default='OU', max_length=2),
        ),
        migrations.CreateModel(
            name='InsumoComponente',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('quantidade_por_unidade', models.DecimalField(decimal_places=4, max_digits=12)),
                ('componente', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT,
                                                 related_name='usado_em_misturas', to='insumo.insumo')),
                ('mistura', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE,
                                              related_name='componentes', to='insumo.insumo')),
            ],
            options={'db_table': 'insumo_componente'},
        ),
        migrations.AddConstraint(
            model_name='insumocomponente',
            constraint=models.UniqueConstraint(fields=('mistura', 'componente'), name='componente_unico_na_mistura'),
        ),
    ]
