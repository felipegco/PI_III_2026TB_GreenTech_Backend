from django.urls import path, include
from rest_framework.routers import DefaultRouter
from .views import (CapacidadeView, DisponibilidadeView, LotePlantioViewSet, PerdaProducaoViewSet, PreviaAplicacaoView,
                    PreviaPlantioView, PrevisaoSafraView, ResumoProducaoView)

router = DefaultRouter()
router.register(r'lotes', LotePlantioViewSet)
router.register(r'perdas', PerdaProducaoViewSet)

urlpatterns = [
    path('producao/preview/', PreviaPlantioView.as_view(), name='producao-preview'),
    path('producao/previa-aplicacao/', PreviaAplicacaoView.as_view(), name='producao-previa-aplicacao'),
    path('producao/resumo/', ResumoProducaoView.as_view(), name='producao-resumo'),
    path('producao/previsao-safra/', PrevisaoSafraView.as_view(), name='producao-previsao-safra'),
    path('producao/disponibilidade/', DisponibilidadeView.as_view(), name='producao-disponibilidade'),
    path('estrutura/capacidade/', CapacidadeView.as_view(), name='estrutura-capacidade'),
    path('', include(router.urls)),
]