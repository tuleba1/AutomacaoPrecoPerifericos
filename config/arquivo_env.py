"""Carrega o arquivo de variaveis do ambiente certo (.env.dev ou .env.prod) sem misturar DEV e PROD."""

from __future__ import annotations

import logging
import os
from collections.abc import MutableMapping
from pathlib import Path

from dotenv import dotenv_values, load_dotenv

from config.ambiente import AMBIENTES, AmbienteInvalido, em_docker

ROOT = Path(__file__).resolve().parents[1]

logger = logging.getLogger(__name__)

_avisados: set[str] = set()


def _avisar(chave: str, mensagem: str) -> None:
    """Emite o aviso uma unica vez por processo."""
    if chave in _avisados:
        return
    _avisados.add(chave)
    logger.warning(mensagem)


def _ambiente_selecionado(env: MutableMapping[str, str]) -> str:
    valor = (env.get("APP_ENV") or "").strip().lower() or "dev"
    if valor not in AMBIENTES:
        raise AmbienteInvalido(f"APP_ENV invalido: '{valor}' (use 'dev' ou 'prod')")
    return valor


def _resolver_arquivo(env: MutableMapping[str, str], raiz: Path, ambiente: str) -> Path | None:
    explicito = (env.get("ENV_FILE") or "").strip()
    if explicito:
        caminho = Path(explicito)
        if not caminho.is_absolute():
            caminho = raiz / caminho
        if not caminho.is_file():
            raise AmbienteInvalido(f"ENV_FILE aponta para um arquivo inexistente: '{caminho}'")
        return caminho

    if ambiente == "prod":
        caminho = raiz / ".env.prod"
        return caminho if caminho.is_file() else None

    dev = raiz / ".env.dev"
    legado = raiz / ".env"
    if dev.is_file():
        if legado.is_file():
            _avisar(
                f"legado-ignorado:{raiz}",
                ".env foi ignorado: o DEV usa .env.dev. Remova o .env antigo para evitar confusao.",
            )
        return dev
    if legado.is_file():
        _avisar(
            f"legado-usado:{raiz}",
            ".env sera usado como DEV por compatibilidade; renomeie para .env.dev.",
        )
        return legado
    return None


def _checar_contaminacao(caminho: Path, ambiente: str) -> None:
    declarado = (dotenv_values(caminho).get("APP_ENV") or "").strip().lower()
    if declarado and declarado != ambiente:
        raise AmbienteInvalido(
            f"'{caminho.name}' declara APP_ENV={declarado}, mas o ambiente selecionado e '{ambiente}'. "
            "Use o arquivo do ambiente correto (.env.dev para dev, .env.prod para prod) ou ajuste "
            "APP_ENV/ENV_FILE do processo."
        )


def carregar_ambiente(env: MutableMapping[str, str] = os.environ, raiz: Path = ROOT) -> Path | None:
    """Carrega o arquivo do ambiente e devolve o caminho usado (None se nada foi carregado).

    Docker (APP_CONTEXTO=docker) nao carrega arquivo: o compose injeta as variaveis via env_file.
    Variaveis ja definidas no processo nunca sao sobrescritas.
    """
    if em_docker(env):
        return None
    ambiente = _ambiente_selecionado(env)
    caminho = _resolver_arquivo(env, Path(raiz), ambiente)
    if caminho is None:
        return None
    _checar_contaminacao(caminho, ambiente)
    if env is os.environ:
        load_dotenv(caminho, override=False)
    else:
        for chave, valor in dotenv_values(caminho).items():
            if valor is not None and chave not in env:
                env[chave] = valor
    return caminho
