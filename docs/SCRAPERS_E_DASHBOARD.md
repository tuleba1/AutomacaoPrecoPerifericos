# Scrapers Pichau, Kabum e Terabyte + API e dashboard de preços

Documentação do trabalho de 19/12/2026: o que foi construído, como rodar, como testar e o que a API expõe.

---

## 1. Visão geral

| Peça | O que faz | Onde fica |
|---|---|---|
| Scrapers | Coletam produtos e preços das categorias de `tipos_produto` (periféricos, hardware, monitores e notebooks) na Pichau, Kabum e Terabyte | `app/scrapers/` |
| Validação | Descarta itens com preço, nome ou URL inválidos antes de gravar | `app/scrapers/validacao.py` |
| Persistência | Grava cada coleta em `pesquisa_preco` (histórico) e registra a execução em `execucao_scraper` | `app/scrapers/base/execucao.py`, `database/repositories/scraper_repository.py` |
| Scripts de DEV | Migração do schema, cadastro das lojas e coleta de todas as lojas | `tools/` |
| API | FastAPI com indicadores, busca de produtos, menores preços e histórico | `api/` |
| Dashboard | Página web (tema escuro) servida pela própria API | `web/` |
| Testes | 82+ testes `unittest` (unitários, API e integração com o banco DEV) | `tests/` |

Fluxo de dados:

```
Site da loja ──> Template da loja ──> validacao.py ──> pesquisa_preco (1 linha por produto por coleta)
                                                    └─> execucao_scraper (status, itens, erro)
pesquisa_preco ──> views v_preco_atual / v_historico_diario ──> API (/api/...) ──> Dashboard (web/)
```

A árvore oficial é `app/scrapers/`, a que `main.py`, `tools/` e os testes usam. A pasta `scrapers/` na raiz é legada e não foi alterada.

---

## 2. O que foi feito

### 2.1 Banco de dados (DEV: `pcprice_Dev`)

Script `tools/migrar_historico_precos.py`. Ele é idempotente: pode rodar mais de uma vez sem efeito extra.

- Novas colunas em `public.pesquisa_preco`:
  - `url_produto` (text): link do produto na loja.
  - `disponivel` (boolean): disponibilidade informada pela loja.
  - `preco_original` (numeric 12,2): preço cheio, antes do desconto.
- Índice `idx_pesquisa_preco_site_nome_data` em `(id_site, nome_produto, data_pesquisa)`.
- View `v_preco_atual`: o último preço de cada produto em cada loja.
- View `v_historico_diario`: o menor preço do dia de cada produto em cada loja. É a base da linha do tempo.

O script `tools/inserir_sites.py` garante que Pichau, Kabum e Terabyte existam em `public.sites`. A Terabyte foi inserida.

`pesquisa_preco` só recebe linhas novas: cada coleta insere um registro novo e nenhum antigo é sobrescrito. A linha do tempo vem daí.

### 2.2 Scrapers

**Estrutura comum, nova**

- `app/scrapers/base/execucao.py` (`ExecucaoPesquisa`): executa qualquer loja.
  - Valida o site e o tipo de produto no banco.
  - Acessa e pagina a loja.
  - Extrai e valida os itens.
  - Grava tudo numa única transação, com rollback se algo falhar.
  - Registra a execução em `execucao_scraper` com status `sucesso` ou `falha`. Na falha, grava a etapa e o código HTTP, por exemplo `etapa=paginacao | http=403 | Bloqueio Cloudflare persistente`.
- `app/scrapers/base/produto_utils.py`: `ProdutoColetado`, com `nome`, `marca`, `preco`, `url`, `disponivel` e `preco_original`, e `parse_preco_brl`, que converte "R$ 1.299,90" em `Decimal("1299.90")`.
- `app/scrapers/validacao.py`: regras de validação (seção 2.3).
- `app/scrapers/run_scraper.py`: qualquer template com `extrair_produtos()` usa a execução genérica. A falha de uma loja não interrompe as outras.
- `app/scrapers/site_factory.py`: Kabum e Terabyte foram registradas no catálogo de templates.
- `app/scrapers/base/BaseScraper.py`: o navegador (Playwright) agora respeita `SCRAPER_HEADLESS`.

**Por loja**

| Loja | Template | Como coleta | Preço gravado | Limite padrão |
|---|---|---|---|---|
| Pichau | `app/scrapers/pichau/templates/perifericos.py` | HTML da listagem `/perifericos/<categoria>?pageSize=200&page=N` | À vista (Pix) do card | `PICHAU_MAX_PAGINAS=30` |
| Kabum | `app/scrapers/kabum/templates/perifericos.py` | JSON `__NEXT_DATA__` da página de categoria (site Next.js) | Com oferta ativa: `offer.priceWithDiscount`; sem oferta: `priceWithDiscount` (à vista). `preco_original` é o preço cheio | `KABUM_MAX_PAGINAS=3` (100 itens por página) |
| Terabyte | `app/scrapers/terabyte/templates/perifericos.py` | Navegador (Playwright) passando pelo Cloudflare e lendo os cards da listagem | "R$ x à vista no Pix" do card | `TERABYTE_MAX_PAGINAS=3`. Na prática só a primeira carga, cerca de 152 cards |

**Categorias e aliases** (`app/scrapers/categorias.py`, só stdlib, importado também pela API)

Só o tipo canônico é coletado e gravado; sinônimos (plural, "fone", "cpu"...) são normalizados para ele. `perifericos` e `periferico` são meta-tipos e nunca são coletados.

| Grupo | Canônico (aliases) |
|---|---|
| perifericos | mouse (mouses), teclado, headset (fone, fones, fone-de-ouvido, headsets), mousepad (mousepads), microfone, webcam, caixa-de-som (caixa de som, caixa, som), acessorios (acessórios, acessorio) |
| hardware | processador (cpu), placa-mae, memoria (ram), placa-de-video (gpu), hd (hdd), ssd, fonte (psu), gabinete (case) |
| monitores | monitores-gamer (monitor, monitores) |
| notebooks | notebook (notebooks, laptop, laptops) |

**Caminhos por loja** (`app/scrapers/<loja>/caminhos.py`; `-` = `None` = não confirmado, a loja pula a categoria). Verificados em 20/12/2026 por GET de leitura da 1ª página (HTTP 200 e nomes coerentes com a categoria):

| Canônico | Pichau | Kabum | Terabyte |
|---|---|---|---|
| mouse | `/perifericos/mouse` | `/perifericos/-mouse-gamer` | `/perifericos/mouse` |
| teclado | `/perifericos/teclado` | `/perifericos/teclado-gamer` | `/perifericos/teclado` |
| headset | `/perifericos/fone-de-ouvido` | `/perifericos/headset-gamer` | `/perifericos/fone-de-ouvido` |
| mousepad | `/perifericos/mousepad` | `/perifericos/mouse-pad` | - |
| microfone | `/perifericos/microfones` | `/perifericos/streamer/microfone-streamer` | `/perifericos/microfone` |
| webcam | `/perifericos/webcam` | `/perifericos/webcam-e-videoconferencia/webcam` | `/perifericos/webcam` |
| caixa-de-som | `/perifericos/caixa-de-som` | `/perifericos/caixa-de-som` | `/perifericos/caixa-de-som` |
| acessorios | `/perifericos/acessorios` | - | - |
| processador | `/hardware/processadores` | `/hardware/processadores` | `/hardware/processadores` |
| placa-mae | `/hardware/placa-m-e` | `/hardware/placas-mae` | `/hardware/placas-mae` |
| memoria | `/hardware/memorias` | `/hardware/memoria-ram` | `/hardware/memorias` |
| placa-de-video | `/hardware/placa-de-video` | `/hardware/placa-de-video-vga` | `/hardware/placas-de-video` |
| hd | `/hardware/hard-disk-e-ssd` | `/hardware/disco-rigido-hd` | - |
| ssd | `/hardware/ssd` | `/hardware/ssd-2-5` | `/hardware/hard-disk/ssd` |
| fonte | `/hardware/fonte` | `/hardware/fontes` | `/fontes` |
| gabinete | `/hardware/gabinete` | `/perifericos/gabinetes` | `/gabinetes` |
| monitores-gamer | `/monitores` | `/computadores/monitores` | `/monitores` |
| notebook | `/notebooks` | `/computadores/notebooks` | `/notebooks` |

