from django.core.management.base import BaseCommand

from lotePlantio.services import rotina_diaria


class Command(BaseCommand):
    help = ('Rotina diária da produção (idempotente): baixa os manejos vencidos dos lotes em cultivo e marca '
            'como "pronto para colher" os lotes que chegaram à data prevista.')

    def handle(self, *args, **opts):
        resultado = rotina_diaria()
        self.stdout.write(self.style.SUCCESS(
            f'{len(resultado["feitas"])} manejos baixados, {len(resultado["prontos"])} lotes prontos para colher.'))
        for pendente in resultado['pendentes']:
            self.stdout.write(self.style.WARNING(
                f'Manejo pendente do lote {pendente["lote"]} ({pendente["insumo"]}, {pendente["data"]:%d/%m}): '
                f'{pendente["erro"]}'))
