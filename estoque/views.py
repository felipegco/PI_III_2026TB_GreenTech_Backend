from datetime import date

from rest_framework import viewsets, status
from rest_framework.views import APIView
from rest_framework.parsers import MultiPartParser, FormParser
from rest_framework.response import Response
from django.db import IntegrityError, transaction

from .models import Estoque, NotaFiscalImportada
from .serializers import EstoqueSerializer
from .nota_fiscal import NotaFiscalErro, ler_nota
from insumo.models import Insumo, MovimentacaoInsumo


class EstoqueViewSet(viewsets.ModelViewSet):
    queryset = Estoque.objects.all().order_by('-data_movimentacao')
    serializer_class = EstoqueSerializer

    @transaction.atomic
    def create(self, request, *args, **kwargs):
        dados = request.data.copy()

        from funcionarios.models import Funcionario
        from lotePlantio.models import STATUS_ENCERRADOS
        funcionario = Funcionario.do_usuario(request.user)
        if funcionario:
            dados['funcionario_id'] = funcionario.id

        serializer = self.get_serializer(data=dados)
        serializer.is_valid(raise_exception=True)

        tipo = serializer.validated_data['tipo_movimentacao'].upper()
        qtd = serializer.validated_data['quantidade']
        lote = serializer.validated_data['lote_id']

        if lote.status in STATUS_ENCERRADOS:
            return Response(
                {"error": f"O lote #{lote.id} já foi encerrado ({lote.get_status_display()}) e não recebe movimentações."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        if tipo == 'ENTRADA' or tipo == 'AJUSTE':
            lote.quantidade += qtd
        elif tipo in ['SAIDA', 'PERDA', 'SAÍDA']:
            if lote.quantidade < qtd:
                return Response(
                    {"error": f"Operação inválida. O lote possui apenas {lote.quantidade} itens."},
                    status=status.HTTP_400_BAD_REQUEST
                )
            lote.quantidade -= qtd

        lote.save()

        self.perform_create(serializer)
        headers = self.get_success_headers(serializer.data)

        return Response(serializer.data, status=status.HTTP_201_CREATED, headers=headers)

    def destroy(self, request, *args, **kwargs):
        is_superuser = request.user.is_superuser
        is_gerente = request.user.groups.filter(name__iexact='gerente').exists()
        is_admin = request.user.groups.filter(name__iexact='admin').exists()

        if not (is_superuser or is_gerente or is_admin):
            return Response(
                {"error": "Acesso negado. Apenas gerentes e administradores podem eliminar registos do histórico."},
                status=status.HTTP_403_FORBIDDEN
            )

        return super().destroy(request, *args, **kwargs)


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

    - XML da NF-e: leitura exata.
    - PDF do DANFE: leitura pela posição das palavras; se a tabela de produtos não for
      reconhecida, cai para a leitura aproximada por regex.
    - 409 se a nota já foi importada; 422 se o arquivo não puder ser lido.

    Não classifica os itens como insumo ou cultura: o usuário decide na tela de revisão (RF11).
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

        existente = NotaFiscalImportada.ja_importada(
            nota['chaveAcesso'], nota['cnpjFornecedor'], nota['numero'], nota['serie'])
        if existente:
            return Response({"error": existente.mensagem_duplicada()}, status=status.HTTP_409_CONFLICT)

        return Response(nota, status=status.HTTP_200_OK)


class ConfirmarLoteNfView(APIView):
    """
    POST /api/estoque/confirmar-lote-nf/

    Recebe o mesmo formato devolvido por /estoque/ocr-nota-fiscal/, já
    revisado e classificado manualmente pelo usuário na tela (RF11). Cada
    item DEVE trazer um campo "tipo" com valor "insumo" ou "cultura":

        {
            "numero": "000.142.891",
            "fornecedor": "AgroQuímica Soluções Rurais Ltda",
            "dataEmissao": "2026-09-01",
            "itens": [
                {"descricao": "Nitrato de Cálcio", "quantidade": 50, "unidade": "kg", "tipo": "insumo"},
                {"descricao": "Alface Crespa", "quantidade": 200, "unidade": "un", "tipo": "cultura"}
            ]
        }

    Comportamento por tipo de item:

    - tipo == "insumo": busca (ou cria) um Insumo pelo nome e soma a
      quantidade recebida a ele, registrando uma MovimentacaoInsumo do tipo
      Entrada. NUNCA cria Cultura nem LotePlantio para esses itens — é
      exatamente essa mistura que fazia produtos químicos aparecerem como
      lotes "prontos para colheita" no frontend.

    - tipo == "cultura": mantém o comportamento original —
        - Tenta encontrar uma Cultura já cadastrada cujo nome combine com a
          descrição do item (comparação case-insensitive, por substring nos
          dois sentidos).
        - Se encontrar a Cultura, procura um LotePlantio existente dela (em
          estoque/disponível) e soma a quantidade recebida a esse lote.
        - Se não encontrar Cultura nem Lote correspondentes, CRIA
          automaticamente uma nova Cultura e um novo LotePlantio para o item.
        - Gera um registro de movimentação em Estoque (tipo Entrada).

    Tudo roda dentro de uma transação: se algo falhar, nada é gravado.
    """

    MESA_PLACEHOLDER_ID = 'NF-AUTO'
    TIPOS_VALIDOS = ('insumo', 'cultura')

    @transaction.atomic
    def post(self, request, *args, **kwargs):
        from cultura.models import Cultura
        from lotePlantio.models import LotePlantio
        from mesa.models import Mesa
        from funcionarios.models import Funcionario

        dados = request.data
        itens = dados.get('itens')

        if not itens or not isinstance(itens, list):
            return Response(
                {"error": "Nenhum item informado para confirmar a entrada em estoque."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        numero_nf = dados.get('numero')
        fornecedor_nf = dados.get('fornecedor')
        data_emissao = self._parse_data(dados.get('dataEmissao'))

        identificacao = dict(chave=dados.get('chaveAcesso'), cnpj=dados.get('cnpjFornecedor'),
                             numero=numero_nf, serie=dados.get('serie'))
        existente = NotaFiscalImportada.ja_importada(**identificacao)
        if existente:
            return Response({"error": existente.mensagem_duplicada()}, status=status.HTTP_409_CONFLICT)

        funcionario = Funcionario.do_usuario(request.user)
        if not funcionario:
            return Response(
                {"error": "Nenhum funcionário cadastrado para associar à movimentação."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        resultados = []

        for indice, item in enumerate(itens):
            descricao = (item.get('descricao') or '').strip()
            quantidade = item.get('quantidade')
            unidade = (item.get('unidade') or '').strip() or 'un'
            tipo_item = (item.get('tipo') or '').strip().lower()

            if not descricao or quantidade in (None, ''):
                return Response(
                    {"error": f"Item {indice + 1} inválido: 'descricao' e 'quantidade' são obrigatórios."},
                    status=status.HTTP_400_BAD_REQUEST,
                )

            if tipo_item not in self.TIPOS_VALIDOS:
                return Response(
                    {"error": f"Item {indice + 1} inválido: informe 'tipo' como 'insumo' ou 'cultura'."},
                    status=status.HTTP_400_BAD_REQUEST,
                )

            try:
                quantidade = float(quantidade)
            except (TypeError, ValueError):
                return Response(
                    {"error": f"Item {indice + 1}: quantidade inválida."},
                    status=status.HTTP_400_BAD_REQUEST,
                )

            if tipo_item == 'insumo':
                resultados.append(
                    self._processar_insumo(
                        descricao, quantidade, unidade, funcionario, numero_nf, fornecedor_nf
                    )
                )
                continue

            # tipo_item == 'cultura' — fluxo original, sem alterações de comportamento
            cultura = self._encontrar_cultura(Cultura, descricao)
            criou_cultura = False
            if cultura is None:
                cultura = self._criar_cultura_automatica(Cultura, descricao, numero_nf, fornecedor_nf)
                criou_cultura = True

            lote = self._encontrar_lote_disponivel(LotePlantio, cultura)
            criou_lote = False
            if lote is None:
                lote = self._criar_lote_automatico(
                    LotePlantio, Mesa, cultura, unidade, fornecedor_nf, data_emissao
                )
                criou_lote = True

            lote.quantidade = (lote.quantidade or 0) + quantidade
            if not lote.unidade:
                lote.unidade = unidade
            lote.save()

            Estoque.objects.create(
                lote_id=lote,
                funcionario_id=funcionario,
                tipo_movimentacao='Entrada',
                quantidade=quantidade,
                unidade=unidade,
                motivo=f"Entrada via nota fiscal {numero_nf or ''}".strip(),
                observacoes=f"Fornecedor: {fornecedor_nf}" if fornecedor_nf else None,
            )

            resultados.append({
                "tipo": "cultura",
                "descricao": descricao,
                "quantidade": quantidade,
                "unidade": unidade,
                "cultura_id": cultura.id,
                "cultura_nome": cultura.nome_cultura,
                "lote_id": lote.id,
                "lote_quantidade_atual": lote.quantidade,
                "cultura_criada": criou_cultura,
                "lote_criado": criou_lote,
            })

        try:
            # A chave é única no banco: duas confirmações simultâneas da mesma nota não passam
            with transaction.atomic():
                self._registrar_nota(dados, identificacao, data_emissao, funcionario)
        except IntegrityError:
            transaction.set_rollback(True)
            return Response(
                {"error": "Esta nota acabou de ser importada por outra pessoa. Nada foi lançado de novo."},
                status=status.HTTP_409_CONFLICT,
            )

        return Response(
            {
                "mensagem": "Estoque atualizado com sucesso.",
                "numero_nf": numero_nf,
                "fornecedor": fornecedor_nf,
                "itens_processados": resultados,
            },
            status=status.HTTP_201_CREATED,
        )

    @staticmethod
    def _processar_insumo(descricao, quantidade, unidade, funcionario, numero_nf, fornecedor_nf):
        """
        Entrada de item classificado como insumo (fertilizante, defensivo,
        substrato etc). Nunca cria Cultura nem LotePlantio.
        """
        insumo, _criado = Insumo.objects.get_or_create(
            nome__iexact=descricao,
            defaults={
                'nome': descricao[:150],
                'unidade': unidade,
                'fornecedor': fornecedor_nf,
            },
        )
        insumo.quantidade_atual = (insumo.quantidade_atual or 0) + quantidade
        insumo.save()

        MovimentacaoInsumo.objects.create(
            insumo_id=insumo,
            funcionario_id=funcionario,
            tipo_movimentacao='Entrada',
            quantidade=quantidade,
            motivo=f"Entrada via nota fiscal {numero_nf or ''}".strip(),
            observacoes=f"Fornecedor: {fornecedor_nf}" if fornecedor_nf else None,
        )

        return {
            "tipo": "insumo",
            "descricao": descricao,
            "quantidade": quantidade,
            "unidade": unidade,
            "insumo_id": insumo.id,
            "insumo_nome": insumo.nome,
            "insumo_quantidade_atual": insumo.quantidade_atual,
        }

    @staticmethod
    def _registrar_nota(dados, identificacao, data_emissao, funcionario):
        chave = ''.join(c for c in str(identificacao['chave'] or '') if c.isdigit())
        origem = dados.get('origem')
        valor_total = dados.get('valorTotal')
        NotaFiscalImportada.objects.create(
            chave_acesso=chave if len(chave) == 44 else None,
            numero=str(identificacao['numero'] or '').lstrip('0')[:20],
            serie=(str(identificacao['serie'] or '').lstrip('0') or '0')[:5],
            cnpj_fornecedor=''.join(c for c in str(identificacao['cnpj'] or '') if c.isdigit())[:14],
            fornecedor=(dados.get('fornecedor') or '')[:150],
            data_emissao=data_emissao,
            valor_total=round(float(valor_total), 2) if valor_total not in (None, '') else None,
            origem=origem if origem in NotaFiscalImportada.Origem.values else NotaFiscalImportada.Origem.MANUAL,
            funcionario=funcionario,
        )

    @staticmethod
    def _parse_data(valor):
        if not valor:
            return date.today()
        try:
            return date.fromisoformat(valor)
        except (TypeError, ValueError):
            return date.today()

    @staticmethod
    def _encontrar_cultura(Cultura, descricao):
        cultura = Cultura.objects.filter(nome_cultura__iexact=descricao).first()
        if cultura:
            return cultura

        for candidata in Cultura.objects.all():
            nome = candidata.nome_cultura.strip().lower()
            desc = descricao.strip().lower()
            if nome and (nome in desc or desc in nome):
                return candidata
        return None

    @staticmethod
    def _criar_cultura_automatica(Cultura, descricao, numero_nf, fornecedor_nf):
        observacao = "Cultura criada automaticamente a partir da importação de nota fiscal"
        if numero_nf:
            observacao += f" nº {numero_nf}"
        if fornecedor_nf:
            observacao += f" (fornecedor: {fornecedor_nf})"

        return Cultura.objects.create(
            nome_cultura=descricao[:100],
            descricao="Cadastro automático — revisar e completar os dados desta cultura.",
            tempo_medio_colheita=0,
            temperatura_minima=0,
            temperatura_maxima=0,
            umidade_ideal=0,
            observacoes=observacao,
        )

    @staticmethod
    def _encontrar_lote_disponivel(LotePlantio, cultura):
        return LotePlantio.objects.filter(
            cultura_id=cultura,
            status__in=[LotePlantio.StatusPlantio.EM_ESTOQUE, LotePlantio.StatusPlantio.DISPONIVEL],
        ).order_by('-id').first()

    def _criar_lote_automatico(self, LotePlantio, Mesa, cultura, unidade, fornecedor_nf, data_emissao):
        mesa = Mesa.objects.filter(identificacao=self.MESA_PLACEHOLDER_ID).first()
        if not mesa:
            mesa = Mesa.objects.create(
                estufa=None,
                identificacao=self.MESA_PLACEHOLDER_ID,
                capacidade_maxima=0,
                status_mesa=Mesa.Status.LIVRE,
                observacoes="Mesa reservada automaticamente para lotes criados via importação de nota fiscal.",
            )

        return LotePlantio.objects.create(
            cultura_id=cultura,
            mesa_id=mesa,
            data_plantio=data_emissao or date.today(),
            status=LotePlantio.StatusPlantio.EM_ESTOQUE,
            quantidade=0,
            unidade=unidade,
            fornecedor=fornecedor_nf,
            validade=None,
        )