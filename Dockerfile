# Imagem de PROD com varios targets (uma imagem de coleta por loja):
#   api               -> API FastAPI + dashboard (python:3.12-slim, sem navegador)
#   coletor-kabum     -> coletor agendado da Kabum   (python:3.12-slim, sem navegador)
#   coletor-pichau    -> coletor agendado da Pichau  (python:3.12-slim, sem navegador)
#   coletor-terabyte  -> coletor agendado da Terabyte (imagem oficial do Playwright, com Chromium)
#
#   docker build --target api              -t precos-api .
#   docker build --target coletor-kabum    -t precos-coletor-kabum .
#   docker build --target coletor-pichau   -t precos-coletor-pichau .
#   docker build --target coletor-terabyte -t precos-coletor-terabyte .
# (use `docker compose build`; veja docs/SCRAPERS_E_DASHBOARD.md)
#
# Segredos nunca entram na imagem: .env*, app.conf e .cache_cookies ficam fora (.dockerignore);
# a configuracao chega por env_file/variaveis no `docker compose`.

# Deve ser IGUAL a versao de playwright em Requirements.lock (conferido por teste).
ARG PLAYWRIGHT_VERSION=1.64.1

# ------------------------------------------------------------------------ base-leve
FROM python:3.12-slim AS base-leve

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

# ----------------------------------------------------------------------------- api
FROM base-leve AS api

USER app
EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=5s --start-period=15s --retries=3 \
    CMD ["python", "-c", "import urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8000/api/saude', timeout=4).status == 200 else 1)"]

CMD ["uvicorn", "api.main:app", "--host", "0.0.0.0", "--port", "8000", "--proxy-headers"]

# ------------------------------------------------------------------- coletor-leve
# Coletor sem navegador (Kabum e Pichau usam so requests/__NEXT_DATA__).
FROM base-leve AS coletor-leve

# HOME gravavel para o usuario app (cookies e relatorios)
RUN mkdir -p /home/app /app/.cache_cookies /app/data/relatorios \
    && chown -R app:app /app/.cache_cookies /app/data /home/app
ENV HOME=/home/app \
    COLETOR_COM_NAVEGADOR=false

USER app

ENTRYPOINT ["python", "-m", "coletor"]

# ---------------------------------------------------------------- coletor-navegador
FROM mcr.microsoft.com/playwright/python:v${PLAYWRIGHT_VERSION}-noble AS coletor-navegador

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    PIP_BREAK_SYSTEM_PACKAGES=1 \
    APP_CONTEXTO=docker \
    SCRAPER_HEADLESS=true \
    COLETOR_COM_NAVEGADOR=true \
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

# --------------------------------------------------------------- coletores por loja
FROM coletor-leve AS coletor-kabum
ENV SITE=kabum

FROM coletor-leve AS coletor-pichau
ENV SITE=pichau

FROM coletor-navegador AS coletor-terabyte
ENV SITE=terabyte
