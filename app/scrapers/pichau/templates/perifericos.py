import os
import re
import unicodedata
from urllib.parse import parse_qsl, urlencode, urljoin, urlparse, urlunparse

from bs4 import BeautifulSoup
import requests

try:
    from scrapers.pichau.pichau_scraper import PichauScraper
except ImportError:
    from app.scrapers.pichau.pichau_scraper import PichauScraper

try:
    from scrapers.base.produto_utils import (
        ProdutoColetado,
        inferir_marca,
        parse_preco_brl,
        truncar_texto,
    )
except ImportError:
    from app.scrapers.base.produto_utils import (
        ProdutoColetado,
        inferir_marca,
        parse_preco_brl,
        truncar_texto,
    )

try:
    from scrapers.categorias import canonico as canonico_de
except ImportError:
    from app.scrapers.categorias import canonico as canonico_de

from ..caminhos import caminho_categoria, caminhos_candidatos
from ...base.fallback_caminhos import (
    CaminhoSemResultado,
    exigir_itens_da_categoria,
    filtrar_se_alternativa,
    pesquisar_com_fallback,
    verificar_url_final,
)
from .base import validar_rota


class PichauPerifericosTemplate(PichauScraper):
    def __init__(self):
        super().__init__()
        try:
            self.max_paginas = int(os.getenv("PICHAU_MAX_PAGINAS", "30"))
        except ValueError:
            self.max_paginas = 30
        self.tamanho_pagina = 200
        self._paginas_pesquisa: list[requests.Response] = []
        self._html_paginas_pesquisa: list[str] = []
        self.status_bloqueio =  {403, 429, 503}
        self.motivos_extracao: dict[str, int] = {}
        self.caminho_usado: str | None = None
        self.usou_alternativa = False
        self._tipo_pesquisado: str | None = None

    def validar_pagina(self, response: requests.Response) -> bool:
        return validar_rota(self, response)

    @staticmethod
    def _normalizar_slug(valor: str) -> str:
        sem_acento = unicodedata.normalize("NFKD", valor)
        sem_acento = sem_acento.encode("ascii", "ignore").decode("ascii")
        slug = re.sub(r"[^a-zA-Z0-9]+", "-", sem_acento.casefold()).strip("-")
        return slug

    def _url_por_tabela(self, produto: str) -> str | None:
        """URL pela tabela canonico x caminho; None se o termo nao e um tipo conhecido."""
        canonico = canonico_de(produto)
        if canonico is None:
            return None
        caminho = caminho_categoria(canonico)
        if caminho is None:
            raise ValueError(f"Categoria '{produto}' sem caminho confirmado na Pichau")
        return self._url_do_caminho(caminho)

    def _url_do_caminho(self, caminho: str) -> str:
        """URL absoluta de um caminho da tabela (aceita query, ex.: /search?q=notebook)."""
        url_base = urlparse(self.url)
        destino = urlparse(caminho)
        # preserva um eventual prefixo de path da URL base (ex.: /loja/perifericos)
        prefixo = re.split(r"/(?:perifericos|hardware|monitores|notebooks)(?:/|$)", url_base.path or "")[0]
        return urlunparse(
            (url_base.scheme, url_base.netloc, f"{prefixo.rstrip('/')}{destino.path}", "", destino.query, "")
        )

    def _montar_url_produto(self, produto: str) -> str:
        url_tabela = self._url_por_tabela(produto)
        if url_tabela is not None:
            return url_tabela
        slug = self._normalizar_slug(produto)
        # MAPEAMENTO_SLUG_PICHAU_PERIFERICOS: alguns endpoints usam nomes diferentes do termo buscado
        slug = {
            'fone': 'fone-de-ouvido',
            'fones': 'fone-de-ouvido',
            'headset': 'fone-de-ouvido',
            'headsets': 'fone-de-ouvido',
            'microfone': 'microfones',
            'mousepads': 'mousepad',
            'webcams': 'webcam',
            'acessorio': 'acessorios',
        }.get(slug, slug)
        if not slug:
            raise ValueError("Produto informado é vazio após normalização")

        url_base = urlparse(self.url)
        caminho = url_base.path or "/"
        if "/perifericos" in caminho:
            prefixo = caminho.split("/perifericos", maxsplit=1)[0]
            caminho_base = f"{prefixo}/perifericos"
        else:
            caminho_base = caminho.rstrip("/")

        if not caminho_base:
            caminho_base = "/perifericos"

        caminho_produto = f"{caminho_base.rstrip('/')}/{slug}"
        return urlunparse(
            (
                url_base.scheme,
                url_base.netloc,
                caminho_produto,
                "",
                "",
                "",
            )
        )

    @staticmethod
    def _url_com_pagina(url: str, pagina: int, tamanho_pagina: int) -> str:
        parsed = urlparse(url)
        parametros = dict(parse_qsl(parsed.query, keep_blank_values=True))
        parametros["pageSize"] = str(tamanho_pagina)
        if pagina > 1:
            parametros["page"] = str(pagina)
        else:
            parametros.pop("page", None)
        query = urlencode(parametros)
        return urlunparse(parsed._replace(query=query))

    @staticmethod
    def _resposta_bloqueada(response: requests.Response) -> bool:
        texto = response.text.casefold()
        return any(
            marcador in texto
            for marcador in ["access denied"]
        )

    @staticmethod
    def _tem_produtos(response: requests.Response) -> bool:
        soup = BeautifulSoup(response.text, "html.parser")
        if soup.select_one("a[href*='/produto/']"):
            return True
        if soup.select_one("h2[class*='product_info_title']"):
            return True

        total_count = re.search(r'"total_count"\s*:\s*(\d+)', response.text)
        if total_count is not None:
            return int(total_count.group(1)) > 0

        texto = soup.get_text(" ", strip=True).casefold()
        return not (
            "nenhum produto" in texto
            or "nenhum resultado" in texto
            or "sem resultado" in texto
        )

    @staticmethod
    def _obter_proxima_pagina(response: requests.Response, pagina_atual: int) -> str | None:
        soup = BeautifulSoup(response.text, "html.parser")

        for ancora in soup.find_all("a", href=True):
            aria_label = (ancora.get("aria-label") or "").casefold()
            rel = " ".join(ancora.get("rel", [])).casefold()
            if "next" in rel or "next page" in aria_label or "próxima" in aria_label:
                return urljoin(response.url, ancora["href"])

        pagina_seguinte = pagina_atual + 1
        for ancora in soup.find_all("a", href=True):
            href = ancora["href"]
            if f"page={pagina_seguinte}" in href:
                return urljoin(response.url, href)
        return None

    def _coletar_paginas_resultado(
        self, produto: str, url_base_produto: str | None = None
    ) -> list[requests.Response]:
        if self._pagina_inicial is None:
            raise ValueError("A página da categoria não foi acessada antes da pesquisa")

        if self._cookies_expirados():
            self.renovar_cookies()

        if url_base_produto is None:
            url_base_produto = self._montar_url_produto(produto)
        paginas: list[requests.Response] = []

        self.logger.info(
            "Iniciando pesquisa em %s | produto=%s | limite=%s páginas | tamanho=%s",
            url_base_produto,
            produto,
            self.max_paginas,
            self.tamanho_pagina,
        )

        for pagina in range(1, self.max_paginas + 1):
            url_pagina = self._url_com_pagina(url_base_produto, pagina, self.tamanho_pagina)
            try:
                resposta = self.session.get(
                    url_pagina,
                    timeout=30,
                    headers=self.headers,
                )
            except requests.Timeout as exc:
                self.logger.error(
                    "Página %s timeout em %s: %s",
                    pagina,
                    url_pagina,
                    exc,
                )
                raise ValueError(f"Timeout ao acessar a página {pagina}: {url_pagina}") from exc
            except requests.RequestException as exc:
                self.logger.error(
                    "Página %s erro de requisição em %s: %s",
                    pagina,
                    url_pagina,
                    exc,
                )
                raise ValueError(
                    f"Erro de requisição ao acessar a página {pagina}: {url_pagina}"
                ) from exc

            if resposta.status_code in self.status_bloqueio:
                self.logger.error(
                    "Página %s bloqueada (%s) em %s",
                    pagina,
                    resposta.status_code,
                    resposta.url,
                )
                raise ValueError(
                    f"Bloqueio detectado na página {pagina} (HTTP {resposta.status_code})"
                )

            if resposta.status_code == 404:
                if pagina == 1:
                    self.logger.error(
                        "Página %s retornou HTTP 404 em %s",
                        pagina,
                        resposta.url,
                    )
                    raise CaminhoSemResultado(
                        f"Categoria não encontrada (HTTP 404) na página {pagina}: {resposta.url}"
                    )

                self.logger.info(
                    "Paginação encerrada: página %s retornou HTTP 404 em %s",
                    pagina,
                    resposta.url,
                )
                break

            if resposta.status_code != 200:
                self.logger.error(
                    "Página %s retornou HTTP %s em %s",
                    pagina,
                    resposta.status_code,
                    resposta.url,
                )
                raise ValueError(
                    f"Resposta inesperada na página {pagina}: HTTP {resposta.status_code}"
                )

            if pagina == 1:
                verificar_url_final(url_pagina, resposta.url)

            if not resposta.text.strip():
                self.logger.warning("Página %s vazia em %s", pagina, resposta.url)
                break

            if self._resposta_bloqueada(resposta):
                self.logger.error(
                    "Página %s possui indicadores de bloqueio em %s",
                    pagina,
                    resposta.url,
                )
                raise ValueError(f"Bloqueio detectado na página {pagina}: {resposta.url}")

            if not self._tem_produtos(resposta):
                self.logger.warning(
                    "Página %s sem produtos; encerrando paginação em %s",
                    pagina,
                    resposta.url,
                )
                break

            paginas.append(resposta)
            self.logger.info(
                "Página %s coletada com sucesso | url=%s",
                pagina,
                resposta.url,
            )

            proxima = self._obter_proxima_pagina(resposta, pagina)
            if not proxima:
                self.logger.info(
                    "Paginação encerrada na página %s (sem link de próxima)",
                    pagina,
                )
                break

        return paginas

    @staticmethod
    def _consolidar_paginas_em_resposta(paginas: list[requests.Response]) -> requests.Response:
        if len(paginas) == 1:
            return paginas[0]

        resposta_base = paginas[0]
        encoding = resposta_base.encoding or "utf-8"
        html_consolidado = "\n".join(pagina.text for pagina in paginas)
        resposta_base._content = html_consolidado.encode(encoding, errors="ignore")
        resposta_base.encoding = encoding
        return resposta_base

    def obter_html_paginas(self) -> list[str]:
        return list(self._html_paginas_pesquisa)

    def extrair_produtos(self) -> tuple[list[ProdutoColetado], int]:
        html_paginas = self.obter_html_paginas()
        if not html_paginas and self._resultado_busca is not None:
            html_paginas = [self._resultado_busca.text]

        produtos: list[ProdutoColetado] = []
        descartados = 0
        self.motivos_extracao = {}

        for indice, html in enumerate(html_paginas, start=1):
            soup = BeautifulSoup(html, "html.parser")
            cards = soup.select("a[data-cy='list-product']")
            self.logger.info(
                "Extraindo produtos da pÃ¡gina %s | cards=%s",
                indice,
                len(cards),
            )

            for card in cards:
                nome_tag = card.select_one("h2[class*='product_info_title']") or card.select_one("h2")
                nome = truncar_texto(nome_tag.get_text(" ", strip=True) if nome_tag else "", 255)

                preco_tag = card.select_one("[class*='price_vista']") or card.select_one(
                    "[class*='price_total']"
                )
                preco_texto = preco_tag.get_text(" ", strip=True) if preco_tag else ""
                preco = parse_preco_brl(preco_texto)

                if not nome or preco is None:
                    descartados += 1
                    esgotado = "esgotado" in card.get_text(" ", strip=True).casefold()
                    motivo = "esgotado_sem_preco" if esgotado else "sem_nome_ou_preco"
                    self.motivos_extracao[motivo] = self.motivos_extracao.get(motivo, 0) + 1
                    continue

                marca = inferir_marca(nome)
                href = card.get("href") or ""
                url_produto = urljoin(self.url.rstrip("/") + "/", href) if href else None
                produtos.append(
                    ProdutoColetado(
                        nome_produto=nome,
                        marca=truncar_texto(marca, 100) or None,
                        preco=preco,
                        url=url_produto,
                        disponivel=True,
                    )
                )

        deduplicados = list(
            {
                (produto.nome_produto, produto.marca, produto.preco): produto
                for produto in produtos
            }.values()
        )
        deduplicados, descartados = filtrar_se_alternativa(
            self, deduplicados, descartados, self._tipo_pesquisado
        )
        self.logger.info(
            "ExtraÃ§Ã£o finalizada | itens_vÃ¡lidos=%s | itens_descartados=%s",
            len(deduplicados),
            descartados,
        )
        return deduplicados, descartados

    def pesquisar_produto(self, produto: str) -> requests.Response:
        tipo = canonico_de(produto)
        self._tipo_pesquisado = tipo
        self.caminho_usado = None
        self.usou_alternativa = False
        if tipo is None:  # termo livre: fluxo antigo (slug em /perifericos)
            return self._finalizar_pesquisa(self._coletar_paginas_resultado(produto))
        candidatos = caminhos_candidatos(tipo)
        if not candidatos:
            raise ValueError(f"Categoria '{produto}' sem caminho confirmado na Pichau")
        return pesquisar_com_fallback(
            self, candidatos, caminho_categoria(tipo),
            lambda caminho: self._finalizar_pesquisa(
                self._coletar_paginas_resultado(produto, self._url_do_caminho(caminho))
            ),
        )

    def _finalizar_pesquisa(self, paginas: list[requests.Response]) -> requests.Response:
        if not paginas:
            raise CaminhoSemResultado("A pesquisa não retornou páginas com produtos")

        tipo = getattr(self, "_tipo_pesquisado", None)
        if tipo:
            nomes = []
            for pagina in paginas:
                for card in BeautifulSoup(pagina.text, "html.parser").select("a[data-cy='list-product']"):
                    nome_tag = card.select_one("h2[class*='product_info_title']") or card.select_one("h2")
                    if nome_tag:
                        nomes.append(nome_tag.get_text(" ", strip=True))
            exigir_itens_da_categoria(tipo, nomes, len(caminhos_candidatos(tipo)) > 1)

        self._paginas_pesquisa = paginas
        self._html_paginas_pesquisa = [pagina.text for pagina in paginas]
        resposta_consolidada = self._consolidar_paginas_em_resposta(paginas)
        self._resultado_busca = resposta_consolidada
        self.logger.info(
            "Pesquisa consolidada em aba Ãºnica | pÃ¡ginas=%s | url_base=%s",
            len(paginas),
            resposta_consolidada.url,
        )
        return resposta_consolidada