Notebooks (22/12/2026): os três caminhos foram **validados na prática** com `tools/validar_caminho_categoria.py` (Kabum e Pichau por `requests`; Terabyte por Playwright em modo headless, sem ser barrada). A 1ª página de cada loja manteve a mesma URL final e trouxe itens "Notebook ...":

| Loja | Caminho principal | Produtos na 1ª página | Nomes aprovados | Observação |
|---|---|---|---|---|
| Kabum | `/computadores/notebooks` | 99 | 84% | Rejeitados: fonte, bateria, conector DC jack |
| Pichau | `/notebooks` | 28 com preço (194 cards; o resto esgotado) | 32% | Página mistura notebooks, bases, carregadores e tablets: **o filtro do scraper é essencial**. `/notebooks/notebooks` é 100% notebook, mas deixa de fora os gamer (`/notebooks/notebook-gamer`) |
| Terabyte | `/notebooks` | 6 com preço (23 cards; 17 esgotados) | 83% | Rejeitado: tablet |

A Pichau serve os cards no HTML (SSR) e a Kabum expõe o `__NEXT_DATA__` com a mesma estrutura nas buscas; a Terabyte renderiza os cards `.product-item` no navegador.

**Checagem da URL final.** Depois de cada acesso, os templates comparam só o *path* da URL final com o pedido (sem query string, barra final ou caixa). Se diferir (ex.: a Terabyte manda slug inválido para `/` com HTTP 200), levantam `ValueError` ("Redirecionado para pagina diferente da pedida"). Conferido nas coletas existentes: as 17 categorias da Kabum e as 18 da Pichau mantêm a mesma URL final, e 6 amostras da Terabyte (mouse, processador, monitores-gamer, fonte, ssd, memoria) também (nenhuma quebra). A única exceção legítima é a busca da Kabum (`/busca/notebook` redireciona para `/computadores/notebooks?search-term=notebook`), em que o path final só é aceito se começar com `/busca/` (ou `/search/`) ou for igual ao path da categoria principal da loja (`/computadores/notebooks`); redirecionamento para `/` ou outra categoria falha.

**Alternativas e fallback.** Cada `caminhos.py` mantém `CAMINHOS` (principal) e ganhou `ALTERNATIVAS` (tupla de caminhos de busca) e `caminhos_candidatos(canonico)` (principal + alternativas, sem `None` e sem duplicatas). Para `notebook`: Pichau `/search?q=notebook`, Kabum `/busca/notebook` e Terabyte `/busca?str=notebook` (as três testadas e aprovadas). O laço fica em `app/scrapers/base/fallback_caminhos.py` e é usado pelos templates em `pesquisar_produto`:
- passa ao próximo candidato em HTTP 404, zero cards ou URL final diferente;
- também passa ao próximo candidato quando o principal traz cards, mas nenhum nome pertence à categoria (categorias com filtro e com alternativas), com o motivo "nenhum item da categoria";
- bloqueio (403/429/503 ou Cloudflare persistente) **não** aciona o fallback: o erro sobe, para não enganar o circuit breaker;
- registra `caminho_usado` (e `usou_alternativa`); se todos falharem, levanta `ValueError` listando as tentativas;
- quando o caminho usado é uma alternativa (busca), `extrair_produtos` aplica obrigatoriamente `nome_pertence_a_categoria` e descarta os acessórios (a busca traz "Memória Para Notebook", "Monitor Portátil", "Tablet"), mesmo que a categoria não esteja em `CATEGORIAS_COM_FILTRO_SCRAPER`.

**Validador.** Sem banco e sem `.env`:

```
.\.venv\Scripts\python.exe tools\validar_caminho_categoria.py --lojas kabum pichau terabyte
```

Opções: `--lojas`, `--categorias` (padrão `notebook`), `--max-paginas` (padrão 1), `--limiar` (padrão 0,7) e `--json`. Testa o principal e cada alternativa (um navegador novo por candidato na Terabyte, pois a Cloudflare desafia a 2ª navegação da sessão). Um candidato é aprovado se o path final for igual ao pedido, houver ao menos 5 produtos e pelo menos 70% dos nomes passarem no filtro. Sai com código 1 se alguma loja ficar sem candidato aprovado. Se a Terabyte for barrada no modo headless, tente `$env:SCRAPER_HEADLESS="false"`.

**Decisão sobre o filtro.** `notebook` entrou em `CATEGORIAS_COM_FILTRO_SCRAPER` (e, por consequência, em `CATEGORIAS_COM_FILTRO_LISTAGEM`): numa amostra real de 307 nomes (Kabum, Pichau e Terabyte, categorias e buscas), os 120 rejeitados eram todos acessórios, memórias, tablets ou monitores portáteis, e nenhum notebook verdadeiro foi descartado. Ajustes da regra: "base" e "fonte" são aceitas quando o nome já começa por notebook (podem ser especificação) e continuam proibidas na regra secundária ("Base para Notebook Cooler", "Fonte para Notebook Dell"); "Galaxy Book" passou a valer como notebook ("Capa para Galaxy Book4" e "Galaxy Buds" seguem rejeitados); nome que *começa* por memória, tablet, SSD, HD, monitor, estação ou caneta não é notebook ("Memória Notebook Hiksemi"). Acessórios de notebook (suporte, base, cooler, carregador, fonte, bateria, mochila, capa, bolsa, maleta, sleeve, película, adaptador, cabo, dock) são rejeitados por nome; "teclado" e "tela" não entram, pois aparecem nas specs de notebooks reais. Risco conhecido: notebook cujo nome não cita "notebook" nem a marca de linha conhecida (ex.: só "Dell Inspiron 15") seria descartado; reavalie com o validador se aparecer.

Observações: na Terabyte, caminhos inexistentes redirecionam para uma página genérica (`/`, `/hardware`, `/perifericos`) com HTTP 200, por isso `mousepad` e `hd` ficam sem caminho; a listagem `/monitores` traz alguns itens que não são monitor (TV, lightbar). Na Kabum, `/hardware/ssd-2-5` é a categoria pai dos SSD (subcategorias `ssd-sata`, `ssd-m-2-sata`, `ssd-pcie-nvme` e `ssd-externo-portatil`); a 1ª página já traz SATA 2,5", M.2 SATA e NVMe (48 de 100 itens são M.2/NVMe), então M.2 está coberto. Na Pichau, `hd` usa a lista `hard-disk-e-ssd`, que na prática só tem HDs (145 HD e 1 SSHD). Os templates por grupo (`perifericos`, `hardware`, `monitores`, `notebooks`) existem nas três lojas e só diferem pelo nome; o caminho vem sempre da tabela.

Para incluir outra categoria, adicione uma entrada no dicionário `CAMINHOS_CATEGORIA` do template da loja.

Outros ajustes:
- O `PichauPerifericosExecucao` virou uma subclasse da execução genérica.
- O `Referer` errado nos scrapers da Kabum e da Terabyte foi corrigido.

### 2.3 Validação dos dados (`validacao.py`)

