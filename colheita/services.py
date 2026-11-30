"""ColheitaService. Por enquanto a colheita encerra o lote; ordens e colheitas parciais vêm na próxima fase."""
from decimal import Decimal

from django.db import transaction
from django.utils import timezone

from auditoria import services as auditoria
from funcionarios.models import Funcionario
from GrennTech_backend.regras import RegraDeNegocio
from insumo import services as estoque
from lotePlantio.models import STATUS_EM_CULTIVO, LotePlantio
from .models import Colheita


@transaction.atomic
def registrar_colheita(lote: LotePlantio, quantidade_colhida, *, usuario, data=None, observacao='') -> Colheita:
    lote = LotePlantio.objects.select_for_update().get(pk=lote.pk)
    if lote.status not in STATUS_EM_CULTIVO:
        raise RegraDeNegocio(f'O lote {lote.codigo} não está em cultivo ({lote.get_status_display()}).')
    colhido = estoque.decimal(quantidade_colhida, 'quantidade colhida')
    if colhido < 0:
        raise RegraDeNegocio('A quantidade colhida não pode ser negativa.')
    data = data or timezone.localdate()
    if data < lote.data_plantio:
        raise RegraDeNegocio('A colheita não pode ser anterior ao plantio.')

    perda = max(lote.expectativa_producao - colhido, Decimal(0))
    colheita = Colheita.objects.create(
        lote_id=lote, funcionario_id=Funcionario.do_usuario(usuario) if usuario is not None else None,
        data_colheita=data, quantidade_colhida=colhido, quantidade_perda=perda, observacao=observacao or '',
    )
    lote.status = LotePlantio.StatusPlantio.COLHIDO
    lote.save(update_fields=['status'])
    unidade = lote.get_unidade_producao_display().lower()
    percentual = (perda / lote.expectativa_producao * 100).quantize(Decimal('0.1')) if lote.expectativa_producao else 0
    auditoria.registrar(
        auditoria.Tipo.COLHEITA, usuario, colheita,
        f'Colheu {estoque.formatar(colhido)} ({unidade}) do lote {lote.codigo}; perda calculada de {percentual}%',
        detalhes={'lote': lote.codigo, 'esperado': lote.expectativa_producao, 'colhido': colhido, 'perda': perda,
                  'perda_pct': percentual, 'unidade': lote.unidade_producao},
    )
    return colheita
