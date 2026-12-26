"""Loop do agendador: espera o proximo disparo e executa a coleta, serialmente.

Tudo que depende do mundo externo e injetavel (coleta, lock, relogio, esperar, parar, guarda),
o que permite testar sem rede, banco ou sleep real.
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from datetime import datetime, timedelta

from coletor.agenda import Agenda, disparos_pulados, proximo_disparo, proximos_disparos
from coletor.lock import LockColeta

logger = logging.getLogger("coletor")

FATIA_ESPERA_S = 30.0  # espera em fatias para reagir a ajustes de relogio e a sinais


def _fmt(momento: datetime) -> str:
    return momento.strftime("%Y-%m-%d %H:%M:%S %Z (%z)")


def logar_agenda(agenda: Agenda, agora: datetime, n: int = 5) -> None:
    logger.info("Proximas %d coletas (%s):", n, agenda.tz.key)
    for momento in proximos_disparos(agenda, agora, n):
        logger.info("  - %s", _fmt(momento))


def executar_uma_coleta(coleta: Callable[[], int], lock: LockColeta, parar=None, lojas: str = "") -> int | None:
    """Roda a coleta sob o lock. Retorna o codigo, ou None se o lock estava ocupado ou houve excecao.

    Falha ao adquirir o lock (ex.: banco fora do ar) e logada e o disparo e pulado: o agendador
    segue para o proximo, sem retry.
    """
    try:
        obtido = lock.adquirir()
    except Exception:  # noqa: BLE001 - banco indisponivel nunca derruba o agendador
        logger.exception("Nao foi possivel adquirir o lock (banco indisponivel?); disparo pulado, seguindo para o proximo.")
        return None
    if not obtido:
        logger.warning(
            "Outra coleta da loja %s esta em andamento (lock ocupado); esta execucao foi pulada.", lojas or "(todas)"
        )
        return None
    try:
        codigo = coleta()
        if codigo:
            logger.warning("Coleta terminou com codigo %s (alguma loja/categoria falhou).", codigo)
        elif parar is not None and parar.is_set():
            logger.info("Coleta interrompida por parada solicitada (restantes puladas).")
        else:
            logger.info("Coleta concluida com sucesso.")
        return codigo
    except Exception:  # noqa: BLE001 - a coleta nunca derruba o agendador
        logger.exception("Coleta falhou com excecao; o agendador segue para o proximo disparo.")
        return None
    finally:
        lock.liberar()


def executar_loop(
    agenda: Agenda,
    coleta: Callable[[], int],
    lock: LockColeta,
    relogio: Callable[[], datetime],
    esperar: Callable[[float], bool],
    parar,
    guarda: Callable[[], object] | None = None,
    lojas: str = "",
) -> None:
    """Executa ate 'parar' ser acionado.

    esperar(segundos) -> True se o pedido de parada chegou durante a espera.
    guarda() e chamada antes de cada coleta (SystemExit propaga: configuracao insegura e fatal).
    """
    logar_agenda(agenda, relogio())
    while not parar.is_set():
        previsto = proximo_disparo(agenda, relogio())
        logger.info("Aguardando proxima coleta: %s", _fmt(previsto))
        while True:
            restante = (previsto - relogio()).total_seconds()
            if restante <= 0:
                break
            if esperar(min(restante, FATIA_ESPERA_S)):
                logger.info("Parada solicitada; encerrando.")
                return
        if parar.is_set():
            return

        atraso = relogio() - previsto
        if atraso > timedelta(minutes=agenda.tolerancia_min):
            logger.warning(
                "Disparo de %s perdido (atraso de %d min > tolerancia de %d min); pulando sem recuperar.",
                _fmt(previsto), int(atraso.total_seconds() // 60), agenda.tolerancia_min,
            )
            continue

        if guarda is not None:
            guarda()
        logger.info("Iniciando coleta (previsto %s).", _fmt(previsto))
        executar_uma_coleta(coleta, lock, parar, lojas)
        for pulado in disparos_pulados(agenda, previsto, relogio()):
            logger.warning(
                "Horario %s pulado: coleta anterior ainda em andamento (sem recuperacao).", _fmt(pulado)
            )
        logar_agenda(agenda, relogio(), 1)
