from django.contrib import admin

from .models import LogAuditoria


@admin.register(LogAuditoria)
class LogAuditoriaAdmin(admin.ModelAdmin):
    """Somente leitura: o log não se edita nem se apaga, nem pelo admin."""
    list_display = ('data_hora', 'usuario', 'tipo', 'entidade_tipo', 'entidade_id', 'descricao')
    list_filter = ('tipo', 'entidade_tipo')
    search_fields = ('descricao',)

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False