**Itens fora do tipo** (`app/scrapers/relevancia.py`, fonte única, só stdlib): o nome normalizado precisa começar pelo tipo da categoria (ex.: monitor, processador). Se não começar, uma regra secundária aceita o nome quando a palavra do tipo aparece nas 3 primeiras palavras (em qualquer posição para monitor e processador) e o nome não tem palavra de acessório (case, adaptador, suporte, para, cooler, kit, combo, TV, lightbar etc.; "kit" é liberado em memória). Exemplos aceitos: "Samsung SSD Sata 870 Evo", "Samsung Odyssey G5 Monitor", "AMD Ryzen 5 5600 Processador", "Módulo de Memória 8GB". A mesma regra é usada em dois lugares:
- **Scraper:** descarta com o motivo `fora_da_categoria`, só nas categorias de `CATEGORIAS_COM_FILTRO_SCRAPER`: processador, placa-mae, memoria (aceita "Kit 2 Memória..."), placa-de-video, fonte, gabinete, monitores-gamer e notebook. Foram as que, numa amostra real do banco DEV e das fixtures, não tiveram nenhum falso negativo.
- **API, listagem (`/api/produtos`):** esconde itens fora do tipo só nas categorias de `CATEGORIAS_COM_FILTRO_LISTAGEM` (as 8 do scraper mais mouse, mousepad, webcam, caixa-de-som e microfone, sem falso negativo na amostra). As demais (teclado, headset, hd, ssd...) não são filtradas, para não esconder produtos reais como "Samsung SSD...". `incluir_fora_do_tipo=true` traz tudo de volta.
- **API, ranking (`/api/menores-precos`):** usa as regras de todas as categorias.
- Mouse, teclado, headset, hd, ssd e outras não entram no filtro do scraper, porque há nomes que começam pela marca ("Samsung SSD...", "Alienware ... Headset").
- Ordem dos motivos por produto: campos inválidos e preço, URL, `preco_original_menor`, `fora_da_categoria` e por último `duplicado`. Se mais de 80% de uma coleta cair em `fora_da_categoria`, o log avisa (caminho da loja provavelmente errado).


Um item só é gravado se:
- o preço for maior que 0, finito, com no máximo 2 casas decimais e menor que R$ 100.000;
- o nome não estiver vazio e tiver até 255 caracteres;
- a URL, quando existir, for absoluta (`http` ou `https`) e do domínio da própria loja (`kabum.com.br.evil.com` é recusada);
- não for duplicado na mesma coleta;
- o `preco_original`, quando existir, for maior ou igual ao preço.

Os itens esgotados e sem preço são descartados antes, com o motivo `esgotado_sem_preco`.

### 2.4 API (`api/`)

- `api/main.py`: aplicação FastAPI. Serve os endpoints em `/api/...` e o dashboard em `/`.
- `api/routers/painel.py`, `produtos.py` e `historico.py`: as rotas.
- `api/services/consultas.py`: as consultas SQL, todas parametrizadas, e o agrupamento dos produtos.
- `api/schemas.py`: os modelos de resposta (Pydantic).
- `api/deps.py`: a sessão do banco e o filtro que recusa o caractere nulo nos textos.

Detalhes na seção 6.

### 2.5 Dashboard (`web/`)

`web/index.html`, `web/app.js` e `web/styles.css`, em tema escuro com a paleta do visualizer desktop (`#0f1226`, `#141a33`, `#9b5cff`):

- **Cabeçalho:** busca de produtos, filtros de loja e categoria e o botão "Atualizar".
- **4 indicadores:** total de produtos, lojas, última coleta e maior queda de preço em 7 dias.
- **Tabela de produtos:**
  - preço de cada loja lado a lado, com o menor preço em verde e o selo "menor preço";
  - desconto em relação ao preço original;
  - link para o produto;
  - ordenação e paginação.
- **Abas de grupo:** Todos, Periféricos, Hardware e Monitores. Elas filtram a tabela, o ranking e as opções do seletor de categoria.
- **Seletor de categoria:** opções agrupadas por grupo (`<optgroup>`).
- **Ranking de menores preços por categoria:** em grade, agrupado por grupo; categorias sem preço recente não aparecem e itens fora do tipo (ex.: Smart TV em monitores) são filtrados por nome.
- **Linha do tempo:** ao clicar num produto, abre um gráfico com uma linha por loja (Chart.js 4.4.3 via CDN, com verificação de integridade SRI).
- **Últimas execuções:** status, itens, duração e erro de cada coleta.

Segurança do front:
- O texto entra só por `textContent`, nunca `innerHTML`.
- Links só são criados para URLs `http` ou `https` e abrem com `rel="noopener noreferrer"`.
- Uma busca nova cancela a anterior, para não mostrar resultado fora de ordem.

---

## 3. Resultado da coleta real (19/12/2026)

| Loja | Categoria | Encontrados | Gravados | Descartados (motivo) | Status |
|---|---|---|---|---|---|
| Pichau | mouse | 669 | 170 | 499 (esgotado, sem preço) | sucesso |
| Pichau | teclado | 1092 | 242 | 850 (esgotado) | sucesso |
| Pichau | headset | 658 | 180 | 478 (esgotado) | sucesso |
| Kabum | mouse | 300 | 300 | 0 | sucesso |
| Kabum | teclado | 300 | 300 | 0 | sucesso |
| Kabum | headset | 300 | 300 | 0 | sucesso |
| Terabyte | mouse | 152 | 28 | 124 (esgotado) | sucesso |
| Terabyte | teclado | 152 | 67 | 85 (esgotado) | sucesso |
| Terabyte | headset | 152 | 71 | 81 (esgotado) | sucesso |

Conferência dos valores:
- **Banco:**
  - nenhum preço nulo ou menor ou igual a zero;
  - nenhum nome vazio;
  - 100% das URLs absolutas e do domínio da loja;
  - nenhuma duplicata na mesma coleta.
- **Kabum:** 60 preços comparados com a página renderizada. 59 bateram e 1 não foi encontrado na página para comparar.
- **Pichau:** o preço gravado é o à vista. Em 5 produtos conferidos ele estava exatamente 15% abaixo do parcelado (razão de 0,85).
- **Terabyte:** só conferido pelo card da listagem. A página de produto fica atrás do Cloudflare.
- **API x banco:** 8 preços e todos os totais (produtos, categorias, coletas) batem com consultas diretas.

Relatórios completos: `tests/evidencias/execucao_lojas_20261219_160628.json` e `.txt`. A recoleta da Pichau mouse está em `execucao_lojas_20261219_161331.*`.

> **Incidente:** um teste de integração antigo apagava os dados de Pichau mouse no DEV, e o histórico de 03/12 e 04/12 dessa categoria foi perdido. O teste foi corrigido e agora roda dentro de uma transação desfeita no final. As contagens do banco foram conferidas antes e depois dos testes e ficaram idênticas.

---

## 4. Como rodar o projeto

Todos os comandos são para PowerShell, **a partir da raiz do projeto** (`d:\Projetos\PreçosPerifericos`).

