from django.db import migrations


def completar_aplicacoes_antigas(apps, schema_editor):
    """Manejos baixados pela rotina antiga: passam a registrar o insumo e a quantidade que saíram do estoque."""
    ManejoExecucao = apps.get_model('lotePlantio', 'ManejoExecucao')
    for manejo in ManejoExecucao.objects.filter(insumo__isnull=True, item_padrao__isnull=False).select_related(
            'item_padrao', 'lote'):
        manejo.insumo_id = manejo.item_padrao.insumo_id
        manejo.quantidade = (manejo.item_padrao.quantidade_por_m2 * manejo.lote.area_m2).quantize(
            manejo.item_padrao.quantidade_por_m2.__class__('0.001'))
        manejo.aplicado_em = manejo.data
        manejo.observacao = 'Baixa automática da rotina diária (antes da confirmação pelo operador).'
        manejo.save(update_fields=['insumo', 'quantidade', 'aplicado_em', 'observacao'])


class Migration(migrations.Migration):
    dependencies = [('lotePlantio', '0006_aplicacao_manejo')]

    operations = [migrations.RunPython(completar_aplicacoes_antigas, migrations.RunPython.noop)]
