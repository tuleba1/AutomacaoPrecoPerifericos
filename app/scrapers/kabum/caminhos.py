"""Caminhos de categoria da Kabum por tipo canonico (somente dados; sem imports de terceiros).

None = caminho nao confirmado (a loja pula a categoria). Verificacao em 20/12/2026:
GET de leitura da 1a pagina, HTTP 200 e itens coerentes com a categoria.
"""

from __future__ import annotations

CAMINHOS: dict[str, str | None] = {
    "mouse": "/perifericos/-mouse-gamer",
    "teclado": "/perifericos/teclado-gamer",
    "headset": "/perifericos/headset-gamer",
    "mousepad": "/perifericos/mouse-pad",
    "microfone": "/perifericos/streamer/microfone-streamer",
    "webcam": "/perifericos/webcam-e-videoconferencia/webcam",
    "caixa-de-som": "/perifericos/caixa-de-som",
    "acessorios": None,
    "processador": "/hardware/processadores",
    "placa-mae": "/hardware/placas-mae",
    "memoria": "/hardware/memoria-ram",
    "placa-de-video": "/hardware/placa-de-video-vga",
    "hd": "/hardware/disco-rigido-hd",
    "ssd": "/hardware/ssd-2-5",  # categoria pai: inclui SATA 2.5", M.2 SATA e NVMe (verificado 20/12)
    "fonte": "/hardware/fontes",
    "gabinete": "/perifericos/gabinetes",
    "monitores-gamer": "/computadores/monitores",
    "notebook": "/computadores/notebooks",  # verificado 22/12/2026: HTTP 200, itens "Notebook ..."
}

# Caminhos alternativos (busca), usados so quando o principal falha (404, sem cards, redirecionado).
# Produtos vindos de uma alternativa passam sempre por nome_pertence_a_categoria.
# /busca/<termo> redireciona para a categoria equivalente (?search-term=); path final difere de proposito
ALTERNATIVAS: dict[str, tuple[str, ...]] = {
    "notebook": ("/busca/notebook",),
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
