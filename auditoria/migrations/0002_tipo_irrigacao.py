
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ('auditoria', '0001_initial'),
    ]

    operations = [
        migrations.AlterField(
            model_name='logauditoria',
            name='tipo',
            field=models.CharField(choices=[('ENTRADA_NOTA', 'Entrada por nota fiscal'), ('ENTRADA_MANUAL', 'Entrada manual'), ('BAIXA_AUTOMATICA', 'Baixa automática'), ('SAIDA_MANUAL', 'Saída manual'), ('PERDA_INSUMO', 'Perda de insumo'), ('AJUSTE', 'Ajuste de inventário'), ('ESTORNO', 'Estorno'), ('PLANTIO', 'Plantio'), ('COLHEITA', 'Colheita'), ('PERDA', 'Perda na produção'), ('CONVERSAO_VENDA', 'Venda de produto'), ('ALERTA', 'Alerta'), ('IRRIGACAO', 'Acionamento de irrigação'), ('ALTERACAO_CADASTRO', 'Alteração de cadastro')], db_index=True, max_length=20),
        ),
    ]
