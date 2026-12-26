"""Checagem de URL final e laco de caminhos candidatos (principal + alternativas de busca).

Regras:
- passa ao proximo candidato em 404, zero cards ou URL final diferente da pedida
  (`CaminhoSemResultado`);
- qualquer outro erro (bloqueio 403/429/503, timeout...) propaga: nao enganar o circuit breaker;
- quando o caminho usado e uma alternativa (busca), os produtos passam obrigatoriamente por
  `nome_pertence_a_categoria`, pois a busca traz acessorios (mesmo fora de
  CATEGORIAS_COM_FILTRO_SCRAPER).
"""

from __future__ import annotations

from typing import Callable, Sequence, TypeVar
from urllib.parse import unquote, urlparse

from ..relevancia import CATEGORIAS_COM_FILTRO_SCRAPER, nome_pertence_a_categoria

T = TypeVar("T")


class CaminhoSemResultado(ValueError):
    """O caminho nao serve a categoria (404, sem cards ou redirecionado): vale tentar o proximo."""


def path_normalizado(url: str) -> str:
    """Somente o path, sem query/fragmento e sem barra final (minusculas, sem percent-encoding)."""
    return unquote(urlparse(url or "").path).rstrip("/").casefold()


def eh_busca(caminho: str) -> bool:
    """True para caminhos de busca (`/busca/x`, `/busca?str=x`, `/search?q=x`)."""
    return urlparse(caminho or "").path.casefold().startswith(("/busca", "/search"))


def url_final_de_busca_valida(url_final: str, principal: str | None) -> bool:
    """Em busca, o path final deve ser de busca (`/busca/...`) ou o da categoria principal da loja."""
    final = path_normalizado(url_final)
    if any(final == p or final.startswith(p + "/") for p in ("/busca", "/search")):
        return True
    return bool(principal) and final == path_normalizado(principal)


def verificar_url_final(
    url_pedida: str, url_final: str, *, busca: bool = False, principal: str | None = None
) -> None:
    """Levanta CaminhoSemResultado se o path final difere do pedido (redirecionamento generico).

    Ignora query string e barra final. Em caminhos de busca o path final pode ser outra busca
    ou o da categoria principal (`principal`): a Kabum redireciona `/busca/notebook` para
    `/computadores/notebooks?search-term=notebook` (legitimo). Home ou outra categoria falham.
    """
    if busca:
        if not url_final_de_busca_valida(url_final, principal):
            raise CaminhoSemResultado(
                f"Busca redirecionada para pagina fora da busca/categoria: {url_pedida} -> {url_final}"
            )
        return
    if path_normalizado(url_pedida) != path_normalizado(url_final):
        raise CaminhoSemResultado(
            f"Redirecionado para pagina diferente da pedida: {url_pedida} -> {url_final}"
        )


def pesquisar_com_fallback(
    template,
    candidatos: Sequence[str],
    principal: str | None,
    executar: Callable[[str], T],
) -> T:
    """Tenta cada candidato; registra `template.caminho_usado` e `template.usou_alternativa`."""
    template.caminho_usado = None
    template.usou_alternativa = False
    tentativas: list[str] = []
    for caminho in candidatos:
        try:
            resposta = executar(caminho)
        except CaminhoSemResultado as exc:
            tentativas.append(f"{caminho} ({exc})")
            continue
        template.caminho_usado = caminho
        template.usou_alternativa = caminho != principal
        return resposta
    raise ValueError("Nenhum caminho funcionou: " + "; ".join(tentativas))


def exigir_itens_da_categoria(tipo: str | None, nomes: Sequence[str], tem_alternativas: bool) -> None:
    """Levanta CaminhoSemResultado se ha cards, mas nenhum nome pertence a categoria.

    So vale para categorias de CATEGORIAS_COM_FILTRO_SCRAPER com alternativas de busca: o
    caminho principal pode abrir uma pagina generica cheia de itens fora da categoria.
    """
    if not tipo or not tem_alternativas or not nomes:
        return
    if tipo not in CATEGORIAS_COM_FILTRO_SCRAPER:
        return
    if not any(nome_pertence_a_categoria(tipo, n) for n in nomes):
        raise CaminhoSemResultado("nenhum item da categoria")


def filtrar_se_alternativa(template, produtos: list, descartados: int, tipo: str | None):
    """Descarta acessorios quando o caminho usado foi uma alternativa (busca)."""
    if not getattr(template, "usou_alternativa", False) or not tipo:
        return produtos, descartados
    validos = [p for p in produtos if nome_pertence_a_categoria(tipo, p.nome_produto)]
    return validos, descartados + (len(produtos) - len(validos))
