"""Categorias canonicas e aliases de public.tipos_produto (somente stdlib).

Regra: so o tipo canonico e coletado e gravado; aliases (sinonimos, plurais, formas
legadas) sao normalizados para o canonico. Este modulo e importado tambem pela API,
por isso nao pode depender de bibliotecas de terceiros nem do banco.
"""

from __future__ import annotations

import importlib
import re
import unicodedata

GRUPOS = ("perifericos", "hardware", "monitores", "notebooks")

# canonico -> (grupo, aliases ja normalizados por normalizar_slug)
_DEFINICOES: dict[str, tuple[str, tuple[str, ...]]] = {
    "mouse": ("perifericos", ("mouses",)),
    "teclado": ("perifericos", ("teclados",)),
    "headset": ("perifericos", ("fone", "fones", "fone-de-ouvido", "headsets")),
    "mousepad": ("perifericos", ("mousepads", "mouse-pad", "mouse-pads")),
    "microfone": ("perifericos", ("microfones",)),
    "webcam": ("perifericos", ("webcams",)),
    "caixa-de-som": ("perifericos", ("caixa", "som", "caixas-de-som")),
    "acessorios": ("perifericos", ("acessorio",)),
    "processador": ("hardware", ("processadores", "cpu")),
    "placa-mae": ("hardware", ("placas-mae",)),
    "memoria": ("hardware", ("memorias", "ram")),
    "placa-de-video": ("hardware", ("placas-de-video", "gpu")),
    "hd": ("hardware", ("hdd",)),
    "ssd": ("hardware", ()),
    "fonte": ("hardware", ("fontes", "psu")),
    "gabinete": ("hardware", ("gabinetes", "case")),
    "monitores-gamer": ("monitores", ("monitor", "monitores")),
    "notebook": ("notebooks", ("notebooks", "laptop", "laptops")),
}

# "perifericos"/"periferico" sao meta-tipos (nunca coletados como categoria)
CATEGORIAS_META = frozenset({"periferico", "perifericos"})


def normalizar_slug(valor: object) -> str:
    """minusculo, sem acento, qualquer separador -> "-" (ex.: "Caixa de Som" -> "caixa-de-som")."""
    texto = "" if valor is None else str(valor)
    sem_acento = unicodedata.normalize("NFKD", texto).encode("ascii", "ignore").decode("ascii")
    return re.sub(r"[^a-z0-9]+", "-", sem_acento.casefold()).strip("-")


GRUPO_POR_CANONICO: dict[str, str] = {c: g for c, (g, _) in _DEFINICOES.items()}

ALIAS_PARA_CANONICO: dict[str, str] = {}
for _canonico, (_grupo, _aliases) in _DEFINICOES.items():
    ALIAS_PARA_CANONICO[_canonico] = _canonico
    for _alias in _aliases:
        ALIAS_PARA_CANONICO[_alias] = _canonico
del _canonico, _grupo, _aliases, _alias

LOJAS_SUPORTADAS = ("pichau", "kabum", "terabyte")


def canonico(tipo: object) -> str | None:
    """Canonico de um tipo/alias, ou None se desconhecido ou meta."""
    slug = normalizar_slug(tipo)
    if slug in CATEGORIAS_META:
        return None
    return ALIAS_PARA_CANONICO.get(slug)


def aliases_de(canonico_: str) -> list[str]:
    """Aliases (normalizados) que apontam para o canonico, sem incluir o proprio."""
    alvo = canonico(canonico_)
    if alvo is None:
        return []
    return [a for a, c in ALIAS_PARA_CANONICO.items() if c == alvo and a != alvo]


def grupo_de(canonico_: str) -> str | None:
    alvo = canonico(canonico_)
    return GRUPO_POR_CANONICO.get(alvo) if alvo else None


def canonicos_do_grupo(grupo: str) -> list[str]:
    alvo = normalizar_slug(grupo)
    return [c for c, g in GRUPO_POR_CANONICO.items() if g == alvo]


def suporta(loja: str, canonico_: str) -> bool:
    """True se a loja tem caminho confirmado para a categoria (caminhos.py da loja)."""
    alvo = canonico(canonico_)
    nome = (loja or "").strip().lower()
    if alvo is None or nome not in LOJAS_SUPORTADAS:
        return False
    modulo = importlib.import_module(f"app.scrapers.{nome}.caminhos")
    return modulo.caminho_categoria(alvo) is not None
