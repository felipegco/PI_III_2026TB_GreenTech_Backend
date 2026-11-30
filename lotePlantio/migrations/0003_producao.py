import unicodedata
from datetime import timedelta
from decimal import ROUND_FLOOR, Decimal

from django.db import migrations, models

ESTOQUE_DE_MUDAS = ('ES', 'BX', 'DI')


def _sigla(nome):
    letras = ''.join(c for c in unicodedata.normalize('NFKD', nome).encode('ascii', 'ignore').decode().upper()
                     if c.isalpha())
    return (letras[:3] or 'LOT').ljust(3, 'X')


def converter(apps, schema_editor):
    """Lote de estoque de mudas vira insumo "Muda de <cultura>"; lote de plantio ganha área (pela quantidade
    de plantas e o espaçamento da ficha), código, data prevista e produção esperada."""
    Lote = apps.get_model('lotePlantio', 'LotePlantio')
    Estoque = apps.get_model('estoque', 'Estoque')
    Colheita = apps.get_model('colheita', 'Colheita')
    Insumo = apps.get_model('insumo', 'Insumo')
    Movimentacao = apps.get_model('insumo', 'MovimentacaoInsumo')

    for lote in Lote.objects.filter(status__in=ESTOQUE_DE_MUDAS).select_related('cultura_id'):
        if Colheita.objects.filter(lote_id=lote).exists():
            continue
        if lote.quantidade > 0:
            insumo, _ = Insumo.objects.get_or_create(
                nome=f'Muda de {lote.cultura_id.nome_cultura}'[:150],
                defaults={'tipo': 'MU', 'unidade': lote.unidade or 'UN', 'fornecedor': lote.fornecedor})
            insumo.quantidade_atual += Decimal(str(lote.quantidade))
            insumo.save(update_fields=['quantidade_atual'])
            Movimentacao.objects.create(
                insumo_id=insumo, tipo_movimentacao='ENTRADA_MANUAL', quantidade=Decimal(str(lote.quantidade)),
                saldo_apos=insumo.quantidade_atual, motivo=f'Migrado do lote #{lote.pk} (estoque de mudas)')
        Estoque.objects.filter(lote_id=lote).delete()
        lote.delete()

    sequencias = {}
    for lote in Lote.objects.select_related('cultura_id', 'mesa_id').order_by('data_plantio', 'id'):
        cultura, mesa = lote.cultura_id, lote.mesa_id
        plantas = Decimal(str(lote.quantidade or 0))
        if not plantas:
            entrada = Estoque.objects.filter(lote_id=lote, tipo_movimentacao='Entrada').order_by('id').first()
            plantas = Decimal(str(entrada.quantidade)) if entrada else Decimal(1)
        por_m2 = Decimal(10000) / (cultura.espacamento_entre_plantas_cm * cultura.espacamento_entre_linhas_cm)
        area = (plantas / por_m2).quantize(Decimal('0.01'))
        if mesa.area_m2 > 0:
            area = min(area, mesa.area_m2)
        area = max(area, Decimal('0.01'))
        lote.area_m2 = area
        lote.quantidade_plantas_estimada = int((area * por_m2).to_integral_value(ROUND_FLOOR))
        lote.unidade_producao = cultura.unidade_base
        lote.expectativa_producao = (Decimal(lote.quantidade_plantas_estimada) if cultura.unidade_base == 'UN'
                                     else (area * cultura.produtividade_media_kg_m2).quantize(Decimal('0.001')))
        lote.data_prevista_colheita = lote.data_plantio + timedelta(days=max(cultura.tempo_medio_colheita, 1))
        prefixo = f'{_sigla(cultura.nome_cultura)}-{lote.data_plantio.year}-'
        sequencias[prefixo] = sequencias.get(prefixo, 0) + 1
        lote.codigo = f'{prefixo}{sequencias[prefixo]:04d}'
        lote.save()


class Migration(migrations.Migration):
    """Campos novos e conversão dos dados. Os lotes de estoque de mudas convertidos em insumo não voltam ao
    desfazer. A estrutura final fica na 0004 (o Postgres não altera a tabela na transação que apagou linhas)."""

    dependencies = [
        ('lotePlantio', '0002_rotulo_em_cultivo'),
        ('cultura', '0004_ficha_tecnica'),
        ('insumo', '0004_misturas'),
        ('estoque', '0004_nota_fiscal_importada'),
        ('colheita', '0001_initial'),
        ('mesa', '0003_area_m2'),
    ]

    operations = [
        migrations.AddField(model_name='loteplantio', name='codigo', field=models.CharField(max_length=20, null=True)),
        migrations.AddField(model_name='loteplantio', name='area_m2',
                            field=models.DecimalField(decimal_places=2, max_digits=8, null=True)),
        migrations.AddField(model_name='loteplantio', name='data_prevista_colheita', field=models.DateField(null=True)),
        migrations.AddField(model_name='loteplantio', name='quantidade_plantas_estimada',
                            field=models.PositiveIntegerField(null=True)),
        migrations.AddField(model_name='loteplantio', name='expectativa_producao',
                            field=models.DecimalField(decimal_places=3, max_digits=12, null=True)),
        migrations.AddField(model_name='loteplantio', name='unidade_producao',
                            field=models.CharField(choices=[('KG', 'Quilo'), ('UN', 'Unidade')], max_length=2,
                                                   null=True)),
        migrations.AddField(model_name='loteplantio', name='observacoes', field=models.TextField(blank=True, default='')),
        migrations.RunPython(converter, migrations.RunPython.noop),
    ]