### 4.1 Pré-requisitos (uma vez)

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r Requirements.txt
.\.venv\Scripts\python.exe -m playwright install chromium
```

Crie o `.env.dev` a partir do `.env.dev.example` (ignorado pelo git) com os dados do banco DEV:

```
DB_HOST=localhost
DB_PORT=5432
DB_NAME=pcprice_Dev
DB_USER=...
DB_PASSWORD=...
SCRAPER_HEADLESS=true
```

Para testar a conexão:

```powershell
.\.venv\Scripts\python.exe -m tests.test_connection
```

### 4.2 Preparar o banco DEV (uma vez, ou após um banco novo)

```powershell
.\.venv\Scripts\python.exe tools\migrar_historico_precos.py
.\.venv\Scripts\python.exe tools\inserir_sites.py
.\.venv\Scripts\python.exe tools\inserir_tipos_produto.py
```

Os três scripts abortam se o banco configurado não for `pcprice_Dev`. Todos aceitam `--simular` (mostra o que seria feito, sem abrir sessão de escrita). Para criar tudo de uma vez num banco vazio (tabelas base, views, sites e tipos), use `tools\preparar_banco.py` (seção 10.4).

### 4.3 Rodar os scrapers

Todas as lojas e todos os tipos ativos de `public.tipos_produto` (normalizados para o canônico):

```powershell
.\.venv\Scripts\python.exe tools\executar_todas_lojas.py
```

Só algumas lojas ou categorias (aceita canônicos, aliases e grupos `perifericos`, `hardware`, `monitores`, `notebooks` ou `todas`):

```powershell
.\.venv\Scripts\python.exe tools\executar_todas_lojas.py --lojas kabum terabyte --categorias mouse hardware
```

Sem coletar nada:

```powershell
.\.venv\Scripts\python.exe tools\executar_todas_lojas.py --listar    # matriz canônico x loja (caminhos)
.\.venv\Scripts\python.exe tools\executar_todas_lojas.py --dry-run   # plano de execução, sem acessar sites nem gravar
```

`--dry-run` não acessa as lojas, mas precisa do banco DEV acessível: ele lê `tipos_produto` para saber as categorias. `--listar` não usa o banco.

Limites padrão de páginas por loja: Pichau 30 (`PICHAU_MAX_PAGINAS`, 200 itens por página), Kabum 3 (`KABUM_MAX_PAGINAS`, 100 itens por página) e Terabyte 3 (`TERABYTE_MAX_PAGINAS`, só a primeira carga na prática). `--max-paginas` sobrescreve os três.

Outras opções: `--max-paginas N` (limite de páginas por categoria) e `--pausa S` (segundos entre execuções, padrão 3).

- Categoria sem caminho confirmado na loja fica `pulado`: não é falha, não grava em `execucao_scraper` e não muda o código de saída.
- Circuit breaker: 3 falhas seguidas de bloqueio (403, 429, 503 ou Cloudflare) numa loja fazem o resto dela ser pulado ("loja bloqueada").

- As lojas rodam em sequência, com uma pausa entre elas e nunca em paralelo.
- No final aparece uma tabela-resumo: loja, categoria, coletados, válidos, descartados e o motivo, status e erro.
- O relatório é salvo em `tests/evidencias/execucao_lojas_<YYYYmmdd_HHMMSS>_<loja>.json` e `.txt` (`<loja>` é o nome da loja, ou `todas` quando a execução cobre mais de uma).

Fluxo antigo, por site (usa `SITES_ENABLED` quando não há `--site`):

```powershell
.\.venv\Scripts\python.exe main.py --site pichau
```

Algo falhou ou veio errado? Siga o passo a passo em [DEBUG.md](DEBUG.md).

### 4.4 Abrir o dashboard

```powershell
.\.venv\Scripts\python.exe -m uvicorn api.main:app --reload
```

- **Dashboard:** http://127.0.0.1:8000
- **Documentação interativa da API (Swagger):** http://127.0.0.1:8000/docs

O gráfico de linha do tempo carrega o Chart.js por CDN e precisa de internet. Sem ela, a página mostra um aviso no lugar do gráfico.

### 4.5 Montar a linha do tempo (coleta diária)

Com uma coleta por dia, o gráfico ganha um ponto por dia. Para agendar no Agendador de Tarefas do Windows:

- **Programa:** `d:\Projetos\PreçosPerifericos\.venv\Scripts\python.exe`
- **Argumentos:** `tools\executar_todas_lojas.py`
- **Iniciar em:** `d:\Projetos\PreçosPerifericos`
- **Gatilho:** diário

A "maior queda em 7 dias" só aparece quando há pelo menos 2 dias de coleta na janela.

---

## 5. Como rodar os testes

Testes unitários e de API, sem gravar no banco:

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -p "test_*.py" -v
```

Resultado esperado: **69 testes, OK, 3 pulados**. Os 3 pulados são os de integração.

Incluindo os testes de integração com o banco DEV:

```powershell
$env:RUN_DB_INTEGRATION="1"; .\.venv\Scripts\python.exe -m unittest discover -s tests -p "test_*.py" -v
Remove-Item Env:RUN_DB_INTEGRATION
```

Resultado esperado: **69 testes, OK, 0 pulados**. Os testes de integração rodam dentro de uma transação que é desfeita no final e não deixam dados no banco.

Um arquivo específico:

```powershell
.\.venv\Scripts\python.exe -m unittest tests.test_api -v
```

| Arquivo | O que testa |
|---|---|
| `test_validacao.py` | Regras de validação: preço, nome, URL, duplicatas, preço original |
| `test_lojas_templates.py` | Extração da Kabum e da Terabyte a partir de HTML real salvo em `tests/fixtures/`, sem rede |
| `test_execucao_generica.py` | Execução genérica: sucesso, falha, rollback, registro em `execucao_scraper` |
| `test_api.py` | Endpoints da API com `TestClient` |
| `test_qa_extra.py` | Casos-limite e segurança: URLs hostis, preços extremos, injeção SQL, caractere nulo, path traversal, ausência de XSS no `app.js`, parâmetros inválidos (422) |
| `test_pichau_perifericos_flow.py` | Fluxo da Pichau: unitário e integração com o banco (`RUN_DB_INTEGRATION=1`) |
| `test_base_scraper.py` | `BaseScraper` e `SiteFactory` |
| `test_category_routing.py` | Roteamento de categoria para o template |
| `test_connection.py` | Conexão com o banco |

Na primeira execução, o Windows às vezes bloqueia uma DLL do SQLAlchemy ("Application Control policy"). Rodar de novo resolve.

---

## 6. API: referência

Para uma explicação do que a API faz e das regras por trás dos resultados, veja [API.md](API.md).

Base: `http://127.0.0.1:8000`. Todas as rotas são `GET` e respondem em JSON. Parâmetros inválidos retornam **422**; recursos inexistentes, **404**.

**Regras gerais**
- Um preço é "atual" se foi coletado nos últimos `PRECO_VALIDADE_DIAS` dias (padrão: 7). Preços mais antigos ficam marcados como `desatualizado` e não entram na disputa de menor preço.
- Os produtos de lojas diferentes são agrupados pelo **nome normalizado e a marca**: sem acento, em minúsculas e sem pontuação. Nomes muito diferentes entre lojas não se juntam.
- As categorias são canônicas (`mouse`, `headset`, `placa-mae`, `monitores-gamer`...; ver seção 2.2) e pertencem a um grupo: `perifericos`, `hardware`, `monitores` ou `notebooks`. Aliases e valores legados de `tipos_produto` (`fone`, `caixa de som`, `acessórios`) caem no canônico.

### `GET /api/kpis`
Indicadores do topo do dashboard.

```json
{
  "total_produtos": 1658,
  "total_lojas": 3,
  "total_coletas": 6282,
  "ultima_coleta": "2026-12-19T16:13:31",
  "maior_queda_7d": null
}
```
`maior_queda_7d` traz `nome`, `loja`, `preco_inicial`, `preco_final`, `queda_pct` e `dias`. Fica `null` até haver 2 dias de coleta na janela.

### `GET /api/produtos`
Lista os produtos agrupados, com o preço de cada loja.

| Parâmetro | Tipo | Padrão | Descrição |
|---|---|---|---|
| `q` | texto (até 100) | — | Busca no nome e na marca; todos os termos precisam aparecer |
| `loja` | texto | — | `Pichau`, `Kabum` ou `Terabyte` |
| `categoria` | texto | — | Canônico ou alias (ex.: `mouse`, `ssd`, `cpu`) |
| `grupo` | texto | — | `perifericos`, `hardware`, `monitores` ou `notebooks` (outro valor: 422) |
| `ordem` | enum | `menor_preco` | `menor_preco`, `maior_preco`, `nome`, `economia` ou `lojas` |
| `incluir_antigos` | bool | `false` | Inclui preços fora da validade |
| `incluir_fora_do_tipo` | bool | `false` | Inclui itens cujo nome não combina com a categoria (acessórios, TV, combos) |
| `page` | int ≥ 1 | 1 | Página |
| `por_pagina` | int 1–100 | 25 | Itens por página |

