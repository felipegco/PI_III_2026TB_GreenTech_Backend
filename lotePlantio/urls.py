from django.urls import path, include
from rest_framework.routers import DefaultRouter
from .views import CapacidadeView, LotePlantioViewSet, PerdaProducaoViewSet, PreviaPlantioView, ResumoProducaoView

router = DefaultRouter()
router.register(r'lotes', LotePlantioViewSet)
router.register(r'perdas', PerdaProducaoViewSet)

urlpatterns = [
    path('producao/preview/', PreviaPlantioView.as_view(), name='producao-preview'),
    path('producao/resumo/', ResumoProducaoView.as_view(), name='producao-resumo'),
    path('estrutura/capacidade/', CapacidadeView.as_view(), name='estrutura-capacidade'),
    path('', include(router.urls)),
]