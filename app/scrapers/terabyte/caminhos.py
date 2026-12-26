"""Caminhos de categoria da Terabyte por tipo canonico (somente dados; sem imports de terceiros).

None = caminho nao confirmado (a loja pula a categoria). Verificacao em 20/12/2026:
GET de leitura da 1a pagina, HTTP 200 e itens coerentes com a categoria.
"""

from __future__ import annotations

CAMINHOS: dict[str, str | None] = {
    "mouse": "/perifericos/mouse",
    "teclado": "/perifericos/teclado",
    "headset": "/perifericos/fone-de-ouvido",
    "mousepad": None,  # /perifericos/mousepad(s) e /mouse-pad redirecionam para /perifericos generico
    "microfone": "/perifericos/microfone",
    "webcam": "/perifericos/webcam",
    "caixa-de-som": "/perifericos/caixa-de-som",
    "acessorios": None,
    "processador": "/hardware/processadores",
    "placa-mae": "/hardware/placas-mae",
    "memoria": "/hardware/memorias",
    "placa-de-video": "/hardware/placas-de-video",
    "hd": None,  # /hardware/hd redireciona para /hardware; /hardware/hard-disk mistura SSD
    "ssd": "/hardware/hard-disk/ssd",
    "fonte": "/fontes",
    "gabinete": "/gabinetes",
    "monitores-gamer": "/monitores",  # inclui alguns itens nao-monitor (TV, lightbar)
    "notebook": "/notebooks",  # verificado 22/12/2026 (Playwright): mesma URL final, cards .product-item
}

# Caminhos alternativos (busca), usados so quando o principal falha (404, sem cards, redirecionado).
# Produtos vindos de uma alternativa passam sempre por nome_pertence_a_categoria.
# a busca devolve notebooks e alguns itens nao-notebook (monitor portatil, tablet): filtro de nome obrigatorio
ALTERNATIVAS: dict[str, tuple[str, ...]] = {
    "notebook": ("/busca?str=notebook",),
}


def caminhos_candidatos(canonico: str) -> list[str]:
    """Caminho principal + alternativas, sem None e sem duplicatas (ordem preservada)."""
    saida: list[str] = []
    for caminho in (CAMINHOS.get(canonico), *ALTERNATIVAS.get(canonico, ())):
        if caminho and caminho not in saida:
            saida.append(caminho)
    return saida


def caminho_categoria(canonico: str) -> str | None:
    """Caminho completo (a partir da raiz da loja) do tipo canonico, ou None."""
    return CAMINHOS.get(canonico)
