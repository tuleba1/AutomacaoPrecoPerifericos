"""Ponto de entrada do coletor.

  python -m coletor                    agendado (SITE, HORA e DIAS; ou COLETA_LOJAS, COLETA_HORARIOS e COLETA_DIAS)
  python -m coletor --mostrar-agenda   valida a agenda e lista os proximos disparos (nao toca no banco)
  python -m coletor --agora            uma coleta imediata (codigo 75 se outra coleta estiver rodando)
  python -m coletor --agora --lojas kabum --categorias mouse --max-paginas 1
"""

from __future__ import annotations

import argparse
import logging
import os
import signal
import sys
import threading
from collections.abc import Mapping
from datetime import datetime

from config.ambiente import AmbienteInvalido, ambiente_atual, exigir_contexto_docker
from coletor import agendador
from coletor.agenda import AgendaInvalida, carregar_agenda, proximos_disparos
from coletor.coleta import carregar_coleta, opcoes_do_env
from coletor.lock import LockAdvisoryPostgres, chave_da_loja, engine_dedicado
from coletor.lojas import LOJAS_COM_NAVEGADOR, LOJAS_CONHECIDAS, loja_do_env

CODIGO_CONFIG = 2
CODIGO_COLETA = 1
CODIGO_LOCK_OCUPADO = 75  # EX_TEMPFAIL

logger = logging.getLogger("coletor")


def _argumentos(argv=None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(prog="python -m coletor", description="Coletor agendado de precos")
    parser.add_argument("--agora", action="store_true", help="executa uma coleta imediata e sai")
    parser.add_argument("--mostrar-agenda", action="store_true", help="valida a agenda e mostra os proximos disparos")
    parser.add_argument("--lojas", nargs="+", default=None, help="(com --agora) restringe as lojas")
    parser.add_argument("--categorias", nargs="+", default=None, help="(com --agora) canonicos, aliases ou grupos")
    parser.add_argument("--max-paginas", type=int, default=None, help="(com --agora) limite de paginas por categoria")
    args = parser.parse_args(argv)
    if args.max_paginas is not None and args.max_paginas < 1:
        parser.error("--max-paginas deve ser >= 1")
    if not args.agora and (args.lojas or args.categorias or args.max_paginas):
        parser.error("--lojas, --categorias e --max-paginas so valem com --agora")
    if args.agora and args.mostrar_agenda:
        parser.error("use --agora ou --mostrar-agenda, nao os dois")
    return args


def _configurar_log() -> None:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s%(msecs)03d %(levelname)s %(name)s: %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S,%z",
        stream=sys.stdout,
    )


def _travas_de_ambiente(env: Mapping[str, str]) -> None:
    """PROD so roda dentro do container (APP_CONTEXTO=docker)."""
    if ambiente_atual(env) == "prod":
        exigir_contexto_docker(env)


class ErroConfiguracao(Exception):
    """Valor invalido em COLETA_* ou nos argumentos, detectado antes de qualquer coleta."""


def _preparar_validando(env, args=None, deve_parar=None):
    """_preparar_coleta, convertendo ValueError (fase de configuracao) em ErroConfiguracao."""
    try:
        return _preparar_coleta(env, args, deve_parar)
    except ValueError as erro:
        raise ErroConfiguracao(str(erro)) from erro


def _lojas_do_env(env: Mapping[str, str]):
    try:
        return loja_do_env(env)
    except ValueError as erro:
        raise ErroConfiguracao(str(erro)) from erro


def mostrar_agenda(env: Mapping[str, str], agora: datetime | None = None) -> int:
    agenda = carregar_agenda(env)
    lojas = _lojas_do_env(env)
    agora = agora or datetime.now(agenda.tz)
    dias = ", ".join("ultimo" if d < 0 else str(d) for d in agenda.dias) if agenda.dias else "todos os dias"
    print(f"Loja        : {', '.join(lojas) if lojas else 'nao definida'}")
    horarios = ", ".join(h.strftime("%H:%M") for h in agenda.horarios)
    print(f"Dias do mes : {dias}")
    print(f"Horarios    : {horarios}")
    print(f"Fuso        : {agenda.tz.key}")
    print(f"Tolerancia  : {agenda.tolerancia_min} min (disparo atrasado alem disso e pulado)")
    print(f"Agora       : {agora.astimezone(agenda.tz):%Y-%m-%d %H:%M:%S %Z (%z)}")
    print("Proximas 5 coletas:")
    for momento in proximos_disparos(agenda, agora, 5):
        print(f"  - {momento:%Y-%m-%d %H:%M %Z (%z)}  ({momento:%a})")
    return 0


