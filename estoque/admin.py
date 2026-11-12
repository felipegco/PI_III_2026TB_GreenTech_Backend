from django.contrib import admin
from .models import Estoque, NotaFiscalImportada

admin.site.register(Estoque)


@admin.register(NotaFiscalImportada)
class NotaFiscalImportadaAdmin(admin.ModelAdmin):
    list_display = ('numero', 'serie', 'fornecedor', 'data_emissao', 'valor_total', 'origem', 'importada_em')
    search_fields = ('chave_acesso', 'numero', 'fornecedor', 'cnpj_fornecedor')