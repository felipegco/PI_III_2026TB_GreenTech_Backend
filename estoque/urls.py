from django.urls import path, include
from rest_framework.routers import DefaultRouter
from .views import (ConfirmarLoteNfView, EstoqueViewSet, MovimentoProdutoViewSet, OcrNotaFiscalView,
                    ProdutoEstoqueViewSet)
from insumo.views import PrevisaoEstoqueView

router = DefaultRouter()
router.register(r'estoque', EstoqueViewSet)
router.register(r'produtos-estoque', ProdutoEstoqueViewSet)
router.register(r'movimentos-produto', MovimentoProdutoViewSet)

urlpatterns = [
    path('estoque/ocr-nota-fiscal/', OcrNotaFiscalView.as_view(), name='estoque-ocr-nota-fiscal'),
    path('estoque/confirmar-lote-nf/', ConfirmarLoteNfView.as_view(), name='estoque-confirmar-lote-nf'),
    path('estoque/previsao-prophet/', PrevisaoEstoqueView.as_view(), name='estoque-previsao-prophet'),
    path('', include(router.urls)),
]