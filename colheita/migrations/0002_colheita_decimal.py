import django.db.models.deletion
import django.utils.timezone
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('colheita', '0001_initial'),
        ('lotePlantio', '0004_producao_estrutura'),
        ('funcionarios', '0001_initial'),
    ]

    operations = [
        migrations.AlterModelOptions(name='colheita', options={'ordering': ['-data_colheita', '-id']}),
        migrations.AlterField(model_name='colheita', name='quantidade_colhida',
                              field=models.DecimalField(decimal_places=3, max_digits=12)),
        migrations.AlterField(model_name='colheita', name='quantidade_perda',
                              field=models.DecimalField(decimal_places=3, default=0, max_digits=12)),
        migrations.AlterField(model_name='colheita', name='data_colheita',
                              field=models.DateField(default=django.utils.timezone.localdate)),
        migrations.AlterField(model_name='colheita', name='lote_id',
                              field=models.ForeignKey(on_delete=django.db.models.deletion.PROTECT,
                                                      to='lotePlantio.loteplantio')),
        migrations.AlterField(model_name='colheita', name='funcionario_id',
                              field=models.ForeignKey(blank=True, null=True,
                                                      on_delete=django.db.models.deletion.SET_NULL,
                                                      to='funcionarios.funcionario')),
        migrations.AddField(model_name='colheita', name='observacao', field=models.TextField(blank=True, default='')),
    ]
