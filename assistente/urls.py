from django.urls import path

from .views import ChatAssistenteView

urlpatterns = [
    path('ia/chat-assistant/', ChatAssistenteView.as_view(), name='ia-chat-assistant'),
]
