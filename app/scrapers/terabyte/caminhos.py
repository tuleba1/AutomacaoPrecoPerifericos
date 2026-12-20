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
}

def caminho_categoria(canonico: str) -> str | None:
    """Caminho completo (a partir da raiz da loja) do tipo canonico, ou None."""
    return CAMINHOS.get(canonico)
