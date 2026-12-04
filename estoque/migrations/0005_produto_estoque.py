
from django.db import migrations, models
import django.db.models.deletion
import django.utils.timezone


class Migration(migrations.Migration):
    dependencies = [
        ('funcionarios', '0004_criar_cargos_padrao'),
        ('cultura', '0005_unidade_venda'),
        ('colheita', '0003_ordem_colheita'),
        ('estoque', '0004_nota_fiscal_importada'),
    ]

    operations = [
        migrations.CreateModel(
            name='ProdutoEstoque',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('saldo', models.DecimalField(decimal_places=3, default=0, max_digits=12)),
                ('cultura', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name='produtos_estoque', to='cultura.cultura')),
                ('unidade_venda', models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, to='cultura.unidadevenda')),
            ],
            options={
                'db_table': 'produto_estoque',
            },
        ),
        migrations.CreateModel(
            name='MovimentoProduto',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('tipo', models.CharField(choices=[('ENTRADA_COLHEITA', 'Entrada da colheita'), ('SAIDA_VENDA', 'Venda'), ('SAIDA_PERDA', 'Perda pós-colheita'), ('ESTORNO', 'Estorno')], max_length=20)),
                ('quantidade', models.DecimalField(decimal_places=3, max_digits=12)),
                ('saldo_apos', models.DecimalField(decimal_places=3, max_digits=12)),
                ('justificativa', models.TextField(blank=True, default='')),
                ('data_hora', models.DateTimeField(db_index=True, default=django.utils.timezone.now)),
                ('colheita', models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name='movimentos_produto', to='colheita.colheita')),
                ('estorno_de', models.OneToOneField(blank=True, null=True, on_delete=django.db.models.deletion.RESTRICT, related_name='estornado_por', to='estoque.movimentoproduto')),
                ('funcionario', models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, to='funcionarios.funcionario')),
                ('produto', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name='movimentos', to='estoque.produtoestoque')),
            ],
            options={
                'db_table': 'movimento_produto',
                'ordering': ['-data_hora', '-id'],
            },
        ),
        migrations.AddConstraint(
            model_name='produtoestoque',
            constraint=models.UniqueConstraint(fields=('cultura', 'unidade_venda'), name='produto_unico_por_embalagem'),
        ),
        migrations.AddConstraint(
            model_name='produtoestoque',
            constraint=models.UniqueConstraint(condition=models.Q(('unidade_venda__isnull', True)), fields=('cultura',), name='produto_a_granel_unico'),
        ),
    ]