Exemplo: `/api/produtos?q=razer&categoria=mouse&ordem=menor_preco` (os valores abaixo ilustram só o formato da resposta)

```json
{
  "total": 93, "pagina": 1, "por_pagina": 25,
  "itens": [{
    "id": "f0f9d6313084",
    "nome": "Mini Mouse Logitech M185",
    "marca": "Logitech",
    "categoria": "mouse",
    "menor_preco": 72.99,
    "loja_menor_preco": "Pichau",
    "comparavel": false,
    "economia_pct": null,
    "lojas": [{
      "loja": "Pichau", "id_site": 2, "nome_produto": "...",
      "preco": 72.99, "preco_original": null, "desconto_pct": null,
      "disponivel": null, "url": "https://www.pichau.com.br/...",
      "data_pesquisa": "2026-12-19T16:13:31", "desatualizado": false, "menor_preco": true
    }]
  }]
}
```
- `comparavel` é `true` quando o produto tem preço recente em 2 ou mais lojas.
- `economia_pct` é a diferença percentual entre a loja mais cara e a mais barata.

### `GET /api/produtos/historico`
Série diária de preços de um produto, com uma série por loja. É a base do gráfico.

| Parâmetro | Descrição |
|---|---|
| `id` | O `id` retornado em `/api/produtos` (6 a 40 caracteres) |
| `nome` | Ou o nome exato do produto numa loja |

É preciso informar `id` ou `nome`; sem nenhum dos dois, a resposta é 422. Produto inexistente retorna 404.

```json
{
  "nome": "Mini Mouse Logitech M185",
  "series": [
    { "loja": "Pichau", "nome_produto": "...", "pontos": [ { "dia": "2026-12-19", "preco": 72.99 } ] }
  ]
}
```
Cada ponto é o **menor preço do dia** naquela loja, vindo da view `v_historico_diario`.

### `GET /api/menores-precos`
Ranking dos produtos mais baratos por categoria, só com preços atuais; o nome precisa começar pelo tipo da categoria (filtra acessórios), quando há regra para ela. Ordenado por grupo e categoria.

| Parâmetro | Padrão | Descrição |
|---|---|---|
| `categoria` | todas | Canônico ou alias |
| `grupo` | todos | `perifericos`, `hardware`, `monitores` ou `notebooks` (outro valor: 422) |
| `limite` | 5 | Itens por categoria (1 a 50) |

```json
[ { "categoria": "mouse", "grupo": "perifericos", "itens": [ { "id": "...", "nome": "...", "loja": "Terabyte", "preco": 6.99, "preco_original": null, "url": "https://..." } ] } ]
```

### `GET /api/maiores-precos`
Mesmos parâmetros, validações e formato de resposta de `/api/menores-precos`, mas ordenado do maior para o menor preço. O preço de um produto é o **menor** preço entre as lojas com oferta válida (disponível e dentro da validade), o mesmo usado no ranking dos mais baratos; "mais caro" é o produto com o maior desses preços na categoria. A loja, o preço e a URL são os da oferta mais barata. Aplicam-se a mesma relevância por nome e a mesma ordem de categorias. Limitação: `acessorios` não tem regra de relevância, então pode trazer outliers.

No dashboard, as abas "Mais baratos" e "Mais caros" do painel de ranking alternam entre os dois endpoints; os filtros de grupo e categoria valem para os dois.

### `GET /api/lojas`
Lojas cadastradas: `id_site`, `nome`, `link`, `ativo`, `produtos` (com preço atual) e `ultima_coleta`.

### `GET /api/categorias`
Categorias com preço atual, ordenadas por grupo e nome: `[{ "categoria": "mouse", "grupo": "perifericos", "produtos": 498 }, ...]`.

### `GET /api/execucoes`
Últimas execuções dos scrapers, lidas de `execucao_scraper`.

| Parâmetro | Padrão | Descrição |
|---|---|---|
| `limite` | 20 | 1 a 100 |

Campos: `id`, `loja`, `categoria`, `iniciado_em`, `finalizado_em`, `duracao_s`, `status` (`sucesso` ou `falha`), `itens_coletados` e `mensagem_erro`.

### `GET /`
Serve o dashboard (`web/index.html`, `app.js`, `styles.css`).

### Segurança da API
- Todas as consultas usam parâmetros ligados. Os curingas `%`, `_` e `\` da busca são escapados, e tentativas como `'; DROP TABLE sites; --` não têm efeito.
- O caractere nulo em qualquer texto retorna 422.
- Path traversal (`/../config/...`) retorna 404.
- A API **não tem autenticação**. Por padrão o uvicorn escuta só em `127.0.0.1`. Não exponha a API na rede sem antes adicionar autenticação e desligar o `/docs` (`API_DOCS=false`).
- Em PROD (Docker), a porta é publicada só em `127.0.0.1:8000`; para acesso externo, ponha um proxy reverso com autenticação na frente (seção 10.8). `GET /api/saude` é o healthcheck e não consulta o banco.

---

## 7. Variáveis de ambiente

| Variável | Padrão | Uso |
|---|---|---|
| `DATABASE_URL` ou `DB_HOST`, `DB_PORT`, `DB_NAME`, `DB_USER`, `DB_PASSWORD` | — | Conexão com o PostgreSQL |
| `SCRAPER_HEADLESS` | `true` | `false` abre o navegador visível (pode ajudar contra bloqueio) |
| `SITES_ENABLED` | `kabum,pichau,amazon,terabyte` | Lojas do `main.py` |
| `PRODUCT_NAME` / `PRODUTOS_PESQUISA` | — | Categoria ou categorias do `main.py` |
| `PICHAU_MAX_PAGINAS` | 30 | Limite de páginas da Pichau |
| `KABUM_MAX_PAGINAS` | 3 | Limite de páginas da Kabum (100 itens por página) |
| `TERABYTE_MAX_PAGINAS` | 3 | Limite de páginas da Terabyte |
| `<LOJA>_URL`, `<LOJA>_USER_AGENT` | — | Sobrescreve a URL e o user-agent de uma loja |
| `PRECO_VALIDADE_DIAS` | 7 | Janela de "preço atual" na API |
| `RUN_DB_INTEGRATION` | — | `1` ativa os testes de integração |
| `ENV_FILE` | — | Caminho (relativo à raiz ou absoluto) do arquivo de variáveis; substitui `.env.dev`/`.env.prod`. Arquivo inexistente é erro (seção 10.2) |
| `APP_ENV` | `dev` | `dev` só opera no banco `pcprice_Dev`; `prod` exige `PROD_DB_NAME` (seção 10.2) |
| `APP_CONTEXTO` | — | `docker` (definido pelo Dockerfile); o agendador recusa `APP_ENV=prod` sem ele |
| `PROD_DB_NAME`, `PROD_DB_HOST` | — | Trava de PROD: nome exato do banco (obrigatório) e host esperado (opcional) |
| `SITE` | — | Loja do serviço de coleta (`kabum`, `pichau` ou `terabyte`); uma só por serviço. Vence `COLETA_LOJAS` |
| `HORA` | — | Horários `HH:MM` da coleta, separados por `\|` ou `,` (ex.: `"13:00\|18:00"`, sempre entre aspas no YAML). Vence `COLETA_HORARIOS` |
| `DIAS` | vazio = todos os dias | Dias do mês, ex.: `1,10,20,ultimo`; vazio/ausente/`todos`/`*` = todo dia. Vence `COLETA_DIAS` |
| `COLETA_DIAS` | todos os dias | Nome canônico de `DIAS` (padrão global) |
| `COLETA_HORARIOS` | — | Nome canônico de `HORA`; obrigatório se `HORA` não existir |
| `COLETOR_COM_NAVEGADOR` | — | Definida pelo Dockerfile: `false` nas imagens leves (Kabum/Pichau), `true` na Terabyte; `false` + loja Terabyte recusa a coleta |
| `COLETA_TZ` | `America/Sao_Paulo` | Fuso da agenda |
| `COLETA_TOLERANCIA_MIN` | 15 | Atraso máximo (min) para ainda executar um disparo |
| `COLETA_LOJAS`, `COLETA_CATEGORIAS`, `COLETA_PAUSA` | vazio | Restringem lojas (várias, para `--agora`; no modo agendado use `SITE`)/categorias e definem a pausa entre execuções; vazio = tudo |
| `COLETA_RELATORIO_DIR` | `tests/evidencias` | Pasta dos relatórios JSON/TXT da coleta (no Docker: `/app/data/relatorios`) |
| `SCRAPER_NO_SANDBOX` | `false` | `true` inicia o Chromium com `--no-sandbox` (só se não subir no container) |
| `API_DOCS` | `true` | `false` desliga `/docs`, `/redoc` e `/openapi.json` |

