"""Guardas compartilhadas: separam DEV e PROD antes de qualquer escrita ou coleta.

- exigir_banco_dev(): aborta fora do banco DEV (pcprice_Dev).
- exigir_alvo_coleta(): coleta em DEV (como antes) ou em PROD (APP_ENV=prod + PROD_DB_NAME).
- exigir_alvo_preparacao(): preparacao de schema; em PROD exige --confirmar-banco com o nome exato.
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parents[1]
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from config.ambiente import AmbienteInvalido, ambiente_atual, descrever_alvo, exigir_contexto_docker, validar_alvo  # noqa: E402
from database.connection import engine  # noqa: E402


def exigir_banco_dev() -> str:
    """Retorna o nome do banco se for DEV; caso contrario aborta (sem expor credenciais)."""
    nome = (engine.url.database or "").lower()
    if nome != "pcprice_dev":
        raise SystemExit(
            f"ABORTADO: o banco configurado ('{engine.url.database}') nao e o DEV (pcprice_Dev)."
        )
    return engine.url.database


def _exigir_docker_se_prod(permitir_fora_docker: bool) -> None:
    if not permitir_fora_docker:
        try:
            exigir_contexto_docker()
        except AmbienteInvalido as erro:
            raise SystemExit(f"ABORTADO: {erro} (escape explicito: --permitir-fora-docker)") from erro


def exigir_alvo_coleta(permitir_fora_docker: bool = False) -> str:
    """Valida o alvo da coleta conforme APP_ENV e retorna o nome do banco.

    Em PROD exige tambem APP_CONTEXTO=docker, salvo permitir_fora_docker=True (--permitir-fora-docker).
    """
    try:
        ambiente = ambiente_atual()
        if ambiente == "dev":
            return exigir_banco_dev()
        _exigir_docker_se_prod(permitir_fora_docker)
        validar_alvo(ambiente, engine.url.database, engine.url.host)
    except AmbienteInvalido as erro:
        raise SystemExit(f"ABORTADO: {erro}") from erro
    return engine.url.database


def exigir_alvo_preparacao(
    confirmar_banco: str | None = None, simular: bool = False, permitir_fora_docker: bool = False
) -> tuple[str, bool]:
    """Valida o alvo da preparacao de banco. Retorna (nome_do_banco, eh_prod).

    DEV: igual a exigir_banco_dev(). Qualquer outro banco exige APP_ENV=prod, PROD_DB_NAME
    coerente e --confirmar-banco igual (exato) ao nome do banco (dispensado em --simular,
    que nao escreve nada). Em PROD exige tambem APP_CONTEXTO=docker, salvo permitir_fora_docker=True
    ou simular (que nao escreve nada).
    """
    try:
        ambiente = ambiente_atual()
    except AmbienteInvalido as erro:
        raise SystemExit(f"ABORTADO: {erro}") from erro
    if ambiente == "dev":
        return exigir_banco_dev(), False
    if not simular:
        _exigir_docker_se_prod(permitir_fora_docker)
    banco = engine.url.database or ""
    try:
        validar_alvo(ambiente, banco, engine.url.host)
    except AmbienteInvalido as erro:
        raise SystemExit(f"ABORTADO: {erro}") from erro
    print(f"Alvo: {descrever_alvo(banco, engine.url.host)}")
    if not simular and (confirmar_banco or "") != banco:
        raise SystemExit(
            f"ABORTADO: para preparar o banco de PROD informe --confirmar-banco {banco} "
            "(nome exato; use --simular para apenas visualizar)."
        )
    return banco, True


def parser_preparacao(descricao: str):
    """ArgumentParser comum dos scripts de preparacao: --confirmar-banco NOME e --simular."""
    import argparse

    parser = argparse.ArgumentParser(description=descricao)
    parser.add_argument(
        "--confirmar-banco", metavar="NOME", default=None,
        help="obrigatorio fora do DEV: nome exato do banco de PROD que sera alterado",
    )
    parser.add_argument(
        "--simular", action="store_true",
        help="mostra o que seria feito e sai, sem abrir sessao nem escrever no banco",
    )
    parser.add_argument(
        "--permitir-fora-docker", action="store_true",
        help="PROD fora do container (APP_CONTEXTO != docker): escape explicito e consciente",
    )
    return parser
