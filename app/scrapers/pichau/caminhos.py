"""Caminhos de categoria da Pichau por tipo canonico (somente dados; sem imports de terceiros).

None = caminho nao confirmado (a loja pula a categoria). Verificacao em 20/12/2026:
GET de leitura da 1a pagina, HTTP 200 e itens coerentes com a categoria.
"""

from __future__ import annotations

CAMINHOS: dict[str, str | None] = {
    "mouse": "/perifericos/mouse",
    "teclado": "/perifericos/teclado",
    "headset": "/perifericos/fone-de-ouvido",
    "mousepad": "/perifericos/mousepad",
    "microfone": "/perifericos/microfones",
    "webcam": "/perifericos/webcam",
    "caixa-de-som": "/perifericos/caixa-de-som",
    "acessorios": "/perifericos/acessorios",
    "processador": "/hardware/processadores",
    "placa-mae": "/hardware/placa-m-e",
    "memoria": "/hardware/memorias",
    "placa-de-video": "/hardware/placa-de-video",
    "hd": "/hardware/hard-disk-e-ssd",  # lista quase so HDs (145 HD + 1 SSHD)
    "ssd": "/hardware/ssd",
    "fonte": "/hardware/fonte",
    "gabinete": "/hardware/gabinete",
    "monitores-gamer": "/monitores",
    "notebook": "/notebooks",  # verificado 22/12/2026: HTTP 200, mesma URL final, cards SSR com "Notebook ..."
}

# Caminhos alternativos (busca), usados so quando o principal falha (404, sem cards, redirecionado).
# Produtos vindos de uma alternativa passam sempre por nome_pertence_a_categoria.
# a busca renderiza os cards no HTML (SSR), mas mistura acessorios ("Memoria Notebook"): filtro de nome obrigatorio
ALTERNATIVAS: dict[str, tuple[str, ...]] = {
    "notebook": ("/search?q=notebook",),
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
