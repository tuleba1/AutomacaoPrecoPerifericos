"""Trava para impedir duas coletas simultaneas (advisory lock do PostgreSQL)."""

from __future__ import annotations

import hashlib
from typing import Protocol

from sqlalchemy import create_engine, text
from sqlalchemy.pool import NullPool

CHAVE_PADRAO = 7_310_042_001  # bigint arbitrario e estavel para "coleta de precos"


def chave_da_loja(loja: str) -> int:
    """Chave bigint estavel (positiva) do lock de coleta de uma loja."""
    digest = hashlib.sha256(f"precos-coleta:{loja.lower()}".encode()).digest()
    return int.from_bytes(digest[:8], "big") & 0x7FFF_FFFF_FFFF_FFFF


# TCP keepalives (psycopg2/libpq): detectam conexao morta durante coletas longas, em que a
# sessao fica parada. Se a conexao cair, o PostgreSQL libera o advisory lock.
KEEPALIVES = {"connect_timeout": 10, "keepalives": 1, "keepalives_idle": 60, "keepalives_interval": 10, "keepalives_count": 5}


def engine_dedicado(engine):
    """Engine so para o lock: uma conexao por vez (NullPool), com keepalives TCP.

    Importante: o advisory lock e da sessao, entao NAO funciona atras de pooler em modo
    transaction (PgBouncer): conecte direto no PostgreSQL ou use pooler em modo session.
    Drivers que nao sao psycopg2 recebem o engine original.
    """
    if "psycopg2" not in (engine.url.drivername or ""):
        return engine
    return create_engine(engine.url, poolclass=NullPool, connect_args=dict(KEEPALIVES))


class LockColeta(Protocol):
    def adquirir(self) -> bool: ...

    def liberar(self) -> None: ...


class LockAdvisoryPostgres:
    """pg_try_advisory_lock em conexao dedicada, mantida aberta durante toda a coleta.

    O lock e da sessao: se o processo morrer, o PostgreSQL o libera ao derrubar a conexao.
    Com `chaves`, obtem todas na mesma conexao (tudo ou nada); se alguma estiver ocupada,
    libera as ja obtidas e adquirir() devolve False (`chave_ocupada` guarda qual).
    """

    def __init__(self, engine, chave: int = CHAVE_PADRAO, chaves=None) -> None:
        self._engine = engine
        self._chaves = list(chaves) if chaves else [chave]
        self._conn = None
        self.chave_ocupada: int | None = None

    def adquirir(self) -> bool:
        if self._conn is not None:
            return True
        conn = self._engine.connect()
        obtidas: list[int] = []
        try:
            for chave in self._chaves:
                if not bool(conn.execute(text("SELECT pg_try_advisory_lock(:k)"), {"k": chave}).scalar()):
                    self.chave_ocupada = chave
                    for obtida in obtidas:
                        conn.execute(text("SELECT pg_advisory_unlock(:k)"), {"k": obtida})
                    conn.commit()
                    conn.close()
                    return False
                obtidas.append(chave)
            conn.commit()  # nao deixa a conexao "idle in transaction"; o lock e da sessao
        except Exception:
            conn.close()
            raise
        self.chave_ocupada = None
        self._conn = conn
        return True

    def liberar(self) -> None:
        conn, self._conn = self._conn, None
        if conn is None:
            return
        try:
            for chave in self._chaves:
                conn.execute(text("SELECT pg_advisory_unlock(:k)"), {"k": chave})
            conn.commit()
        except Exception:  # noqa: BLE001 - fechar a conexao ja libera o lock
            pass
        finally:
            conn.close()
