from django.urls import path

from .views import RelatorioGeralView

urlpatterns = [
    path('relatorios/geral/', RelatorioGeralView.as_view(), name='relatorio-geral'),
]
