"""API FastAPI + dashboard estatico.

Subir:  .\\.venv\\Scripts\\python.exe -m uvicorn api.main:app --reload
Abrir:  http://127.0.0.1:8000

Em PROD (Docker) a documentacao interativa fica desligada com API_DOCS=false.

Alvo do banco: com APP_ENV=prod, o startup valida o banco/host conectados contra PROD_DB_NAME /
PROD_DB_HOST (config.ambiente.validar_alvo) e falha rapido se divergirem. Com APP_ENV=dev (padrao)
nao ha validacao na API, para manter o comportamento de sempre.
"""

import logging
import os
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles

from config.ambiente import AmbienteInvalido, ambiente_atual, descrever_alvo, validar_alvo
from config.arquivo_env import carregar_ambiente

# Antes de importar api.routers: modulos como api/services/consultas.py leem variaveis
# (ex.: PRECO_VALIDADE_DIAS) no import, e elas vem do .env.dev/.env.prod.
carregar_ambiente()

from api.routers import historico, painel, produtos  # noqa: E402
from database.connection import engine  # noqa: E402

WEB_DIR = Path(__file__).resolve().parents[1] / "web"
TITULO = "Preços de Periféricos e Hardware"


def docs_habilitado(valor: str | None) -> bool:
    """API_DOCS: 'false'/'0'/'no'/'off' desligam; ausente = ligado (DEV)."""
    return (valor or "true").strip().lower() not in ("false", "0", "no", "off", "nao", "não")


logger = logging.getLogger("api")


def validar_alvo_do_banco(env=os.environ, motor=None) -> None:
    """Em PROD, falha (AmbienteInvalido, sem senha na mensagem) se o banco/host nao forem os esperados."""
    motor = motor if motor is not None else engine
    ambiente = ambiente_atual(env)
    if ambiente != "prod":
        return
    try:
        validar_alvo(ambiente, motor.url.database, motor.url.host, env)
    except AmbienteInvalido as erro:
        logger.error("ABORTADO: %s", erro)
        raise
    logger.info("Alvo do banco validado: %s", descrever_alvo(motor.url.database, motor.url.host, env))


@asynccontextmanager
async def _lifespan(_app: FastAPI):
    validar_alvo_do_banco()
    yield


def criar_app(docs: bool = True) -> FastAPI:
    app = FastAPI(
        lifespan=_lifespan,
        title=TITULO,
        version="1.0.0",
        docs_url="/docs" if docs else None,
        redoc_url="/redoc" if docs else None,
        openapi_url="/openapi.json" if docs else None,
    )

    @app.get("/api/saude", include_in_schema=False)
    def saude() -> dict:
        """Healthcheck do container: nao consulta o banco."""
        return {"status": "ok"}

    # /api/produtos/historico precisa vir antes de rotas dinamicas de produtos
    app.include_router(historico.router)
    app.include_router(produtos.router)
    app.include_router(painel.router)

    # deve ser o ultimo: serve o dashboard em "/"
    app.mount("/", StaticFiles(directory=WEB_DIR, html=True, check_dir=False), name="web")
    return app


app = criar_app(docs_habilitado(os.getenv("API_DOCS")))
