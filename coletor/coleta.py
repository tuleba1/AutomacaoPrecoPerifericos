"""Ponte entre o agendador e tools/executar_todas_lojas.py (coleta de todas as lojas/categorias)."""

from __future__ import annotations

import sys
from collections.abc import Mapping
from pathlib import Path
from types import ModuleType

from coletor.lojas import loja_do_env

ROOT_DIR = Path(__file__).resolve().parents[1]
TOOLS_DIR = ROOT_DIR / "tools"


def carregar_coleta() -> ModuleType:
    """Importa tools/executar_todas_lojas.py.

    Debito conhecido: tools/ nao e um pacote, entao o diretorio entra no sys.path.
    """
    for caminho in (str(ROOT_DIR), str(TOOLS_DIR)):
        if caminho not in sys.path:
            sys.path.insert(0, caminho)
    import executar_todas_lojas

    return executar_todas_lojas


def _csv(valor: str | None) -> list[str]:
    return [p.strip() for p in (valor or "").split(",") if p.strip()]


def opcoes_do_env(env: Mapping[str, str], modulo: ModuleType | None = None) -> dict:
    """SITE|COLETA_LOJAS / COLETA_CATEGORIAS / COLETA_PAUSA -> kwargs de executar_coleta.

    Vazio significa padrao: todas as lojas, categorias ativas descobertas no banco, pausa padrao.
    Levanta ValueError (mensagem em portugues) se algum valor for invalido.
    """
    modulo = modulo or carregar_coleta()
    opcoes: dict = {}

    lojas = loja_do_env(env)  # SITE (uma loja) vence COLETA_LOJAS (varias)
    if lojas is not None:
        desconhecidas = [l for l in lojas if l not in modulo.LOJAS]
        if desconhecidas:
            raise ValueError(f"SITE/COLETA_LOJAS invalido: {desconhecidas} (validas: {', '.join(modulo.LOJAS)})")
    opcoes["lojas"] = lojas if lojas else modulo.LOJAS

    termos = _csv(env.get("COLETA_CATEGORIAS"))
    if termos:
        try:
            opcoes["categorias"] = modulo.resolver_categorias(termos)
        except ValueError as erro:
            raise ValueError(f"COLETA_CATEGORIAS invalido: {erro}") from erro
    else:
        opcoes["categorias"] = None

    pausa = (env.get("COLETA_PAUSA") or "").strip()
    if pausa:
        try:
            valor = float(pausa)
        except ValueError:
            raise ValueError(f"COLETA_PAUSA invalido: '{pausa}' (segundos, ex.: 3)") from None
        if valor < 0:
            raise ValueError(f"COLETA_PAUSA invalido: '{pausa}' (deve ser >= 0)")
        opcoes["pausa"] = valor
    return opcoes
