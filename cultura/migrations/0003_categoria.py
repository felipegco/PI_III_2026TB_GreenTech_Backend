
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ('cultura', '0002_rename_obsersvacoes_cultura_observacoes_and_more'),
    ]

    operations = [
        migrations.AddField(
            model_name='cultura',
            name='categoria',
            field=models.CharField(choices=[('folhosa', 'Folhosa'), ('frutifera', 'Frutífera'), ('erva', 'Erva'), ('hortalica_fruto', 'Hortaliça de fruto'), ('outra', 'Outra')], default='outra', max_length=20),
        ),
    ]
