from django.urls import path, include
from rest_framework.routers import DefaultRouter
from .views import ColheitaViewSet, OrdemColheitaViewSet


router = DefaultRouter()
router.register(r'colheita', ColheitaViewSet)
router.register(r'ordens-colheita', OrdemColheitaViewSet)

urlpatterns = [
    path('', include(router.urls)),
]