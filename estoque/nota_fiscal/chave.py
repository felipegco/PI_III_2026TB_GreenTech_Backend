"""Chave de acesso da NF-e: 44 dígitos que identificam a nota em todo o país.

Layout: UF(2) AAMM(4) CNPJ(14) modelo(2) série(3) número(9) forma de emissão(1) código(8) DV(1).
O DV é módulo 11 com pesos 2 a 9 da direita para a esquerda.
"""
import re
from dataclasses import dataclass

from .comum import so_digitos

# 11 grupos de 4 dígitos separados por espaço/quebra de linha, ou os 44 dígitos colados
PADRAO = re.compile(r"(?<!\d)(\d{4}(?:\s+\d{4}){10}|\d{44})(?!\d)")


def digito_verificador(chave43: str) -> int:
    soma = sum(int(d) * (2 + i % 8) for i, d in enumerate(reversed(chave43)))
    resto = soma % 11
    return 0 if resto < 2 else 11 - resto


@dataclass
class Chave:
    numero: str  # os 44 dígitos

    @property
    def valida(self) -> bool:
        return len(self.numero) == 44 and digito_verificador(self.numero[:43]) == int(self.numero[43])

    @property
    def ano_mes(self) -> str:
        return f"20{self.numero[2:4]}-{self.numero[4:6]}"

    @property
    def cnpj(self) -> str:
        return self.numero[6:20]

    @property
    def modelo(self) -> str:
        return self.numero[20:22]

    @property
    def serie(self) -> str:
        return str(int(self.numero[22:25]))

    @property
    def numero_nota(self) -> str:
        return str(int(self.numero[25:34]))


def encontrar(texto: str) -> Chave | None:
    """Primeira sequência de 44 dígitos do texto; prefere uma com DV válido se houver mais de uma."""
    candidatas = [Chave(so_digitos(m.group(1))) for m in PADRAO.finditer(texto or "")]
    validas = [c for c in candidatas if c.valida]
    return (validas or candidatas or [None])[0]
