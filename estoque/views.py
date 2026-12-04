from datetime import date

from rest_framework import mixins, status, viewsets
from rest_framework.decorators import action
from rest_framework.views import APIView
from rest_framework.parsers import MultiPartParser, FormParser
from rest_framework.response import Response
from django.db import IntegrityError, transaction

from django.utils.dateparse import parse_date

from auditoria import services as auditoria
from funcionarios.models import Funcionario
from GrennTech_backend.regras import RegraDeNegocio
from insumo import services as estoque
from insumo.models import Insumo
from . import services as produto_estoque
from .models import Estoque, MovimentoProduto, NotaFiscalImportada, ProdutoEstoque
from .serializers import (EstoqueSerializer, MovimentoProdutoSerializer, ProdutoEstoqueSerializer,
                          SaidaProdutoSerializer)
from .nota_fiscal import NotaFiscalErro, ler_nota
from .rascunho import RascunhoNotaBuilder


class EstoqueViewSet(viewsets.ReadOnlyModelViewSet):
    """Obsoleto (somente leitura): histórico antigo de movimentações de lote. O lote deixou de ser
    estoque; o produto colhido ganha estoque próprio na fase de colheita."""
    queryset = Estoque.objects.all().order_by('-data_movimentacao')
    serializer_class = EstoqueSerializer


class ProdutoEstoqueViewSet(viewsets.ReadOnlyModelViewSet):
    """Saldo do produto colhido por cultura e embalagem (?cultura=&com_saldo=1)."""
    serializer_class = ProdutoEstoqueSerializer
    queryset = ProdutoEstoque.objects.all()

    def get_queryset(self):
        p = self.request.query_params
        queryset = ProdutoEstoque.objects.select_related('cultura', 'unidade_venda').order_by(
            'cultura__nome_cultura', 'unidade_venda__quantidade_base')
        if p.get('cultura'):
            queryset = queryset.filter(cultura=p['cultura'])
        if p.get('com_saldo') in ('1', 'true'):
            queryset = queryset.filter(saldo__gt=0)
        return queryset


class MovimentoProdutoViewSet(mixins.CreateModelMixin, viewsets.ReadOnlyModelViewSet):
    """Histórico do produto colhido (?produto=&cultura=&tipo=&inicio=&fim=). POST registra venda ou perda
    pós-colheita; POST {id}/estornar/ desfaz uma saída."""
    serializer_class = MovimentoProdutoSerializer
    queryset = MovimentoProduto.objects.all()

    def get_queryset(self):
        p = self.request.query_params
        queryset = MovimentoProduto.objects.select_related('produto__cultura', 'produto__unidade_venda', 'funcionario',
                                                           'colheita__lote_id', 'estornado_por')
        for parametro, campo in (('produto', 'produto'), ('cultura', 'produto__cultura')):
            if p.get(parametro):
                queryset = queryset.filter(**{campo: p[parametro]})
        if p.get('tipo'):
            queryset = queryset.filter(tipo__in=p['tipo'].split(','))
        if parse_date(p.get('inicio') or ''):
            queryset = queryset.filter(data_hora__date__gte=p['inicio'])
        if parse_date(p.get('fim') or ''):
            queryset = queryset.filter(data_hora__date__lte=p['fim'])
        return queryset

    def create(self, request, *args, **kwargs):
        entrada = SaidaProdutoSerializer(data=request.data)
        entrada.is_valid(raise_exception=True)
        d = entrada.validated_data
        movimento = produto_estoque.registrar_saida(d['produto'], d['quantidade'], tipo=d['tipo'],
                                                    usuario=request.user, justificativa=d['justificativa'])
        return Response(self.get_serializer(movimento).data, status=status.HTTP_201_CREATED)

    @action(detail=True, methods=['post'])
    def estornar(self, request, pk=None):
        estorno = produto_estoque.estornar(self.get_object(), usuario=request.user, motivo=request.data.get('motivo', ''))
        return Response(self.get_serializer(estorno).data, status=status.HTTP_201_CREATED)


