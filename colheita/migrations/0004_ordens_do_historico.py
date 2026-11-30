from decimal import Decimal

from django.db import migrations
from django.db.models import Sum


def criar_ordens(apps, schema_editor):
    """Colheitas antigas ganham uma ordem já realizada (perda = esperado − colhido); lotes prontos, uma aberta."""
    Lote = apps.get_model('lotePlantio', 'LotePlantio')
    Ordem = apps.get_model('colheita', 'OrdemColheita')
    Colheita = apps.get_model('colheita', 'Colheita')
    for lote in Lote.objects.filter(colheita__isnull=False, colheita__ordem__isnull=True).distinct():
        colheitas = Colheita.objects.filter(lote_id=lote, ordem__isnull=True)
        colhido = colheitas.aggregate(total=Sum('quantidade_colhida'))['total'] or Decimal(0)
        perda = max(lote.expectativa_producao - colhido, Decimal(0))
        ultima = colheitas.order_by('-data_colheita').first()
        ordem = Ordem.objects.create(
            lote=lote, data_prevista=lote.data_prevista_colheita, status='REALIZADA', esperado=lote.expectativa_producao,
            colhido=colhido, perda=perda,
            perda_pct=(perda * 100 / lote.expectativa_producao).quantize(Decimal('0.01')) if lote.expectativa_producao else 0,
        )
        Ordem.objects.filter(pk=ordem.pk).update(encerrada_em=ordem.criada_em.replace(
            year=ultima.data_colheita.year, month=ultima.data_colheita.month, day=ultima.data_colheita.day))
        colheitas.update(ordem=ordem)
    for lote in Lote.objects.filter(status='PR').exclude(ordens_colheita__status='PENDENTE'):
        Ordem.objects.create(lote=lote, data_prevista=lote.data_prevista_colheita)


def remover_ordens(apps, schema_editor):
    Colheita = apps.get_model('colheita', 'Colheita')
    Colheita.objects.update(ordem=None)
    apps.get_model('colheita', 'OrdemColheita').objects.all().delete()


class Migration(migrations.Migration):

    dependencies = [
        ('colheita', '0003_ordem_colheita'),
        ('lotePlantio', '0005_perda_producao'),
    ]

    operations = [migrations.RunPython(criar_ordens, remover_ordens)]
