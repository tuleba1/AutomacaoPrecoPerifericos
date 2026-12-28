[14:05, 28/12/2026] Mainha: Eu pensei que ela não gostasse de crochê
[14:05, 28/12/2026] Mainha: Pois não usou as que eu fiz# API: o que ela faz

A API é a parte do projeto que **lê** os preços do PostgreSQL e os entrega em JSON. O dashboard é o principal cliente dela, mas qualquer programa (planilha, bot, outro site) pode usá-la.

```
Lojas ──> Scrapers/coletor ──grava──> PostgreSQL ──lê──> API ──JSON──> Dashboard ou outro programa
```

- **Só leitura.** Todas as rotas são `GET`. A API não coleta preços, não dispara scrapers e não altera o banco.
- **Mostra o que já foi coletado.** Se a coleta não rodou hoje, o preço é o da última coleta.
- **Também serve o dashboard**, na raiz (`/`).
- Feita em FastAPI, na pasta `api/`.

## 1. Como abrir

```powershell
.\venv\Scripts\python.exe -m uvicorn api.main:app --reload
```

| Endereço | O que é |
|---|---|
| http://127.0.0.1:8000 | Dashboard |
| http://127.0.0.1:8000/docs | Lista interativa das rotas, para testar pelo navegador |
| http://127.0.0.1:8000/api/saude | Responde `{"status": "ok"}` se a API está no ar. Não testa o banco |

O PostgreSQL precisa estar ligado. Sem ele, a API sobe, mas as rotas de dados respondem erro 500.

## 2. Rotas

| Rota | Pergunta que responde | Onde aparece no dashboard |
|---|---|---|
| `/api/kpis` | Quantos produtos e lojas temos? Qual foi a maior queda? | Indicadores do topo |
| `/api/produtos` | Quais produtos existem e quanto custam em cada loja? | Tabela e busca |
| `/api/produtos/historico` | Como o preço deste produto mudou? | Gráfico |
| `/api/menores-precos` | Quais são os mais baratos de cada categoria? | Aba "Mais baratos" |
| `/api/maiores-precos` | Quais são os mais caros de cada categoria? | Aba "Mais caros" |
| `/api/lojas` | Quais lojas estão cadastradas e quando foram coletadas? | Filtro de lojas |
| `/api/categorias` | Quais categorias têm preço atual? | Filtro de categorias |
| `/api/execucoes` | As últimas coletas deram certo? | Lista de execuções |

## 3. Regras que explicam os resultados

**Preço atual.** Vale o último preço de cada produto em cada loja, se coletado nos últimos 7 dias (`PRECO_VALIDADE_DIAS`). Os mais antigos somem da lista, a menos que você peça `incluir_antigos=true`.

**Mesmo produto em lojas diferentes.** A API junta ofertas com marca e nome iguais, ignorando acentos, maiúsculas e pontuação. Se as lojas escrevem nomes diferentes, os produtos aparecem separados.

**Menor preço.** Só disputam ofertas dentro da validade e que não estejam marcadas como indisponíveis.

**Categorias e sinônimos.** `fone` vale como `headset`, `gpu` como `placa-de-video`, `cpu` como `processador`. Cada categoria pertence a um grupo: `perifericos`, `hardware`, `monitores` ou `notebooks`.

**Itens fora do tipo.** As lojas misturam acessórios nas listagens. A API esconde os que não combinam com a categoria: em `/api/produtos`, só nas categorias em que a regra é segura; nos rankings, em todas que têm regra. Use `incluir_fora_do_tipo=true` em `/api/produtos` para ver tudo.

## 4. Detalhe de cada rota

### `/api/produtos`

| Parâmetro | Padrão | Uso |
|---|---|---|
| `q` | — | Busca no nome e na marca. Todas as palavras precisam aparecer |
| `loja` | todas | `Kabum`, `Pichau` ou `Terabyte` |
| `categoria` | todas | `mouse`, `ssd`, `notebook`... ou um sinônimo |
| `grupo` | todos | `perifericos`, `hardware`, `monitores` ou `notebooks` |
| `ordem` | `menor_preco` | `menor_preco`, `maior_preco`, `nome`, `economia` ou `lojas` |
| `incluir_antigos` | `false` | Inclui preços vencidos |
| `incluir_fora_do_tipo` | `false` | Inclui acessórios e afins |
| `page` | 1 | Página |
| `por_pagina` | 25 | Itens por página, de 1 a 100 |

Exemplo, mouses da Logitech do mais barato ao mais caro:

```
http://127.0.0.1:8000/api/produtos?q=logitech&categoria=mouse
```

Resposta (valores ilustrativos):

