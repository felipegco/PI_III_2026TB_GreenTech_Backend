from django.contrib import admin
from django.urls import path, include

urlpatterns = [
    path('admin/', admin.site.urls),
    path('api/', include('colheita.urls')),
    path('api/', include('cultura.urls')),
    path('api/', include('estoque.urls')),
    path('api/', include('estufa.urls')),
    path('api/', include('funcionarios.urls')),
    path('api/', include('insumo.urls')),
    path('api/', include('lotePlantio.urls')),
    path('api/', include('mesa.urls')),
    path('api/', include('registroClima.urls')),
    path('api/', include('alerta.urls')),
    path('api/', include('configuracao.urls')),
    path('api/', include('auditoria.urls')),
    path('api/', include('assistente.urls')),
    path('api/', include('relatorios.urls')),
]