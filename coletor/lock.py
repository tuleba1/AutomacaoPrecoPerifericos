"""Trava para impedir duas coletas simultaneas (advisory lock do PostgreSQL)."""

from __future__ import annotations

from typing import Protocol

from sqlalchemy import create_engine, text
from sqlalchemy.pool import NullPool

CHAVE_PADRAO = 7_310_042_001  # bigint arbitrario e estavel para "coleta de precos"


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
    """

    def __init__(self, engine, chave: int = CHAVE_PADRAO) -> None:
        self._engine = engine
        self._chave = chave
        self._conn = None

    def adquirir(self) -> bool:
        if self._conn is not None:
            return True
        conn = self._engine.connect()
        try:
            obtido = bool(conn.execute(text("SELECT pg_try_advisory_lock(:k)"), {"k": self._chave}).scalar())
            conn.commit()  # nao deixa a conexao "idle in transaction"; o lock e da sessao
        except Exception:
            conn.close()
            raise
        if not obtido:
            conn.close()
            return False
        self._conn = conn
        return True

    def liberar(self) -> None:
        conn, self._conn = self._conn, None
        if conn is None:
            return
        try:
            conn.execute(text("SELECT pg_advisory_unlock(:k)"), {"k": self._chave})
            conn.commit()
        except Exception:  # noqa: BLE001 - fechar a conexao ja libera o lock
            pass
        finally:
            conn.close()
