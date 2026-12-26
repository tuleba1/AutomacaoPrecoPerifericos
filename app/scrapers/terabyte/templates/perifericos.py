"""Template de perifericos da Terabyte.

A loja fica atras do Cloudflare (requests recebe HTTP 403 "Just a moment"), entao a
navegacao e feita com Playwright (Chromium), respeitando SCRAPER_HEADLESS.
"""

from __future__ import annotations

import os
import re
import time
import unicodedata
from decimal import Decimal
from urllib.parse import urljoin

from bs4 import BeautifulSoup

from config.settings import SCRAPER_HEADLESS, SCRAPER_LAUNCH_ARGS

from ...base.fallback_caminhos import (
    CaminhoSemResultado,
    exigir_itens_da_categoria,
    filtrar_se_alternativa,
    pesquisar_com_fallback,
    verificar_url_final,
)
from ...base.produto_utils import (
    ProdutoColetado,
    RespostaPagina,
    inferir_marca,
    parse_preco_brl,
    truncar_texto,
)
from ...categorias import canonico
from ..caminhos import caminho_categoria, caminhos_candidatos
from ..terabyte_scraper import TerabyteScraper

def _slug(valor: str) -> str:
    sem_acento = unicodedata.normalize("NFKD", valor).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]+", "-", sem_acento.casefold()).strip("-")


def extrair_cards(
    html: str,
    base_url: str = "https://www.terabyteshop.com.br",
    motivos: dict[str, int] | None = None,
) -> tuple[list[ProdutoColetado], int]:
    """Extrai produtos dos cards `.product-item` (HTML renderizado da categoria).

    Cards esgotados (`.tbt_esgotado`, sem preco) sao contados como descartados.
    """
    soup = BeautifulSoup(html or "", "html.parser")
    produtos: list[ProdutoColetado] = []
    descartados = 0
    vistos: set[str] = set()

    for card in soup.select(".product-item"):
        link = card.select_one("a.product-item__name") or card.select_one("a.product-item__image")
        titulo = card.select_one("a.product-item__name h2") or card.select_one("h2")
        nome = truncar_texto(
            titulo.get_text(" ", strip=True) if titulo else (link.get("title") if link else ""),
            255,
        )
        href = link.get("href") if link else None
        url = urljoin(base_url + "/", href) if href else None

        if url and url in vistos:
            continue
        if url:
            vistos.add(url)

        preco_tag = card.select_one(".product-item__new-price span")
        preco = parse_preco_brl(preco_tag.get_text(" ", strip=True)) if preco_tag else None
        esgotado = card.select_one(".tbt_esgotado") is not None

        if not nome or preco is None:
            descartados += 1
            if motivos is not None:
                motivo = "esgotado_sem_preco" if esgotado else "sem_nome_ou_preco"
                motivos[motivo] = motivos.get(motivo, 0) + 1
            continue

        original_tag = card.select_one(".product-item__old-price del span")
        original = parse_preco_brl(original_tag.get_text(" ", strip=True)) if original_tag else None
        if original is not None and original <= preco:
            original = None

        produtos.append(
            ProdutoColetado(
                nome_produto=nome,
                marca=inferir_marca(nome),
                preco=preco,
                url=url,
                disponivel=not esgotado,
                preco_original=original,
            )
        )
    return produtos, descartados


