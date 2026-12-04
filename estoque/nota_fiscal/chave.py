import re
from dataclasses import dataclass

from .comum import so_digitos

PADRAO = re.compile(r"(?<!\d)(\d{4}(?:\s+\d{4}){10}|\d{44})(?!\d)")


def digito_verificador(chave43: str) -> int:
    soma = sum(int(d) * (2 + i % 8) for i, d in enumerate(reversed(chave43)))
    resto = soma % 11
    return 0 if resto < 2 else 11 - resto


@dataclass
class Chave:
    numero: str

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
    candidatas = [Chave(so_digitos(m.group(1))) for m in PADRAO.finditer(texto or "")]
    validas = [c for c in candidatas if c.valida]
    return (validas or candidatas or [None])[0]
