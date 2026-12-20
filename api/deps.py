from collections.abc import Iterator

from sqlalchemy.orm import Session

from database.connection import SessionLocal


def get_session() -> Iterator[Session]:
    with SessionLocal() as session:
        yield session


# Texto livre sem byte NUL (o PostgreSQL rejeita \x00 e geraria HTTP 500).
SEM_NUL = r"^[^\x00]*$"
