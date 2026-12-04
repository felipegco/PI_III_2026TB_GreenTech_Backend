# Diagramas (PlantUML)

Fontes dos diagramas da Entrega Final (versão v1.2 dos diagramas, que corresponde à versão 1.0 do sistema). Todos usam o estilo de `_skin.iuml`.

| Arquivo | Diagrama |
|---|---|
| `uc.puml` | Casos de uso |
| `classes1.puml`, `classes2.puml`, `classes3.puml` | Classes (estrutura e produção; estoque de insumos e notas fiscais; monitoramento e irrigação) |
| `seq1.puml`, `seq2.puml` | Sequência (leitura do sensor gerando alertas; colheita) |
| `estados.puml` | Estados do lote |
| `atividades.puml` | Atividades |
| `implantacao.puml` | Implantação |
| `p_*.puml` | Padrões de projeto (Singleton, Builder, Facade, Adapter, Composite, Observer, Strategy, Chain of Responsibility, Template Method) |

Para gerar as imagens (precisa de Java e do Graphviz):

```bash
java -jar plantuml.jar -tpng docs/diagramas/*.puml
```

As imagens geradas não são versionadas; o que vale é o fonte, que muda junto com o código que ele descreve.
