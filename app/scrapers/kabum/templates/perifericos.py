"""Template de perifericos da Kabum (Next.js): le o JSON embutido em __NEXT_DATA__."""

from __future__ import annotations

import json
import os
import re
import time
import unicodedata
from decimal import Decimal, InvalidOperation

import requests

from ...base.fallback_caminhos import (
    CaminhoSemResultado,
    eh_busca,
    exigir_itens_da_categoria,
    filtrar_se_alternativa,
    pesquisar_com_fallback,
    verificar_url_final,
)
from ...base.produto_utils import (
    ProdutoColetado,
    inferir_marca,
    truncar_texto,
)
from ...categorias import canonico
from ..caminhos import caminho_categoria, caminhos_candidatos
from ..kabum_scraper import KabumScraper

RGX_NEXT_DATA = re.compile(
    r'<script id="__NEXT_DATA__"[^>]*>(.*?)</script>', re.DOTALL
)

def _slug(valor: str) -> str:
    sem_acento = unicodedata.normalize("NFKD", valor).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]+", "-", sem_acento.casefold()).strip("-")


def _dinheiro(valor: object) -> Decimal | None:
    if isinstance(valor, bool) or valor is None:
        return None
    try:
        numero = Decimal(str(valor)).quantize(Decimal("0.01"))
    except (InvalidOperation, ValueError):
        return None
    return numero if numero > 0 else None


def extrair_next_data(html: str) -> dict:
    achado = RGX_NEXT_DATA.search(html or "")
    if achado is None:
        raise ValueError("__NEXT_DATA__ nao encontrado na pagina da Kabum")
    return json.loads(achado.group(1))


def extrair_catalogo(next_data: dict) -> dict:
    try:
        return next_data["props"]["pageProps"]["data"]["catalogServer"]
    except (KeyError, TypeError) as exc:
        raise ValueError("catalogServer ausente em __NEXT_DATA__ da Kabum") from exc


def oferta_ativa(oferta: dict | None, agora: float) -> bool:
    if not isinstance(oferta, dict):
        return False
    inicio = oferta.get("startsAt") or 0
    fim = oferta.get("endsAt") or 0
    return (not inicio or inicio <= agora) and (not fim or agora <= fim)


def produto_de_item(item: dict, agora: float | None = None, base_url: str = "https://www.kabum.com.br") -> ProdutoColetado | None:
    """Converte um item do catalogo da Kabum em ProdutoColetado (None se nao ha preco).

    Preco exibido no card (a vista/Pix): oferta ativa -> offer.priceWithDiscount;
    senao priceWithDiscount; senao price; marketplace -> priceMarketplace.
    preco_original e o preco cheio riscado (price/oldPrice).
    """
    agora = time.time() if agora is None else agora
    nome = truncar_texto(item.get("name"), 255)
    if not nome:
        return None

    oferta = item.get("offer") if oferta_ativa(item.get("offer"), agora) else None
    preco = (
        _dinheiro((oferta or {}).get("priceWithDiscount"))
        or _dinheiro(item.get("priceWithDiscount"))
        or _dinheiro(item.get("price"))
        or _dinheiro(item.get("priceMarketplace"))
    )
    if preco is None:
        return None

    candidatos = [
        _dinheiro(item.get("oldPrice")),
        _dinheiro(item.get("price")),
    ]
    original = max((c for c in candidatos if c), default=None)
    if original is not None and original <= preco:
        original = None

    fabricante = (item.get("manufacturer") or {}).get("name")
    marca = truncar_texto(fabricante, 100) or inferir_marca(nome)

    codigo = item.get("code")
    amigavel = item.get("friendlyName") or _slug(nome)
    url = f"{base_url}/produto/{codigo}/{amigavel}" if codigo else None

    # `available` e o flag de compra do proprio site (quantity pode vir 0 com available=true)
    disponivel = bool(item.get("available"))

    return ProdutoColetado(
        nome_produto=nome,
        marca=marca or None,
        preco=preco,
        url=url,
        disponivel=disponivel,
        preco_original=original,
    )


