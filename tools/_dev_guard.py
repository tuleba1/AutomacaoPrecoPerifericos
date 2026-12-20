"""Guarda compartilhada: aborta scripts de escrita fora do banco DEV (pcprice_Dev)."""

from __future__ import annotations

import sys
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parents[1]
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from database.connection import engine  # noqa: E402


def exigir_banco_dev() -> str:
    """Retorna o nome do banco se for DEV; caso contrario aborta (sem expor credenciais)."""
    nome = (engine.url.database or "").lower()
    if nome != "pcprice_dev":
        raise SystemExit(
            f"ABORTADO: o banco configurado ('{engine.url.database}') nao e o DEV (pcprice_Dev)."
        )
    return engine.url.database