class TerabytePerifericosTemplate(TerabyteScraper):
    def __init__(self):
        super().__init__()
        try:
            self.max_paginas = int(os.getenv("TERABYTE_MAX_PAGINAS", "3"))
        except ValueError:
            self.max_paginas = 3
        self.pausa_segundos = 2.0
        self.espera_desafio_segundos = 40
        self._pw = None
        self._browser = None
        self._page = None
        self._html_categoria = ""
        self.motivos_extracao: dict[str, int] = {}
        self.caminho_usado: str | None = None
        self.usou_alternativa = False
        self._tipo_pesquisado: str | None = None

    # --- navegador -------------------------------------------------------------
    def _iniciar_navegador(self) -> None:
        from playwright.sync_api import sync_playwright

        if self._page is not None:
            return
        self._pw = sync_playwright().start()
        self._browser = self._pw.chromium.launch(headless=SCRAPER_HEADLESS, args=SCRAPER_LAUNCH_ARGS)
        contexto = self._browser.new_context(
            locale="pt-BR", user_agent=self.headers.get("User-Agent")
        )
        self._page = contexto.new_page()

    def fechar(self) -> None:
        for recurso, metodo in ((self._browser, "close"), (self._pw, "stop")):
            if recurso is not None:
                try:
                    getattr(recurso, metodo)()
                except Exception:  # noqa: BLE001
                    pass
        self._page = self._browser = self._pw = None

    def _em_desafio(self) -> bool:
        """True enquanto a pagina de verificacao do Cloudflare estiver ativa (EN/PT)."""
        titulo = (self._page.title() or "").casefold()
        return titulo.startswith(("just a moment", "um momento", "verificando", "attention required"))

    def _navegar(self, url: str) -> RespostaPagina:
        self._iniciar_navegador()
        resposta = self._page.goto(url, wait_until="domcontentloaded", timeout=60000)
        status = resposta.status if resposta else 0

        desafio = False
        limite = time.time() + self.espera_desafio_segundos
        while self._em_desafio():
            desafio = True
            if time.time() > limite:
                raise ValueError(
                    f"Bloqueio Cloudflare persistente em {url} (HTTP {status or 403})"
                )
            self._page.wait_for_timeout(2000)
        if status == 404 and not desafio:
            raise CaminhoSemResultado(f"Pagina nao encontrada em {url} (HTTP 404)")
        if status >= 400 and not desafio:
            raise ValueError(f"Resposta inesperada em {url} (HTTP {status})")

        self._page.wait_for_timeout(2500)
        verificar_url_final(url, self._page.url)  # a loja redireciona slug invalido para pagina generica
        return RespostaPagina(status_code=200, url=self._page.url, text=self._page.content())

    # --- fluxo -----------------------------------------------------------------
    def acessar_pagina(self, url: str, _tentativa: int = 0):
        # A Cloudflare costuma desafiar a 2a navegacao seguida da sessao; por isso o "acesso"
        # apenas prepara o navegador e a 1a navegacao real e a da categoria (etapa paginacao).
        self._iniciar_navegador()
        return RespostaPagina(status_code=200, url=url, text="")

    def _tipo_da_categoria(self, produto: str) -> str:
        tipo = canonico(produto)
        if tipo is None:
            raise ValueError(f"Categoria '{produto}' nao mapeada para a Terabyte")
        return tipo

    def _montar_url_categoria(self, produto: str) -> str:
        tipo = self._tipo_da_categoria(produto)
        caminho = caminho_categoria(tipo)
        if caminho is None:
            raise ValueError(f"Categoria '{produto}' sem caminho confirmado na Terabyte")
        return f"{self.url.rstrip('/')}{caminho}"

    def _contar_cards(self) -> int:
        return int(self._page.evaluate("() => document.querySelectorAll('.product-item').length"))

    def pesquisar_produto(self, produto: str) -> RespostaPagina:
        tipo = self._tipo_da_categoria(produto)
        self._tipo_pesquisado = tipo
        candidatos = caminhos_candidatos(tipo)
        if not candidatos:
            raise ValueError(f"Categoria '{produto}' sem caminho confirmado na Terabyte")
        return pesquisar_com_fallback(
            self, candidatos, caminho_categoria(tipo), self._pesquisar_caminho
        )

    def _pesquisar_caminho(self, caminho: str) -> RespostaPagina:
        url = f"{self.url.rstrip('/')}{caminho}"
        resposta = self._navegar(url)
        if "product-item" not in resposta.text:
            raise CaminhoSemResultado(f"Nenhum card de produto em {url} (HTTP {resposta.status_code})")

        nomes = [p.nome_produto for p in extrair_cards(resposta.text, self.url.rstrip("/"), {})[0]]
        exigir_itens_da_categoria(
            self._tipo_pesquisado, nomes, len(caminhos_candidatos(self._tipo_pesquisado or "")) > 1
        )

        # "CLIQUE PARA VER MAIS PRODUTOS": tenta ate max_paginas-1 vezes enquanto crescer.
        for _ in range(self.max_paginas - 1):
            antes = self._contar_cards()
            clicou = self._page.evaluate(
                """() => {
                    const b = [...document.querySelectorAll('.btn-pdmore')]
                        .find(e => e.offsetParent !== null);
                    if (!b) return false; b.click(); return true;
                }"""
            )
            if not clicou:
                break
            self._page.wait_for_timeout(int(self.pausa_segundos * 1000) + 1500)
            if self._contar_cards() <= antes:
                break

        self._html_categoria = self._page.content()
        self._resultado_busca = RespostaPagina(200, self._page.url, self._html_categoria)
        return self._resultado_busca

    def extrair_produtos(self) -> tuple[list[ProdutoColetado], int]:
        self.motivos_extracao = {}
        produtos, descartados = extrair_cards(
            self._html_categoria, self.url.rstrip("/"), self.motivos_extracao
        )
        return filtrar_se_alternativa(self, produtos, descartados, self._tipo_pesquisado)