```json
{
  "total": 93,
  "pagina": 1,
  "por_pagina": 25,
  "itens": [
    {
      "id": "f0f9d6313084",
      "nome": "Mouse Gamer Logitech G203",
      "marca": "Logitech",
      "categoria": "mouse",
      "menor_preco": 129.99,
      "loja_menor_preco": "Kabum",
      "comparavel": true,
      "economia_pct": 7.1,
      "lojas": [
        {
          "loja": "Kabum",
          "id_site": 1,
          "nome_produto": "Mouse Gamer Logitech G203",
          "preco": 129.99,
          "preco_original": 199.99,
          "desconto_pct": 35.0,
          "disponivel": true,
          "url": "https://www.kabum.com.br/produto/...",
          "data_pesquisa": "2026-12-28T13:00:00",
          "desatualizado": false,
          "menor_preco": true
        }
      ]
    }
  ]
}
```

O exemplo mostra uma oferta só; `lojas` traz uma por loja.

- `id`: identifica o produto agrupado. Use-o para pedir o histórico.
- `comparavel`: há preço válido em 2 ou mais lojas.
- `economia_pct`: quanto a loja mais barata custa a menos que a mais cara.
- `desconto_pct`: desconto sobre o preço "de" da própria loja.

### `/api/produtos/historico`

Informe `id` (vindo de `/api/produtos`) **ou** `nome` (o nome exato do produto):

```
http://127.0.0.1:8000/api/produtos/historico?id=f0f9d6313084
```

Devolve uma série por loja, com um ponto por dia: o **menor preço daquele dia**.

```json
{
  "nome": "Mouse Gamer Logitech G203",
  "series": [
    {
      "loja": "Kabum",
      "nome_produto": "Mouse Gamer Logitech G203",
      "pontos": [
        { "dia": "2026-12-27", "preco": 139.99 },
        { "dia": "2026-12-28", "preco": 129.99 }
      ]
    }
  ]
}
```

### `/api/menores-precos` e `/api/maiores-precos`

Parâmetros: `categoria`, `grupo` e `limite` (itens por categoria, de 1 a 50, padrão 5). Cada item traz `id`, `nome`, `loja`, `preco`, `preco_original` e `url`.

Nos dois rankings, o preço de um produto é o **menor** entre as lojas. "Mais caro" é o produto cujo menor preço é o mais alto.

### `/api/kpis`

| Campo | Significado |
|---|---|
| `total_produtos` | Produtos com preço atual, contados **por loja**: o mesmo mouse em 2 lojas conta 2 |
| `total_lojas` | Lojas com preço atual |
| `total_coletas` | Total de **preços gravados** desde o início, não de vezes que a coleta rodou |
| `ultima_coleta` | Data do último preço gravado |
| `maior_queda_7d` | Maior queda percentual em 7 dias. `null` se não houve queda ou se há menos de 2 dias de coleta |

`total_produtos` não esconde itens fora do tipo nem junta lojas, então não bate com o `total` de `/api/produtos`.

### `/api/lojas`, `/api/categorias` e `/api/execucoes`

- **`/api/lojas`:** `id_site`, `nome`, `link`, `ativo`, `produtos` e `ultima_coleta`.
- **`/api/categorias`:** `categoria`, `grupo` e `produtos`.
- **`/api/execucoes`:** últimas coletas, com `loja`, `categoria`, horários, `duracao_s`, `status`, `itens_coletados` e `mensagem_erro`. Aceita `limite` (1 a 100, padrão 20). Para investigar uma falha, siga o [DEBUG.md](DEBUG.md).

## 5. Códigos de resposta

| Código | Significado |
|---|---|
| 200 | Certo. Uma busca sem resultados também dá 200, com a lista vazia |
| 404 | Rota inexistente, ou produto não encontrado no histórico |
| 422 | Parâmetro inválido, como `por_pagina=500`. A resposta diz qual |
| 500 | Erro interno. Quase sempre, o banco está desligado ou sem as tabelas e views |

## 6. Segurança

A API **não tem login**: quem alcança o endereço vê tudo. Em DEV e no Docker ela só atende na própria máquina (`127.0.0.1`). Para abrir a outros computadores, coloque na frente um proxy reverso com HTTPS e senha. Em PROD, o `/docs` fica desligado (`API_DOCS=false`).

## 7. Onde mexer no código

| Quero mudar... | Arquivo |
|---|---|
| Rotas e parâmetros | `api/routers/` |
| Consultas ao banco, agrupamento e rankings | `api/services/consultas.py` |
| Formato das respostas | `api/schemas.py` |
| Inicialização, `/docs` e dashboard | `api/main.py` |
| Regra de itens fora do tipo | `app/scrapers/relevancia.py` (o scraper também usa) |
| Sinônimos e grupos | `app/scrapers/categorias.py` (o scraper também usa) |
