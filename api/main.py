"""API FastAPI + dashboard estatico.

Subir:  .\\.venv\\Scripts\\python.exe -m uvicorn api.main:app --reload
Abrir:  http://127.0.0.1:8000
"""

from pathlib import Path

from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles

from api.routers import historico, painel, produtos

WEB_DIR = Path(__file__).resolve().parents[1] / "web"

app = FastAPI(title="Precos de Perifericos", version="1.0.0")

# /api/produtos/historico precisa vir antes de rotas dinamicas de produtos
app.include_router(historico.router)
app.include_router(produtos.router)
app.include_router(painel.router)

# deve ser o ultimo: serve o dashboard em "/"
app.mount("/", StaticFiles(directory=WEB_DIR, html=True, check_dir=False), name="web")