---

## 8. Limitações conhecidas

- **Histórico curto:** quase tudo tem só a coleta de 19/12. A linha do tempo cresce com coletas diárias (seção 4.5).
- **Comparação entre lojas limitada:** só cerca de 14 produtos casam entre lojas pelo nome normalizado. O agrupamento também pode juntar variantes da mesma loja, como "Wooting 80he" e "80he+", e mostrar só uma.
- **Kabum:** a coleta para em 3 páginas (300 itens) por categoria, de cerca de 10 disponíveis.
- **Terabyte:**
  - depende de passar pelo Cloudflare e pode ser bloqueada em outro dia; a falha fica registrada e as outras lojas seguem;
  - só coleta a primeira carga de cada categoria.
- **Pichau:** o campo `disponivel` não é preenchido e `preco_original` fica vazio.
- **Acessórios:** suportes, adesivos e itens parecidos aparecem nas listagens das lojas. O scraper descarta os de 8 categorias, incluindo `notebook` (seção 2.3); nas demais, a listagem da API esconde os de mouse, mousepad, webcam, caixa-de-som e microfone (por nome), e `incluir_fora_do_tipo=true` os mostra.
- **Cobertura por loja:** categorias sem caminho confirmado (tabela da seção 2.2) são puladas. As páginas novas de hardware, monitores e notebooks ainda não tiveram uma coleta real gravada; os caminhos foram validados só por leitura da 1ª página. Volume maior pode exigir `--max-paginas`.
- **Banco:** os aliases continuam existindo em `tipos_produto`, mas só o canônico recebe dados novos; dados antigos gravados em aliases seguem aparecendo no dashboard pelo mapeamento.
- **Dashboard:** o botão "Atualizar" não atualiza as contagens dos filtros. Cliques rápidos em dois produtos podem mostrar o histórico errado no painel.

## 9. Pendências apontadas na revisão de código

| Prioridade | Item |
|---|---|
| Média | Adicionar `.cache_cookies/` ao `.gitignore`, porque guarda cookies de sessão das lojas. Avaliar o mesmo para `tests/evidencias/`, `Pagina inicial.html`, `Pagina mouse.html` e `_patch.diff` |
| Média | `parse_preco_brl`: um texto com ponto final, como "R$ 99,90.", vira 9990,00. Remover a pontuação final antes de converter |
| Média | A proteção do banco DEV (`tools/guarda_ambiente.py`) só compara o nome do banco e só existe nos scripts de `tools/`. A coleta por `main.py` ou `run_scraper` grava no banco que estiver no `.env.dev` |
| Média | A API lê a view `v_preco_atual` inteira a cada requisição. Aplicar cache ou filtrar por data no SQL antes de o histórico crescer |
| Média | `run_scraper.py` importa `scrapers.base.execucao`, o que depende do mapeamento do `sys.path`. Trocar por `app.scrapers...` e resolver a árvore legada `scrapers/` |
| Média | A coleta exige que `migrar_historico_precos.py` tenha rodado; sem isso, o INSERT falha |
| Baixa | Cache de cookies corrompido derruba o scraper. Fixar a versão do `httpx` no `Requirements.txt` |

---

## 10. Deploy em PROD (Docker)

O `docker-compose.yml` sobe quatro serviços: **`coletor-kabum`**, **`coletor-pichau`** e **`coletor-terabyte`** (uma imagem e um agendador por loja, cada um com `SITE`, `HORA` e `DIAS` próprios; coletam todas as categorias ativas da sua loja) e **`api`** (API + dashboard). O PostgreSQL de PROD fica **fora** do compose.

### 10.1 Pré-requisitos

Ainda não tem o banco no Docker? Siga antes o [BANCO_DOCKER.md](BANCO_DOCKER.md).

- Docker e Docker Compose v2 **>= 2.24** (o `env_file` com `required: false` exige; em versão anterior troque o bloco por `env_file: stack.env` ou `.env.prod`).
- Um PostgreSQL de PROD acessível pelo container, com um banco **vazio ou já preparado** (nunca `pcprice_Dev`).
- `cp .env.prod.example .env.prod` e preencher (valores `CHANGE_ME`). O `.env.prod` é ignorado pelo git e pelo `.dockerignore`: segredos não entram na imagem nem no repositório.
- Banco no próprio host: `DB_HOST=host.docker.internal` e, no Linux, descomentar o bloco `extra_hosts` (`host.docker.internal:host-gateway`) nos serviços do compose.

### 10.2 Separação DEV/PROD

- `APP_ENV=dev` (padrão): scripts e coleta só operam em `pcprice_Dev` (comportamento de sempre).
- `APP_ENV=prod`: recusa o banco `pcprice_Dev`, exige `PROD_DB_NAME` igual (sem diferenciar maiúsculas) ao banco da conexão e, se `PROD_DB_HOST` existir, igual ao host. Qualquer divergência aborta com `ABORTADO: ...`.
- `PROD_DB_HOST` não definido gera um aviso no log (o host não é conferido); o valor `CHANGE_ME` (também em `PROD_DB_NAME`) é recusado com erro claro.
- **Regra do container:** com `APP_ENV=prod`, o agendador, `executar_todas_lojas.py` e todos os scripts de preparação (`preparar_banco.py` e os 4 de migração/cadastro) exigem `APP_CONTEXTO=docker` (definido pelo Dockerfile), para que um `.env.prod` no notebook nunca dispare coleta ou escrita. Exceções: `--simular` (preparação) e `--dry-run` (coleta) não escrevem nada e funcionam fora do container; e o escape explícito `--permitir-fora-docker` nos CLIs `tools/executar_todas_lojas.py` e de preparação (o agendador `python -m coletor` não tem escape). O escape não dispensa as demais travas (`PROD_DB_NAME`); em `executar_todas_lojas.py` ele exige também `--confirmar-banco NOME` (nome exato do banco), como na preparação (`--dry-run` e `--listar` não exigem).
- Scripts de preparação de banco fora do DEV exigem `--confirmar-banco NOME` com o nome exato do banco.
- **API:** com `APP_ENV=prod`, o startup da API valida banco/host contra `PROD_DB_NAME`/`PROD_DB_HOST` e falha rápido (sem senha na mensagem) se divergirem. Com `APP_ENV=dev` (padrão) a API não valida o alvo (comportamento de sempre).

### Ambientes DEV e PROD (arquivos de variáveis)

Cada ambiente tem o seu arquivo, nunca versionado (só os modelos `.env.dev.example` e `.env.prod.example` vão para o git):

| Ambiente | Arquivo | Como é lido |
|---|---|---|
| DEV (notebook) | `.env.dev` | `config/arquivo_env.py` carrega no import (`APP_ENV=dev` é o padrão) |
| PROD (Docker) | `.env.prod` e/ou `stack.env` | Só via `env_file` do `docker-compose.yml` (ambos opcionais; `stack.env` é o arquivo que o Portainer gera a partir das Environment variables e vence o `.env.prod`); no container (`APP_CONTEXTO=docker`) nenhum arquivo é lido pelo código. O `environment:` do compose vence o `env_file` (`APP_ENV: prod` não é sobrescrevível). Sem nenhum dos dois, `PROD_DB_NAME` falta e a conexão falha fechada com `AmbienteInvalido` |

