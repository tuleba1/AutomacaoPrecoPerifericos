"""Escolha da loja de um coletor (puro, sem I/O): SITE > COLETA_LOJAS."""

from __future__ import annotations

import re
from collections.abc import Mapping

LOJAS_CONHECIDAS = ("pichau", "kabum", "terabyte")
LOJAS_COM_NAVEGADOR = frozenset({"terabyte"})

_SEPARADORES = re.compile(r"[,|]")


def _csv(valor: str | None) -> list[str]:
    return [p.strip().lower() for p in re.split(r"[,|]", valor or "") if p.strip()]


def loja_do_env(env: Mapping[str, str]) -> tuple[str, ...] | None:
    """Lojas configuradas: SITE (uma so) vence COLETA_LOJAS (varias). None se nenhuma foi definida.

    ValueError (mensagem em portugues) se algum valor for invalido.
    """
    site = (env.get("SITE") or "").strip()
    if site:
        if _SEPARADORES.search(site):
            raise ValueError(f"SITE aceita uma unica loja por servico (valor: {site!r})")
        loja = site.lower()
        if loja not in LOJAS_CONHECIDAS:
            raise ValueError(f"SITE invalido: '{site}' (validas: {', '.join(LOJAS_CONHECIDAS)})")
        return (loja,)
    lojas = _csv(env.get("COLETA_LOJAS"))
    if not lojas:
        return None
    desconhecidas = [l for l in lojas if l not in LOJAS_CONHECIDAS]
    if desconhecidas:
        raise ValueError(f"COLETA_LOJAS invalido: {desconhecidas} (validas: {', '.join(LOJAS_CONHECIDAS)})")
    return tuple(dict.fromkeys(lojas))
