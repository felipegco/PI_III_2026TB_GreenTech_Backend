from django.db import migrations


def pronto_volta_a_em_cultivo(apps, schema_editor):
    """"Pronto para colher" passou a ser calculado pela data prevista; o status gravado volta a "em cultivo"."""
    apps.get_model('lotePlantio', 'LotePlantio').objects.filter(status='PR').update(status='AT')


class Migration(migrations.Migration):
    dependencies = [('lotePlantio', '0007_manejos_da_rotina')]

    operations = [migrations.RunPython(pronto_volta_a_em_cultivo, migrations.RunPython.noop)]