class KabumPerifericosTemplate(KabumScraper):
    def __init__(self):
        super().__init__()
        try:
            self.max_paginas = int(os.getenv("KABUM_MAX_PAGINAS", "3"))
        except ValueError:
            self.max_paginas = 3
        self.tamanho_pagina = 100
        self.pausa_segundos = 1.5
        self.status_bloqueio = {403, 429, 503}
        self._itens_brutos: list[dict] = []
        self.caminho_usado: str | None = None
        self.usou_alternativa = False
        self._tipo_pesquisado: str | None = None

    def _tipo_da_categoria(self, produto: str) -> str:
        tipo = canonico(produto)
        if tipo is None:
            raise ValueError(f"Categoria '{produto}' nao mapeada para a Kabum")
        return tipo

    def _montar_url_categoria(self, produto: str) -> str:
        tipo = self._tipo_da_categoria(produto)
        caminho = caminho_categoria(tipo)
        if caminho is None:
            raise ValueError(f"Categoria '{produto}' sem caminho confirmado na Kabum")
        return f"{self.url.rstrip('/')}{caminho}"

    def _buscar_pagina(self, url: str, pagina: int) -> requests.Response:
        params = {"page_number": pagina, "page_size": self.tamanho_pagina}
        try:
            resposta = self.session.get(url, params=params, timeout=30, headers=self.headers)
        except requests.RequestException as exc:
            raise ValueError(f"Erro de requisicao na pagina {pagina}: {exc}") from exc
        if resposta.status_code in self.status_bloqueio:
            raise ValueError(
                f"Bloqueio detectado na pagina {pagina} (HTTP {resposta.status_code})"
            )
        if resposta.status_code == 404:
            raise CaminhoSemResultado(f"HTTP 404 em {url}")
        if resposta.status_code != 200:
            raise ValueError(
                f"Resposta inesperada na pagina {pagina}: HTTP {resposta.status_code}"
            )
        return resposta

    def pesquisar_produto(self, produto: str) -> requests.Response:
        tipo = self._tipo_da_categoria(produto)
        self._tipo_pesquisado = tipo
        candidatos = caminhos_candidatos(tipo)
        if not candidatos:
            raise ValueError(f"Categoria '{produto}' sem caminho confirmado na Kabum")
        return pesquisar_com_fallback(
            self, candidatos, caminho_categoria(tipo),
            lambda caminho: self._pesquisar_caminho(produto, caminho),
        )

    def _pesquisar_caminho(self, produto: str, caminho: str) -> requests.Response:
        url = f"{self.url.rstrip('/')}{caminho}"
        busca = eh_busca(caminho)
        self._itens_brutos = []
        primeira: requests.Response | None = None
        total_paginas = 1

        for pagina in range(1, self.max_paginas + 1):
            if pagina > 1:
                time.sleep(self.pausa_segundos)
            resposta = self._buscar_pagina(url, pagina)
            if pagina == 1:
                verificar_url_final(
                    url, resposta.url, busca=busca, principal=caminho_categoria(self._tipo_pesquisado or "")
                )
            primeira = primeira or resposta
            catalogo = extrair_catalogo(extrair_next_data(resposta.text))
            itens = catalogo.get("data") or []
            if not itens:
                break
            self._itens_brutos.extend(itens)
            total_paginas = int((catalogo.get("pagination") or {}).get("total") or 1)
            self.logger.info(
                "Kabum %s | pagina %s/%s | itens=%s",
                produto, pagina, total_paginas, len(itens),
            )
            if pagina >= total_paginas:
                break

        if primeira is None or not self._itens_brutos:
            raise CaminhoSemResultado(f"A pesquisa da Kabum nao retornou produtos em {url}")
        agora = time.time()
        nomes = []
        for item in self._itens_brutos:
            produto_item = produto_de_item(item, agora, self.url.rstrip("/"))
            if produto_item is not None:
                nomes.append(produto_item.nome_produto)
        exigir_itens_da_categoria(
            self._tipo_pesquisado, nomes, len(caminhos_candidatos(self._tipo_pesquisado or "")) > 1
        )
        self._resultado_busca = primeira
        return primeira

    def extrair_produtos(self) -> tuple[list[ProdutoColetado], int]:
        agora = time.time()
        produtos: list[ProdutoColetado] = []
        descartados = 0
        for item in self._itens_brutos:
            produto = produto_de_item(item, agora, self.url.rstrip("/"))
            if produto is None:
                descartados += 1
                continue
            produtos.append(produto)
        return filtrar_se_alternativa(self, produtos, descartados, self._tipo_pesquisado)