- Fora do Docker, `APP_ENV=prod` lê somente `.env.prod` (nunca `.env`/`.env.dev`); sem esse arquivo, usa apenas as variáveis do processo.
- Compatibilidade DEV: sem `.env.dev` e com um `.env` antigo, o `.env` é usado com aviso para renomear; com os dois, vale `.env.dev` (com aviso).
- `ENV_FILE=caminho` escolhe outro arquivo. Variáveis já definidas no processo nunca são sobrescritas.
- Anti-contaminação: se o arquivo declara `APP_ENV` diferente do ambiente selecionado (ex.: `.env.dev` com `APP_ENV=prod`), o carregamento falha com `AmbienteInvalido`.
- As travas de banco (seção 10.2) continuam valendo em qualquer caso.
- Em PROD, `DB_NAME` (ou `DATABASE_URL`) é obrigatório: sem ele a conexão cai no `app.conf`/padrão e a guarda bloqueia dizendo que o banco difere de `PROD_DB_NAME`. `PROD_DB_HOST` é só o host (sem porta; a porta fica em `DB_PORT`) e deve ser igual ao de `DB_HOST`/`DATABASE_URL`.
- `database/connection.py` valida o alvo sempre que `APP_ENV=prod`: banco/host da conexão precisam bater com `PROD_DB_NAME`/`PROD_DB_HOST`, senão levanta `AmbienteInvalido` já no import (visualizadores, `main.py` e demais scripts incluídos). Não exige Docker; em DEV nada muda.
- **O `.env.prod` não deve ficar no notebook de desenvolvimento.** Ele existe só no servidor/host do Docker; assim, mesmo com `APP_ENV=prod` no shell, nada em DEV encontra credenciais de PROD.

### 10.3 Build e conferência da agenda

> **Atenção:** o build Docker ainda não foi testado nesta máquina (sem Docker disponível); a primeira build em PROD é o primeiro teste real. Faça o smoke test do item 10.5 antes de `up -d`.

```bash
docker compose build
docker compose run --rm coletor-kabum --mostrar-agenda
```

`--mostrar-agenda` valida `SITE`/`HORA`/`DIAS` (ou os nomes canônicos `COLETA_*`) e lista a loja e as próximas 5 coletas; não acessa o banco nem as lojas. Imagens (targets do Dockerfile): `precos-coletor-kabum:prod` e `precos-coletor-pichau:prod` (`python:3.12-slim`, sem navegador), `precos-coletor-terabyte:prod` (base `mcr.microsoft.com/playwright/python:v<versão do playwright em Requirements.lock>-noble`, com Chromium; só a Terabyte usa navegador) e `precos-api:prod` (`python:3.12-slim`, sem navegador). O `SITE` é fixado em cada imagem e repetido no compose; a imagem leve recusa a Terabyte (`COLETOR_COM_NAVEGADOR=false`). A versão do Playwright é fixa e igual à tag da imagem; para atualizar, mude as duas juntas (`ARG PLAYWRIGHT_VERSION` no Dockerfile e `playwright==` no `Requirements.lock`; um teste confere).

### 10.4 Preparar o banco de PROD (uma vez)

> A preparação roda **uma vez, manualmente**, a partir da imagem `api` (no Portainer: console do container `api`). Os coletores não a executam.

1. Faça backup, se o banco já tiver dados: `pg_dump -Fc -h <host> -U <usuario> <banco> > backup.dump`.
2. Veja o plano sem escrever nada:
   ```bash
   docker compose run --rm --entrypoint python api tools/preparar_banco.py --simular
   ```
3. Aplique, confirmando o nome exato do banco:
   ```bash
   docker compose run --rm --entrypoint python api tools/preparar_banco.py --confirmar-banco NOME_DO_BANCO
   ```

A preparação **desativa** (`ativo = false`, sem apagar linhas) os tipos plurais antigos `fontes` e `placas-mae`, que foram substituídos por `fonte` e `placa-mae`. Nenhum dado é removido.

O `preparar_banco.py` é idempotente e roda numa única transação (qualquer erro desfaz tudo): aplica `database/schema/baseline.sql` (tabelas base, índices e o tipo `status_execucao`), as colunas e views de histórico, os 3 sites e os tipos de produto com `categoria_template`, e verifica o resultado. O `baseline.sql` foi derivado do banco DEV por consultas somente leitura (o `pg_dump` não estava disponível) e conferido contra ele; se o schema do DEV mudar, atualize o arquivo.

### 10.5 Subir, acompanhar e operar

**Smoke test obrigatório antes de subir** (valida banco, lock e uma loja real, com 1 página). Atenção: ele **grava dados reais no banco de PROD** (uma categoria, 1 página, na Kabum):

```bash
docker compose run --rm coletor-kabum --agora --lojas kabum --categorias mouse --max-paginas 1
```

Para conferir o Chromium, rode o equivalente no serviço `coletor-terabyte` (`--lojas terabyte`).

Se o Chromium falhar ao iniciar (erro de sandbox/`clone`/`seccomp`), em ordem de preferência:

1. Usar o perfil seccomp recomendado pela Playwright: baixe `seccomp_profile.json` do repositório da Playwright, ao lado do compose, e descomente `security_opt: - seccomp=./seccomp_profile.json` no serviço `coletor-terabyte` (único com navegador).
2. Último recurso: `SCRAPER_NO_SANDBOX=true` no `.env.prod`. Troca de segurança: o Chromium roda sem o sandbox próprio (menos isolamento contra páginas maliciosas); o risco é reduzido porque o container já roda como usuário não-root (`app`), sem portas publicadas. Mantenha `false` (padrão) se o teste passar.

Só depois de o smoke test terminar com sucesso:

```bash
docker compose up -d
docker compose logs -f coletor-kabum   # ou coletor-pichau / coletor-terabyte
docker compose ps
```

Coleta manual imediata (usa o lock; retorna 75 se já houver coleta rodando):

```bash
docker compose run --rm coletor-kabum --agora
docker compose run --rm coletor-kabum --agora --lojas kabum --categorias mouse --max-paginas 1
```

**Troca de coletor único para um por loja:** rode `docker compose down` (ou remova a stack antiga) antes de subir os novos serviços, para o `coletor` antigo não coletar em paralelo (ele usava um lock global, diferente do lock por loja).

Relatórios JSON/TXT de cada coleta ficam no volume `coletor_dados` (`/app/data/relatorios`), com o nome da loja (`execucao_lojas_<data>_<hora>_<loja>`); os três coletores compartilham os volumes (no Portainer o prefixo dos volumes é o nome da stack); cookies das lojas, no volume `coletor_cookies`.

### 10.6 Agenda

Cada serviço de coleta tem a sua agenda no `environment` do `docker-compose.yml`:

```yaml
environment:
  SITE: kabum            # loja do serviço (kabum | pichau | terabyte)
  HORA: "13:00|18:00"    # sempre entre aspas
  # DIAS: "1,10,20,ultimo"   # vazio/ausente = todos os dias
```

Para mudar, edite o compose e rode `docker compose up -d --force-recreate coletor-kabum` (ou o serviço desejado).

