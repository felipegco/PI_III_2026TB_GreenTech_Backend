from datetime import date, datetime
from decimal import Decimal, InvalidOperation

from django.utils import timezone
from django.utils.dateparse import parse_date, parse_datetime

UNIDADES = {'KG': 'kg', 'UN': 'un'}


def numero(valor, casas=3):
    if valor in (None, ''):
        return ''
    try:
        decimal = round(Decimal(str(valor)), casas)
    except (InvalidOperation, ValueError):
        return str(valor)
    texto = f'{decimal:f}'
    if '.' in texto:
        texto = texto.rstrip('0').rstrip('.')
    return texto.replace('.', ',')


def percentual(fracao):
    return numero(Decimal(str(fracao)) * 100, 1) if fracao not in (None, '') else ''


def data(valor):
    if not valor:
        return ''
    if isinstance(valor, datetime):
        return timezone.localtime(valor).strftime('%d/%m/%Y') if timezone.is_aware(valor) else valor.strftime('%d/%m/%Y')
    if isinstance(valor, date):
        return valor.strftime('%d/%m/%Y')
    convertida = parse_datetime(str(valor)) or parse_date(str(valor)[:10])
    return data(convertida) if convertida else str(valor)


def data_hora(valor):
    if not valor:
        return ''
    convertida = valor if isinstance(valor, datetime) else parse_datetime(str(valor).replace(' ', 'T', 1))
    if convertida is None:
        return data(valor)
    if timezone.is_aware(convertida):
        convertida = timezone.localtime(convertida)
    return convertida.strftime('%d/%m/%Y %H:%M')


def sim_nao(valor):
    return 'Sim' if valor else 'Não'


def unidade(codigo):
    return UNIDADES.get(codigo, codigo or '')
