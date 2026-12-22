# Imagem de PROD com dois targets:
#   api      -> API FastAPI + dashboard (python:3.12-slim, sem navegador)
#   coletor  -> agendador de coleta (imagem oficial do Playwright, com Chromium)
#
#   docker build --target api     -t precos-api .
#   docker build --target coletor -t precos-coletor .
# (use `docker compose build`; veja docs/SCRAPERS_E_DASHBOARD.md)
#
# Segredos nunca entram na imagem: .env*, app.conf e .cache_cookies ficam fora (.dockerignore);
# a configuracao chega por env_file/variaveis no `docker compose`.

# Deve ser IGUAL a versao de playwright em Requirements.lock (conferido por teste).
ARG PLAYWRIGHT_VERSION=1.64.1

# ----------------------------------------------------------------------------- api
FROM python:3.12-slim AS api

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    APP_CONTEXTO=docker \
    TZ=America/Sao_Paulo

WORKDIR /app

COPY Requirements.lock ./
RUN pip install --no-cache-dir -r Requirements.lock

RUN useradd --uid 10001 --user-group --no-create-home --shell /usr/sbin/nologin app

COPY app/ ./app/
COPY api/ ./api/
COPY config/ ./config/
COPY database/ ./database/
COPY tools/ ./tools/
COPY web/ ./web/
COPY coletor/ ./coletor/

USER app
EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=5s --start-period=15s --retries=3 \
    CMD ["python", "-c", "import urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8000/api/saude', timeout=4).status == 200 else 1)"]

CMD ["uvicorn", "api.main:app", "--host", "0.0.0.0", "--port", "8000", "--proxy-headers"]

# ------------------------------------------------------------------------- coletor
FROM mcr.microsoft.com/playwright/python:v${PLAYWRIGHT_VERSION}-noble AS coletor

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    PIP_BREAK_SYSTEM_PACKAGES=1 \
    APP_CONTEXTO=docker \
    SCRAPER_HEADLESS=true \
    TZ=America/Sao_Paulo

WORKDIR /app

COPY Requirements.lock ./
RUN pip install --no-cache-dir -r Requirements.lock

# HOME gravavel para o usuario app (Chromium/Playwright gravam perfil e caches em $HOME)
RUN useradd --uid 10001 --user-group --create-home --home-dir /home/app --shell /usr/sbin/nologin app \
    && mkdir -p /app/.cache_cookies /app/data/relatorios \
    && chown -R app:app /app/.cache_cookies /app/data /home/app
ENV HOME=/home/app

COPY app/ ./app/
COPY api/ ./api/
COPY config/ ./config/
COPY database/ ./database/
COPY tools/ ./tools/
COPY web/ ./web/
COPY coletor/ ./coletor/

USER app

ENTRYPOINT ["python", "-m", "coletor"]