class OcrNotaFiscalView(APIView):
    """
    POST /api/estoque/ocr-nota-fiscal/  (multipart, campo "documento")

    Lê a NF-e e devolve os dados para o usuário revisar antes de lançar no estoque:

        {
            "origem": "xml" | "danfe" | "texto",   # qual leitura foi usada (ver estoque/nota_fiscal)
            "chaveAcesso": "3526...", "numero": "1234", "serie": "1", "dataEmissao": "2026-09-15",
            "fornecedor": "...", "cnpjFornecedor": "12345678000199", "valorTotal": 400.0,
            "itens": [{"codigo", "descricao", "ncm", "unidade", "quantidade", "valorUnitario", "valor", "conferir"?}],
            "avisos": ["..."]                      # o que o usuário deve conferir
        }

    Cada item vem com "insumoSugerido" ({id, nome, unidade, similaridade} ou null). Com sugestão, a descrição
    passa a ser o nome do insumo cadastrado e a original fica em "descricaoNota". Item em embalagem com
    conteúdo na descrição ("SC 25 KG") é convertido para kg ou L e guarda "quantidadeNota" e "unidadeNota".

    - XML da NF-e: leitura exata.
    - PDF do DANFE: leitura pela posição das palavras; se a tabela de produtos não for
      reconhecida, cai para a leitura aproximada por regex.
    - 409 se a nota já foi importada; 422 se o arquivo não puder ser lido.

    A sugestão não grava nada: o usuário revisa e decide na tela antes de confirmar (RF11).
    """
    parser_classes = [MultiPartParser, FormParser]

    def post(self, request, *args, **kwargs):
        arquivo = request.FILES.get('documento')
        if not arquivo:
            return Response(
                {"error": "Nenhum arquivo enviado. Envie o campo 'documento'."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        try:
            nota = ler_nota(arquivo)
        except NotaFiscalErro as exc:
            return Response({"error": str(exc)}, status=status.HTTP_422_UNPROCESSABLE_ENTITY)

        rascunho = (RascunhoNotaBuilder().com_cabecalho(nota).com_itens(nota['itens'])
                    .sugerir_insumos().converter_embalagens().construir())
        if rascunho.ja_importada:
            return Response({"error": rascunho.ja_importada.mensagem_duplicada()}, status=status.HTTP_409_CONFLICT)

        return Response(rascunho.para_resposta(), status=status.HTTP_200_OK)


class ConfirmarLoteNfView(APIView):
    """
    POST /api/estoque/confirmar-lote-nf/ — lança no estoque a nota revisada na tela.

        {"numero": "142891", "serie": "1", "chaveAcesso": "...", "cnpjFornecedor": "...",
         "fornecedor": "...", "dataEmissao": "2026-09-01", "origem": "xml", "valorTotal": 350.0,
         "itens": [{"descricao": "Nitrato de Cálcio", "quantidade": 50, "unidade": "kg", "tipo": "insumo"},
                   {"descricao": "Muda de alface", "quantidade": 200, "unidade": "un", "tipo": "muda"}]}

    Todo item vira entrada de insumo (ENTRADA_NOTA) pelo EstoqueService: mudas e sementes são
    insumos do tipo "Muda ou semente" e são consumidas no plantio. O insumo é encontrado pelo
    nome ou criado. A nota fica registrada para bloquear importação repetida, e tudo roda numa
    transação só: um item inválido desfaz a nota inteira.
    """

    # "cultura" é o rótulo antigo do front para muda/semente
    TIPOS_ITEM = {'insumo': None, 'muda': Insumo.TipoInsumo.MUDA, 'cultura': Insumo.TipoInsumo.MUDA}

    @transaction.atomic
    def post(self, request, *args, **kwargs):
        dados = request.data
        itens = self._validar_itens(dados.get('itens'))

        identificacao = dict(chave=dados.get('chaveAcesso'), cnpj=dados.get('cnpjFornecedor'),
                             numero=dados.get('numero'), serie=dados.get('serie'))
        existente = NotaFiscalImportada.ja_importada(**identificacao)
        if existente:
            return Response({"error": existente.mensagem_duplicada()}, status=status.HTTP_409_CONFLICT)

        try:
            # A chave é única no banco: duas confirmações simultâneas da mesma nota não passam
            with transaction.atomic():
                nota = self._registrar_nota(dados, identificacao, request.user)
        except IntegrityError:
            return Response(
                {"error": "Esta nota acabou de ser importada por outra pessoa. Nada foi lançado de novo."},
                status=status.HTTP_409_CONFLICT,
            )

        resultados = [self._dar_entrada(item, nota, request.user) for item in itens]
        auditoria.registrar(
            auditoria.Tipo.ENTRADA_NOTA, request.user, nota,
            f'Importou a nota {nota.numero or "sem número"} de {nota.fornecedor or "fornecedor não informado"} '
            f'({len(resultados)} itens)',
            detalhes={'origem': nota.origem, 'itens': resultados},
        )
        return Response(
            {"mensagem": "Estoque atualizado com sucesso.", "nota_id": nota.pk, "numero_nf": nota.numero,
             "fornecedor": nota.fornecedor, "itens_processados": resultados},
            status=status.HTTP_201_CREATED,
        )

    def _validar_itens(self, itens):
        """Confere todos os itens antes de gravar qualquer coisa."""
        if not itens or not isinstance(itens, list):
            raise RegraDeNegocio("Nenhum item informado para confirmar a entrada em estoque.")
        validos = []
        for indice, item in enumerate(itens, start=1):
            descricao = (item.get('descricao') or '').strip()
            tipo = (item.get('tipo') or 'insumo').strip().lower()
            if not descricao:
                raise RegraDeNegocio(f"Item {indice}: informe a descrição.")
            if tipo not in self.TIPOS_ITEM:
                raise RegraDeNegocio(f"Item {indice}: tipo deve ser 'insumo' ou 'muda'.")
            quantidade = estoque.decimal(item.get('quantidade'))
            if quantidade <= 0:
                raise RegraDeNegocio(f"Item {indice}: a quantidade deve ser maior que zero.")
            validos.append({'descricao': descricao[:150], 'quantidade': quantidade,
                            'unidade': (item.get('unidade') or '').strip() or 'un', 'tipo': self.TIPOS_ITEM[tipo]})
        return validos

    @staticmethod
    def _dar_entrada(item, nota, usuario):
        insumo = Insumo.objects.filter(nome__iexact=item['descricao']).first()
        criado = insumo is None
        if criado:
            insumo = Insumo.objects.create(nome=item['descricao'], unidade=item['unidade'],
                                           tipo=item['tipo'] or Insumo.TipoInsumo.OUTRO,
                                           fornecedor=nota.fornecedor or None)
            auditoria.registrar(auditoria.Tipo.ALTERACAO_CADASTRO, usuario, insumo,
                                f'Cadastrou o insumo "{insumo.nome}" pela nota {nota.numero}',
                                depois=auditoria.foto(insumo), detalhes={'acao': 'criou', 'nota_id': nota.pk})
        movimento = estoque.registrar_entrada(
            insumo, item['quantidade'], usuario=usuario, tipo=estoque.Tipo.ENTRADA_NOTA,
            motivo=f'Nota fiscal {nota.numero}'.strip(), origem=estoque.Origem('nota', nota.pk),
            observacoes=f'Fornecedor: {nota.fornecedor}' if nota.fornecedor else None,
        )
        return {"descricao": item['descricao'], "quantidade": item['quantidade'], "unidade": insumo.unidade,
                "insumo_id": insumo.pk, "insumo_nome": insumo.nome, "insumo_criado": criado,
                "insumo_quantidade_atual": movimento.saldo_apos}

    @staticmethod
    def _registrar_nota(dados, identificacao, usuario):
        so_digitos = lambda valor: ''.join(c for c in str(valor or '') if c.isdigit())  # noqa: E731
        chave = so_digitos(identificacao['chave'])
        origem = dados.get('origem')
        valor_total = dados.get('valorTotal')
        return NotaFiscalImportada.objects.create(
            chave_acesso=chave if len(chave) == 44 else None,
            numero=str(identificacao['numero'] or '').lstrip('0')[:20],
            serie=(str(identificacao['serie'] or '').lstrip('0') or '0')[:5],
            cnpj_fornecedor=so_digitos(identificacao['cnpj'])[:14],
            fornecedor=(dados.get('fornecedor') or '')[:150],
            data_emissao=parse_date(dados.get('dataEmissao') or '') or date.today(),
            valor_total=estoque.decimal(valor_total, 'valor total') if valor_total not in (None, '') else None,
            origem=origem if origem in NotaFiscalImportada.Origem.values else NotaFiscalImportada.Origem.MANUAL,
            funcionario=Funcionario.do_usuario(usuario),
        )