- **Variáveis e precedência:** `SITE`, `HORA` e `DIAS` são aliases de `COLETA_LOJAS`, `COLETA_HORARIOS` e `COLETA_DIAS`. O alias vence o nome canônico (se os dois existem e diferem, o log informa qual venceu). `COLETA_TZ` e `COLETA_TOLERANCIA_MIN` seguem comuns (no `.env.prod`/`stack.env`).
- **Loja:** `SITE` aceita uma única loja por serviço. No modo agendado, sem `SITE` nem `COLETA_LOJAS` o coletor recusa subir (código 2). `--agora` sem loja coleta todas.
- **Horários:** `HH:MM` separados por `|` ou `,` (espaços ignorados; `"13:00|18:00"` = `"13:00, 18:00"`); item vazio (`13:00||18:00`) é erro. No YAML use sempre aspas: sem elas, o YAML 1.1 lê `18:00` como número (sexagesimal). O fuso é `COLETA_TZ`. Hora inexistente por horário de verão avança para a seguinte; hora repetida dispara só na primeira vez. Sugestão: use minutos diferentes entre lojas (já feito no compose) para não coletar tudo ao mesmo tempo; o lock é por loja, então coletas de lojas diferentes podem rodar juntas.
- **Dias:** 1 a 31 e/ou `ultimo`; vazio, ausente, `todos` ou `*` = todos os dias. Dia 29/30/31 em mês curto vira o último dia do mês, **uma vez só** (com `29,30,31` em fevereiro de 2027 a coleta roda dia 28 apenas).
- **Disparo perdido** (container desligado, ou atraso maior que `COLETA_TOLERANCIA_MIN`): é pulado com log, sem recuperar. O próximo disparo é sempre calculado a partir do fim da coleta; nunca há fila.
- Coletas de uma mesma loja são seriais, e um lock no PostgreSQL (`pg_try_advisory_lock`, uma chave **por loja**) impede duas simultâneas da mesma loja, inclusive entre o agendador e um `--agora`; a aquisição é tudo ou nada. A gravação do catálogo (`produtos_catalogo`) é serializada entre lojas por um lock transacional curto.
- Uma coleta com falha (código 1) ou exceção é registrada no log e o agendador segue. Se o banco estiver fora do ar no disparo (não consegue adquirir o lock), o disparo é pulado com log e o agendador segue para o próximo, sem retry. Em `--agora`, isso retorna código 1 com mensagem clara; lock ocupado retorna 75 citando a loja.
- **Reinício em loop:** configuração inválida derruba o serviço na inicialização e, com `restart: unless-stopped`, o container reinicia repetidamente. Diagnostique com `docker compose logs coletor-kabum` (a mensagem `ERRO DE CONFIGURACAO` ou `ABORTADO` cita a causa) e valide a agenda com `docker compose run --rm coletor-kabum --mostrar-agenda`. Corrija o compose/env e rode `docker compose up -d --force-recreate` no serviço.
- **Encerramento (SIGTERM):** o `docker stop`/`down` não interrompe a loja em andamento: as demais lojas/categorias viram `pulado (encerrando)`, o relatório é gravado e o processo sai. `stop_grace_period` é de 300 s; se uma categoria demorar mais, o Docker mata o processo (o lock é liberado pelo PostgreSQL ao cair a conexão).
- **Lock e pooler:** o lock usa conexão dedicada com keepalives TCP. O advisory lock é da sessão, então é **incompatível com PgBouncer em modo `transaction`**: conecte direto no PostgreSQL ou use pooler em modo `session`.

### 10.7 Novos grupos e tipos de produto

As categorias vêm de `tipos_produto` (ativos) no banco, então um grupo/tipo novo entra na coleta sem mudar o agendador: cadastre o tipo (com `categoria_template`) e implemente o scraper/caminho da categoria como descrito na seção 2.2. Para PROD, inclua o tipo em `tools/inserir_tipos_produto.py` (usado pelo `preparar_banco.py`) e rode `preparar_banco.py` de novo (é idempotente). `COLETA_CATEGORIAS` pode restringir a coleta.

### 10.8 Acesso à API

A porta 8000 só é publicada em `127.0.0.1` do servidor e `/docs` fica desligado (`API_DOCS=false`). A API **não tem autenticação**: para acesso externo, use um proxy reverso (nginx, Caddy, Traefik) com HTTPS e autenticação. O container da API roda como usuário não-root, com sistema de arquivos somente leitura e sem capabilities.

### 10.9 Solução de problemas

- **Cloudflare/403/429 em IP de datacenter:** as lojas (principalmente Terabyte) podem bloquear IPs de servidor. Após 3 bloqueios seguidos, a coleta pula o restante da loja; as outras seguem. Alternativas: outro IP/egress, ou rodar a coleta de outra rede.
- **Chromium cai ou trava (só `coletor-terabyte`):** o `shm_size: 1gb` já está no compose; aumente `mem_limit` se houver `OOM`. Evite `ipc: host`.
- **Chromium não inicia no container:** como último recurso, `SCRAPER_NO_SANDBOX=true` no `.env.prod`/`stack.env` (reduz o isolamento do navegador).
- **Cookies antigos/bloqueio persistente:** remova o volume: `docker compose down` e `docker volume rm precos-prod_coletor_cookies`.
- **`ABORTADO: ...` ao iniciar:** confira `APP_ENV`, `PROD_DB_NAME`, `PROD_DB_HOST` e `DB_*` no `.env.prod`.
- **`ERRO DE CONFIGURACAO` na agenda:** a mensagem cita a variável e o valor inválido; valide com `--mostrar-agenda`.
- **Variáveis vazias:** não deixe `PICHAU_MAX_PAGINAS=` (e similares) definidas e vazias; comente a linha.
- O `env_file` do compose é opcional (`required: false`): sem `.env.prod` nem `stack.env` o serviço sobe sem `PROD_DB_NAME` e falha fechado com `AmbienteInvalido`.
- **`a loja terabyte exige navegador; use a imagem coletor-terabyte (esta imagem nao tem Chromium)`:** o serviço está usando uma imagem leve; use o target `coletor-terabyte`.

### 10.10 Portainer (stack a partir do repositório)

1. **Stacks > Add stack > Repository.** URL do repositório do GitHub; **Reference** `refs/heads/Main` (o nome da branch tem `M` maiúsculo); **Compose path** `docker-compose.yml`. Se o repositório for privado, ative *Authentication* e use um token de acesso.
2. Em **Environment variables** (modo *advanced*/texto) informe `PROD_DB_NAME`, `PROD_DB_HOST`, `DB_HOST`, `DB_PORT`, `DB_NAME`, `DB_USER` e `DB_PASSWORD` (e, se quiser, `COLETA_TZ`, `COLETA_TOLERANCIA_MIN`, `COLETA_CATEGORIAS`). O Portainer grava isso em `stack.env`, que o compose lê. Não use `.env.prod` no servidor do Portainer.
3. **Deploy the stack.** O Portainer faz o build das 4 imagens (`coletor-kabum`, `coletor-pichau`, `coletor-terabyte`, `api`) no próprio host; a primeira vez demora. Os volumes ganham o nome da stack como prefixo.
4. **Preparar o banco (uma vez):** abra o console do container `api` (*Containers > api > Console*, comando `/bin/sh`) e rode `python tools/preparar_banco.py --simular`; se o plano estiver correto, `python tools/preparar_banco.py --confirmar-banco NOME_DO_BANCO`.
5. **Smoke test:** no console do `coletor-kabum`, rode `python -m coletor --agora --lojas kabum --categorias mouse --max-paginas 1`. Ele **grava dados reais** no banco de PROD.
6. **Mudar os horários:** edite `HORA`/`DIAS` no `docker-compose.yml` do repositório, faça commit/push na `Main` e use **Pull and redeploy** na stack (ou edite o compose diretamente no editor da stack).
7. **Verificar:** em *Containers > coletor-<loja> > Logs*, o coletor loga as próximas coletas ao iniciar (`Proximas 5 coletas`) e `Aguardando proxima coleta`.

**Nota de deploy (notebooks):** publique o código (imagens api/coletor) e depois rode `tools/preparar_banco.py` em PROD (`--simular`, depois `--confirmar-banco NOME`) para cadastrar os tipos `notebook`, `notebooks` e `laptop` com `categoria_template=notebooks`. Sem isso o coletor não enxerga a categoria.
