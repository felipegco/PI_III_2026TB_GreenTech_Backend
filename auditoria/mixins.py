from django.db import transaction

from . import services


class AuditoriaCadastroMixin:
    """Para ModelViewSets de cadastro: criação, edição e exclusão viram log com o antes e o depois."""

    def _rotulo(self, objeto):
        return f'{objeto._meta.verbose_name} "{objeto}"'

    @transaction.atomic
    def perform_create(self, serializer):
        objeto = serializer.save()
        services.registrar(services.Tipo.ALTERACAO_CADASTRO, self.request.user, objeto,
                           f'Cadastrou {self._rotulo(objeto)}', depois=services.foto(objeto),
                           detalhes={'acao': 'criou'})

    @transaction.atomic
    def perform_update(self, serializer):
        antes = services.foto(serializer.instance)
        objeto = serializer.save()
        antes, depois = services.diferenca(antes, services.foto(objeto))
        if depois:
            services.registrar(services.Tipo.ALTERACAO_CADASTRO, self.request.user, objeto,
                               f'Alterou {self._rotulo(objeto)}', antes=antes, depois=depois,
                               detalhes={'acao': 'alterou', 'campos': list(depois)})

    @transaction.atomic
    def perform_destroy(self, instance):
        antes, rotulo = services.foto(instance), self._rotulo(instance)
        entidade_tipo, entidade_id = services.nome_entidade(instance), instance.pk
        instance.delete()
        services.registrar(services.Tipo.ALTERACAO_CADASTRO, self.request.user, None, f'Excluiu {rotulo}',
                           antes=antes, detalhes={'acao': 'excluiu'},
                           entidade_tipo=entidade_tipo, entidade_id=entidade_id)
