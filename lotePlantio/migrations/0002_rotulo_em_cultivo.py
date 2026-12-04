
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ('lotePlantio', '0001_initial'),
    ]

    operations = [
        migrations.AlterField(
            model_name='loteplantio',
            name='status',
            field=models.CharField(choices=[('ES', 'Em Estoque'), ('BX', 'Estoque Baixo'), ('DI', 'Disponível'), ('AT', 'Em cultivo'), ('CO', 'Colhido'), ('PE', 'Perdido')], default='DI', max_length=2),
        ),
    ]
