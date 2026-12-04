
from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):
    dependencies = [
        ('funcionarios', '0004_criar_cargos_padrao'),
        ('estoque', '0003_padroniza_tipo_entrada'),
    ]

    operations = [
        migrations.CreateModel(
            name='NotaFiscalImportada',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('chave_acesso', models.CharField(blank=True, max_length=44, null=True, unique=True)),
                ('numero', models.CharField(blank=True, max_length=20)),
                ('serie', models.CharField(blank=True, max_length=5)),
                ('cnpj_fornecedor', models.CharField(blank=True, max_length=14)),
                ('fornecedor', models.CharField(blank=True, max_length=150)),
                ('data_emissao', models.DateField(blank=True, null=True)),
                ('valor_total', models.DecimalField(blank=True, decimal_places=2, max_digits=12, null=True)),
                ('origem', models.CharField(choices=[('xml', 'XML da NF-e'), ('danfe', 'PDF (DANFE)'), ('texto', 'PDF (leitura aproximada)'), ('manual', 'Digitada')], default='manual', max_length=10)),
                ('importada_em', models.DateTimeField(auto_now_add=True)),
                ('funcionario', models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, to='funcionarios.funcionario')),
            ],
            options={
                'db_table': 'nota_fiscal_importada',
                'ordering': ['-importada_em'],
            },
        ),
    ]