def _preparar_coleta(env: Mapping[str, str], args: argparse.Namespace | None = None, deve_parar=None):
    """Valida alvo/opcoes e devolve (coleta(), lock, guarda). SystemExit se o alvo for inseguro.

    deve_parar: callback opcional repassado a executar_coleta (encerrar entre lojas/categorias).
    """
    modulo = carregar_coleta()
    from guarda_ambiente import exigir_alvo_coleta

    # Sem permitir_fora_docker de proposito: o coletor so roda no Docker (_travas_de_ambiente ja
    # exigiu APP_CONTEXTO=docker); o escape existe apenas nos CLIs manuais de tools/.
    banco = exigir_alvo_coleta()
    opcoes = opcoes_do_env(env, modulo)
    max_paginas = None
    if args is not None:
        if args.lojas:
            opcoes["lojas"] = tuple(args.lojas)
            invalidas = [l for l in args.lojas if l not in modulo.LOJAS]
            if invalidas:
                raise ValueError(f"--lojas invalido: {invalidas} (validas: {', '.join(modulo.LOJAS)})")
        if args.categorias:
            opcoes["categorias"] = modulo.resolver_categorias(args.categorias)
        max_paginas = args.max_paginas

    lojas = tuple(opcoes["lojas"])
    if (env.get("COLETOR_COM_NAVEGADOR") or "").strip().lower() == "false":
        exigem = sorted(l for l in lojas if l in LOJAS_COM_NAVEGADOR)
        if exigem:
            raise ValueError(
                f"a loja {', '.join(exigem)} exige navegador; use a imagem coletor-{exigem[0]} "
                "(esta imagem nao tem Chromium)"
            )

    def coleta() -> int:
        extras = {"deve_parar": deve_parar} if deve_parar is not None else {}
        _, codigo = modulo.executar_coleta(banco=banco, max_paginas=max_paginas, **opcoes, **extras)
        return codigo

    from database.connection import engine

    return (
        coleta,
        LockAdvisoryPostgres(engine_dedicado(engine), chaves=[chave_da_loja(l) for l in sorted(lojas)]),
        exigir_alvo_coleta,
    )


def _rotulo_lojas(env: Mapping[str, str], args: argparse.Namespace | None = None) -> str:
    if args is not None and args.lojas:
        return ", ".join(args.lojas)
    try:
        lojas = loja_do_env(env)
    except ValueError:
        lojas = None
    return ", ".join(lojas) if lojas else ", ".join(LOJAS_CONHECIDAS)


def executar_agora(env: Mapping[str, str], args: argparse.Namespace) -> int:
    coleta, lock, _ = _preparar_validando(env, args)
    try:
        obtido = lock.adquirir()
    except Exception as erro:  # noqa: BLE001 - banco fora do ar, rede, credenciais...
        logger.error(
            "Nao foi possivel adquirir o lock de coleta (banco indisponivel?): %s: %s", type(erro).__name__, erro
        )
        print(f"ERRO: nao foi possivel conectar ao banco para adquirir o lock ({type(erro).__name__}).", file=sys.stderr)
        return CODIGO_COLETA
    if not obtido:
        logger.error("Outra coleta da loja %s esta em andamento (lock ocupado).", _rotulo_lojas(env, args))
        return CODIGO_LOCK_OCUPADO
    try:
        return coleta()
    except ValueError as erro:  # erro de coleta, nao de configuracao (a configuracao ja foi validada)
        logger.error("Coleta falhou: %s", erro)
        print(f"ERRO DE COLETA: {erro}", file=sys.stderr)
        return CODIGO_COLETA
    finally:
        lock.liberar()


def executar_agendado(env: Mapping[str, str]) -> int:
    agenda = carregar_agenda(env)
    if _lojas_do_env(env) is None:
        raise ErroConfiguracao(f"nenhuma loja definida: defina SITE ({'|'.join(sorted(LOJAS_CONHECIDAS))})")
    parar = threading.Event()
    coleta, lock, guarda = _preparar_validando(env, None, parar.is_set)

    def _sinal(signum, _frame):
        logger.info("Sinal %s recebido; encerrando apos a loja/categoria em andamento (as demais serao puladas).", signum)
        parar.set()

    signal.signal(signal.SIGTERM, _sinal)
    signal.signal(signal.SIGINT, _sinal)
    logger.info("Coletor iniciado (APP_ENV=%s, loja=%s).", ambiente_atual(env), _rotulo_lojas(env))
    agendador.executar_loop(
        agenda, coleta, lock,
        relogio=lambda: datetime.now(agenda.tz),
        esperar=parar.wait,
        parar=parar,
        guarda=guarda,
        lojas=_rotulo_lojas(env),
    )
    return 0


def main(argv=None, env: Mapping[str, str] = os.environ) -> int:
    args = _argumentos(argv)
    _configurar_log()
    try:
        if args.mostrar_agenda:
            return mostrar_agenda(env)
        _travas_de_ambiente(env)
        return executar_agora(env, args) if args.agora else executar_agendado(env)
    except (AgendaInvalida, AmbienteInvalido, ErroConfiguracao) as erro:
        print(f"ERRO DE CONFIGURACAO: {erro}", file=sys.stderr)
        return CODIGO_CONFIG


if __name__ == "__main__":
    raise SystemExit(main())
