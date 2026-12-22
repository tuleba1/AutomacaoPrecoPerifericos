"""Separacao DEV/PROD: valida o banco alvo conforme APP_ENV (somente stdlib, sem importar database)."""

from __future__ import annotations

import logging
import os
from collections.abc import Mapping

BANCO_DEV = "pcprice_dev"
AMBIENTES = ("dev", "prod")
PLACEHOLDER = "change_me"

logger = logging.getLogger(__name__)


class AmbienteInvalido(Exception):
    """Ambiente ou banco alvo incompativel com o ambiente declarado."""


def ambiente_atual(env: Mapping[str, str] = os.environ) -> str:
    """APP_ENV: 'dev' (padrao) ou 'prod'. Qualquer outro valor e erro."""
    valor = (env.get("APP_ENV") or "").strip().lower() or "dev"
    if valor not in AMBIENTES:
        raise AmbienteInvalido(f"APP_ENV invalido: '{valor}' (use 'dev' ou 'prod')")
    return valor


def em_docker(env: Mapping[str, str] = os.environ) -> bool:
    """True se APP_CONTEXTO=docker (definido pelo Dockerfile)."""
    return (env.get("APP_CONTEXTO") or "").strip().lower() == "docker"


def exigir_contexto_docker(env: Mapping[str, str] = os.environ) -> None:
    """PROD so roda dentro do container. Levanta AmbienteInvalido fora dele."""
    if not em_docker(env):
        raise AmbienteInvalido("APP_ENV=prod so e aceito dentro do container Docker (APP_CONTEXTO=docker)")


def validar_alvo(ambiente: str, banco: str | None, host: str | None, env: Mapping[str, str] = os.environ) -> None:
    """Garante que o banco conectado combina com o ambiente. Levanta AmbienteInvalido."""
    nome = (banco or "").strip().lower()
    if ambiente == "dev":
        if nome != BANCO_DEV:
            raise AmbienteInvalido(f"APP_ENV=dev exige o banco '{BANCO_DEV}', mas o configurado e '{banco}'")
        return
    if ambiente != "prod":
        raise AmbienteInvalido(f"APP_ENV invalido: '{ambiente}'")
    if nome == BANCO_DEV or not nome:
        raise AmbienteInvalido(f"APP_ENV=prod nao pode usar o banco de DEV ('{banco}')")
    esperado = (env.get("PROD_DB_NAME") or "").strip().lower()
    if not esperado:
        raise AmbienteInvalido("APP_ENV=prod exige PROD_DB_NAME definido (nome exato do banco de PROD)")
    if esperado == PLACEHOLDER:
        raise AmbienteInvalido("PROD_DB_NAME ainda esta como CHANGE_ME: informe o nome real do banco de PROD")
    if esperado != nome:
        raise AmbienteInvalido(f"banco conectado ('{banco}') difere de PROD_DB_NAME ('{env.get('PROD_DB_NAME')}')")
    host_esperado = (env.get("PROD_DB_HOST") or "").strip().lower()
    if host_esperado == PLACEHOLDER:
        raise AmbienteInvalido("PROD_DB_HOST ainda esta como CHANGE_ME: informe o host real do banco de PROD")
    if not host_esperado:
        logger.warning("PROD_DB_HOST nao definido: o host do banco de PROD nao sera conferido (defina para travar o alvo).")
    if host_esperado and host_esperado != (host or "").strip().lower():
        raise AmbienteInvalido(f"host conectado ('{host}') difere de PROD_DB_HOST ('{env.get('PROD_DB_HOST')}')")


def descrever_alvo(banco: str | None, host: str | None, env: Mapping[str, str] = os.environ) -> str:
    """Resumo legivel do alvo, sem credenciais."""
    try:
        ambiente = ambiente_atual(env)
    except AmbienteInvalido:
        ambiente = "invalido"
    return f"ambiente={ambiente} banco={banco or '?'} host={host or '?'}"
