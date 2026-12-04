from .consultas import (CAMPOS_DA_CULTURA, CAMPOS_DA_LEITURA, CAMPOS_DA_ORDEM, CAMPOS_DO_ALERTA, CAMPOS_DO_INSUMO,
                        CAMPOS_DO_LOTE, ConsultaNegada, consultar, id_da_cultura, id_do_lote, para_texto, resumir)


def ferramentas_para(usuario, consultadas):
    def executar(nome, funcao):
        consultadas.append(nome)
        try:
            return para_texto(funcao())
        except ConsultaNegada as erro:
            return f'Não foi possível consultar: {erro}'

    def resumo_producao() -> str:
        """Números gerais da produção hoje: área total, ocupada e livre (m²), lotes em cultivo, lotes prontos
        para colher, colheitas atrasadas, previsão de colheita em 7, 15 e 30 dias, manejos pendentes e atrasados."""
        return executar('resumo_producao', lambda: consultar(usuario, '/api/producao/resumo/'))

    def listar_lotes(status: str = 'AT,PR', busca: str = '') -> str:
        """Lotes de plantio com cultura, mesa, estufa, área, datas de plantio e de colheita prevista, dias
        restantes, produção esperada e manejos pendentes ou atrasados.

        Args:
            status: Códigos separados por vírgula: AT em cultivo, PR pronto para colher, CO colhido, PE perdido.
            busca: Parte do código do lote ou do nome da cultura, por exemplo "alface". Vazio traz todos.
        """
        return executar('listar_lotes', lambda: resumir(
            consultar(usuario, '/api/lotes/', status=status, busca=busca), CAMPOS_DO_LOTE))

    def manejos_do_lote(codigo: str) -> str:
        """Manejo de um lote: aplicações sugeridas pela ficha técnica que ainda esperam confirmação, as dos
        próximos 14 dias e o histórico de aplicações feitas ou puladas.

        Args:
            codigo: Código do lote, por exemplo ALF-2026-0015.
        """
        return executar('manejos_do_lote', lambda: consultar(usuario, f'/api/lotes/{id_do_lote(codigo)}/manejos/'))

    def historico_do_lote(codigo: str) -> str:
        """Linha do tempo de um lote: plantio, manejos aplicados ou pulados, alterações, perdas e colheitas.

        Args:
            codigo: Código do lote, por exemplo ALF-2026-0015.
        """
        return executar('historico_do_lote', lambda: consultar(usuario, f'/api/lotes/{id_do_lote(codigo)}/historico/'))

    def ordens_de_colheita(status: str = 'PENDENTE') -> str:
        """Ordens de colheita com lote, cultura, mesa, data prevista, quanto se esperava e quanto já foi colhido.

        Args:
            status: PENDENTE, REALIZADA ou os dois separados por vírgula.
        """
        return executar('ordens_de_colheita', lambda: resumir(
            consultar(usuario, '/api/ordens-colheita/', status=status), CAMPOS_DA_ORDEM))

    def previsao_de_safra(semanas: int = 8, cultura: str = '') -> str:
        """Colheita prevista por semana e por cultura, com faixa mínima e máxima, os lotes de cada semana e o
        modelo que fez a conta.

        Args:
            semanas: Quantas semanas à frente, de 1 a 26.
            cultura: Nome da cultura para filtrar, por exemplo "Morango". Vazio traz todas.
        """
        return executar('previsao_de_safra', lambda: consultar(
            usuario, '/api/producao/previsao-safra/', semanas=semanas, cultura=id_da_cultura(cultura)))

    def disponibilidade_para_venda(cultura: str, quantidade: float, data: str) -> str:
        """Se dá para atender um pedido: estoque do produto colhido mais a colheita prevista até a data, no
        cenário esperado e no pessimista. A quantidade está na unidade base da cultura (kg ou unidade).

        Args:
            cultura: Nome da cultura, por exemplo "Alface".
            quantidade: Quantidade pedida na unidade base da cultura.
            data: Data de entrega no formato AAAA-MM-DD.
        """
        return executar('disponibilidade_para_venda', lambda: consultar(
            usuario, '/api/producao/disponibilidade/', cultura=id_da_cultura(cultura), quantidade=quantidade,
            data=data))

    def estoque_de_insumos() -> str:
        """Insumos (fertilizantes, defensivos, substratos, mudas e sementes) com saldo atual, estoque mínimo e
        se estão abaixo do mínimo."""
        return executar('estoque_de_insumos', lambda: resumir(consultar(usuario, '/api/insumos/'), CAMPOS_DO_INSUMO))

    def previsao_fim_de_estoque(limite: int = 10) -> str:
        """Quando cada insumo deve acabar pelo consumo histórico (Prophet ou média móvel), mais críticos primeiro.

        Args:
            limite: Quantos insumos trazer, dos mais críticos para os menos.
        """
        return executar('previsao_fim_de_estoque', lambda: consultar(
            usuario, '/api/estoque/previsao-prophet/', limite=limite))

    def estoque_de_produto_colhido() -> str:
        """Saldo do produto colhido disponível para venda, por cultura e embalagem."""
        return executar('estoque_de_produto_colhido', lambda: consultar(
            usuario, '/api/produtos-estoque/', com_saldo=1))

    def alertas(status: str = 'ativo') -> str:
        """Alertas gerados pelas leituras dos sensores, com mesa, parâmetro, valor lido, faixa esperada e ação
        sugerida.

        Args:
            status: ativo ou resolvido.
        """
        return executar('alertas', lambda: resumir(consultar(usuario, '/api/alertas/', status=status),
                                                   CAMPOS_DO_ALERTA)[:30])

    def ultimas_leituras() -> str:
        """Leitura mais recente dos sensores de cada mesa: temperatura, umidade do ar e do solo, luminosidade,
        CO2, pH e a avaliação de cada valor frente à faixa da cultura."""
        return executar('ultimas_leituras', lambda: resumir(consultar(usuario, '/api/clima/ultimas/'),
                                                            CAMPOS_DA_LEITURA))

    def situacao_da_irrigacao() -> str:
        """Modo da irrigação (manual ou automático pela IA), previsão de chuva, estado de cada válvula, consumo
        de água de hoje e a última decisão da IA por mesa."""
        return executar('situacao_da_irrigacao', lambda: consultar(usuario, '/api/irrigacao/status/'))

    def ocupacao_das_estufas() -> str:
        """Área total, ocupada e livre de cada estufa e mesa, com os lotes que ocupam cada mesa."""
        return executar('ocupacao_das_estufas', lambda: consultar(usuario, '/api/estrutura/capacidade/'))

    def fichas_das_culturas() -> str:
        """Ficha técnica de cada cultura cadastrada: ciclo em dias, faixas de temperatura e umidade,
        produtividade por m², perda padrão e plantas por m²."""
        return executar('fichas_das_culturas', lambda: resumir(consultar(usuario, '/api/cultura/'),
                                                               CAMPOS_DA_CULTURA))

    def historico_de_auditoria(inicio: str = '', fim: str = '') -> str:
        """Quem fez o quê no sistema (plantios, manejos, colheitas, movimentações, cadastros). Só gerentes e
        administradores têm acesso.

        Args:
            inicio: Data inicial AAAA-MM-DD. Vazio para não limitar.
            fim: Data final AAAA-MM-DD. Vazio para não limitar.
        """
        return executar('historico_de_auditoria', lambda: resumir(
            consultar(usuario, '/api/auditoria/', inicio=inicio, fim=fim),
            ('data_hora', 'usuario_nome', 'tipo_nome', 'descricao'))[:60])

    return [resumo_producao, listar_lotes, manejos_do_lote, historico_do_lote, ordens_de_colheita, previsao_de_safra,
            disponibilidade_para_venda, estoque_de_insumos, previsao_fim_de_estoque, estoque_de_produto_colhido,
            alertas, ultimas_leituras, situacao_da_irrigacao, ocupacao_das_estufas, fichas_das_culturas,
            historico_de_auditoria]
