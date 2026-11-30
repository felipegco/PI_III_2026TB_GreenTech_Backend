"""AuditoriaService: os services chamam `registrar` dentro da própria transação, então o log
só existe se a operação foi gravada (e some junto se ela for desfeita)."""
from django.forms.models import model_to_dict

from .models import LogAuditoria

Tipo = LogAuditoria.Tipo


def nome_entidade(objeto) -> str:
    """'insumo.Insumo' -> 'insumo' (o nome do model, estável para filtrar)."""
    return objeto._meta.model_name


def foto(objeto) -> dict:
    """Campos do registro como dicionário serializável (FKs viram o id)."""
    return model_to_dict(objeto)


def diferenca(antes: dict, depois: dict) -> tuple[dict, dict]:
    """Só os campos que mudaram, nos dois lados."""
    campos = [c for c in depois if antes.get(c) != depois.get(c)]
    return {c: antes.get(c) for c in campos}, {c: depois.get(c) for c in campos}


def registrar(tipo, usuario, entidade, descricao, *, antes=None, depois=None, detalhes=None, momento=None,
              entidade_tipo=None, entidade_id=None):
    """Grava o log. `entidade` é a instância afetada; para um registro já apagado passe tipo e id."""
    extras = {'data_hora': momento} if momento else {}
    return LogAuditoria.objects.create(
        tipo=tipo,
        usuario=usuario if usuario is not None and usuario.is_authenticated else None,
        entidade_tipo=entidade_tipo or nome_entidade(entidade),
        entidade_id=entidade_id if entidade is None else entidade.pk,
        descricao=str(descricao)[:255],
        antes=antes, depois=depois, detalhes=detalhes,
        **extras,
    )
