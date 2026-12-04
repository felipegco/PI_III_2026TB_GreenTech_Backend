import csv

from django.http import HttpResponse
from django.utils import timezone
from rest_framework.views import APIView

from .geral import montar


class RelatorioGeralView(APIView):
    def get(self, request):
        resposta = HttpResponse(content_type='text/csv; charset=utf-8')
        nome = f'greentech-relatorio-geral-{timezone.localdate():%Y-%m-%d}.csv'
        resposta['Content-Disposition'] = f'attachment; filename="{nome}"'
        resposta.write('﻿')
        escritor = csv.writer(resposta, delimiter=';')
        for bloco in montar(request.user):
            escritor.writerows(bloco)
            escritor.writerow([])
        return resposta
