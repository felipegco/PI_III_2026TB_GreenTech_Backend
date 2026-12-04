
from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):
    dependencies = [
        ('funcionarios', '0004_criar_cargos_padrao'),
        ('lotePlantio', '0004_producao_estrutura'),
    ]

    operations = [
        migrations.AddField(
            model_name='loteplantio',
            name='perda_acumulada',
            field=models.DecimalField(decimal_places=3, default=0, max_digits=12),
        ),
        migrations.CreateModel(
            name='PerdaProducao',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('quantidade', models.DecimalField(decimal_places=3, max_digits=12)),
                ('unidade', models.CharField(choices=[('KG', 'kg'), ('UN', 'plantas')], max_length=2)),
                ('quantidade_base', models.DecimalField(decimal_places=3, max_digits=12)),
                ('motivo', models.CharField(choices=[('PRAGA', 'Praga'), ('DOENCA', 'Doença'), ('CLIMA', 'Clima'), ('MANUSEIO', 'Manuseio'), ('IRRIGACAO', 'Irrigação'), ('OUTRO', 'Outro')], db_index=True, max_length=10)),
                ('descricao', models.TextField(blank=True, default='')),
                ('data', models.DateField(db_index=True)),
                ('registrada_em', models.DateTimeField(auto_now_add=True)),
                ('funcionario', models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, to='funcionarios.funcionario')),
                ('lote', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name='perdas', to='lotePlantio.loteplantio')),
            ],
            options={
                'db_table': 'perda_producao',
                'ordering': ['-data', '-id'],
            },
        ),
    ]
