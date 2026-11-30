from django.core.management.base import BaseCommand

from lotePlantio.services import rotina_diaria


class Command(BaseCommand):
    help = ('Rotina diária da produção (idempotente): marca como "pronto para colher" os lotes que chegaram à data '
            'prevista e informa os manejos que esperam confirmação do operador (nada é baixado do estoque).')

    def handle(self, *args, **opts):
        resultado = rotina_diaria()
        self.stdout.write(self.style.SUCCESS(
            f'{len(resultado["prontos"])} lotes prontos para colher; {resultado["manejos_pendentes"]} manejos '
            f'esperando o operador ({resultado["manejos_atrasados"]} atrasados).'))
