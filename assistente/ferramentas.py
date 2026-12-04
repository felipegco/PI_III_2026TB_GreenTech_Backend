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
        return executar('resumo_producao', lambda: consultar(usuario, '/api/producao/resumo/'))

    def listar_lotes(status: str = 'AT,PR', busca: str = '') -> str:
        return executar('listar_lotes', lambda: resumir(
            consultar(usuario, '/api/lotes/', status=status, busca=busca), CAMPOS_DO_LOTE))

    def manejos_do_lote(codigo: str) -> str:
        return executar('manejos_do_lote', lambda: consultar(usuario, f'/api/lotes/{id_do_lote(codigo)}/manejos/'))

    def historico_do_lote(codigo: str) -> str:
        return executar('historico_do_lote', lambda: consultar(usuario, f'/api/lotes/{id_do_lote(codigo)}/historico/'))

    def ordens_de_colheita(status: str = 'PENDENTE') -> str:
        return executar('ordens_de_colheita', lambda: resumir(
            consultar(usuario, '/api/ordens-colheita/', status=status), CAMPOS_DA_ORDEM))

    def previsao_de_safra(semanas: int = 8, cultura: str = '') -> str:
        return executar('previsao_de_safra', lambda: consultar(
            usuario, '/api/producao/previsao-safra/', semanas=semanas, cultura=id_da_cultura(cultura)))

    def disponibilidade_para_venda(cultura: str, quantidade: float, data: str) -> str:
        return executar('disponibilidade_para_venda', lambda: consultar(
            usuario, '/api/producao/disponibilidade/', cultura=id_da_cultura(cultura), quantidade=quantidade,
            data=data))

    def estoque_de_insumos() -> str:
        return executar('estoque_de_insumos', lambda: resumir(consultar(usuario, '/api/insumos/'), CAMPOS_DO_INSUMO))

    def previsao_fim_de_estoque(limite: int = 10) -> str:
        return executar('previsao_fim_de_estoque', lambda: consultar(
            usuario, '/api/estoque/previsao-prophet/', limite=limite))

    def estoque_de_produto_colhido() -> str:
        return executar('estoque_de_produto_colhido', lambda: consultar(
            usuario, '/api/produtos-estoque/', com_saldo=1))

    def alertas(status: str = 'ativo') -> str:
        return executar('alertas', lambda: resumir(consultar(usuario, '/api/alertas/', status=status),
                                                   CAMPOS_DO_ALERTA)[:30])

    def ultimas_leituras() -> str:
        return executar('ultimas_leituras', lambda: resumir(consultar(usuario, '/api/clima/ultimas/'),
                                                            CAMPOS_DA_LEITURA))

    def situacao_da_irrigacao() -> str:
        return executar('situacao_da_irrigacao', lambda: consultar(usuario, '/api/irrigacao/status/'))

    def ocupacao_das_estufas() -> str:
        return executar('ocupacao_das_estufas', lambda: consultar(usuario, '/api/estrutura/capacidade/'))

    def fichas_das_culturas() -> str:
        return executar('fichas_das_culturas', lambda: resumir(consultar(usuario, '/api/cultura/'),
                                                               CAMPOS_DA_CULTURA))

    def historico_de_auditoria(inicio: str = '', fim: str = '') -> str:
        return executar('historico_de_auditoria', lambda: resumir(
            consultar(usuario, '/api/auditoria/', inicio=inicio, fim=fim),
            ('data_hora', 'usuario_nome', 'tipo_nome', 'descricao'))[:60])

    return [resumo_producao, listar_lotes, manejos_do_lote, historico_do_lote, ordens_de_colheita, previsao_de_safra,
            disponibilidade_para_venda, estoque_de_insumos, previsao_fim_de_estoque, estoque_de_produto_colhido,
            alertas, ultimas_leituras, situacao_da_irrigacao, ocupacao_das_estufas, fichas_das_culturas,
            historico_de_auditoria]
