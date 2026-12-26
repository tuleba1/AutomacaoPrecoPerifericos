"""Calculo puro de agenda (sem I/O): dias do mes + horarios do dia em um fuso.

Variaveis: DIAS ou COLETA_DIAS (ex.: 1,10,20,ultimo; vazio/todos/* = todos os dias),
HORA ou COLETA_HORARIOS (ex.: 06:00|18:00 ou 06:00,18:00; o alias vence), COLETA_TZ (padrao America/Sao_Paulo), COLETA_TOLERANCIA_MIN (padrao 15).

Regras:
- Dia maior que o ultimo do mes (29/30/31 em mes curto) vira o ultimo dia, uma unica vez
  (se colidir com outro dia configurado, dispara uma vez so). "ultimo" = ultimo dia do mes.
- O proximo disparo e sempre estritamente posterior a "agora" (nunca ha fila de disparos perdidos).
- Hora inexistente (inicio do horario de verao) avanca para a hora valida; hora repetida
  (fim do horario de verao) dispara so na primeira ocorrencia.
"""

from __future__ import annotations

import calendar
import logging
import re
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

logger = logging.getLogger("coletor")

ULTIMO = -1  # marcador interno de "ultimo dia do mes"
TZ_PADRAO = "America/Sao_Paulo"
TOLERANCIA_PADRAO_MIN = 15
MESES_DE_BUSCA = 14
TOLERANCIA_MAX_MIN = 1440  # 24 h

_RGX_DIA = re.compile(r"[0-9]{1,2}")
_RGX_HORARIO = re.compile(r"([0-9]{1,2}):([0-9]{2})")
_SEPARADOR = re.compile(r"\s*[,|]\s*")
TODOS_OS_DIAS = ("todos", "*")


class AgendaInvalida(ValueError):
    """Configuracao de agenda invalida (mensagem cita a variavel e o valor)."""


@dataclass(frozen=True)
class Agenda:
    dias: tuple[int, ...]  # vazio = todos os dias do mes
    horarios: tuple[time, ...]
    tz: ZoneInfo
    tolerancia_min: int = TOLERANCIA_PADRAO_MIN


def parse_dias(texto: str | None, variavel: str = "COLETA_DIAS") -> list[int]:
    """'1, 10,ultimo' -> [1, 10, ULTIMO]. Ordena (ultimo no fim) e deduplica."""
    if texto is None or not texto.strip():
        raise AgendaInvalida(f"{variavel} vazio: informe dias do mes, ex.: 1,10,20 (valor: {texto!r})")
    dias: set[int] = set()
    for parte in _SEPARADOR.split(texto.strip()):
        item = parte.strip().lower()
        if item in ("ultimo", "último"):
            dias.add(ULTIMO)
        elif _RGX_DIA.fullmatch(item) and 1 <= int(item) <= 31:
            dias.add(int(item))
        else:
            raise AgendaInvalida(
                f"{variavel} invalido: '{parte.strip()}' nao e um dia de 1 a 31 nem 'ultimo' (valor: {texto!r})"
            )
    return sorted(dias, key=lambda d: 99 if d == ULTIMO else d)


def parse_horarios(texto: str | None, variavel: str = "COLETA_HORARIOS") -> list[time]:
    """'06:00, 18:30' -> [time(6,0), time(18,30)]. Ordena e deduplica."""
    if texto is None or not texto.strip():
        raise AgendaInvalida(f"{variavel} vazio: informe horarios HH:MM, ex.: 06:00,18:00 (valor: {texto!r})")
    horarios: set[time] = set()
    for parte in _SEPARADOR.split(texto.strip()):
        item = parte.strip()
        m = _RGX_HORARIO.fullmatch(item)
        if not m or int(m.group(1)) > 23 or int(m.group(2)) > 59:
            raise AgendaInvalida(
                f"{variavel} invalido: '{item}' nao e um horario HH:MM entre 00:00 e 23:59 (valor: {texto!r})"
            )
        horarios.add(time(int(m.group(1)), int(m.group(2))))
    return sorted(horarios)


def _alias_ou_canonica(env: Mapping[str, str], alias: str, canonica: str, bruto_alias, bruto_canonica):
    """Devolve (nome, valor): o alias vence a canonica (loga INFO se ambos existem e diferem)."""
    if bruto_alias is not None and bruto_alias.strip():
        if bruto_canonica is not None and bruto_canonica.strip() and bruto_canonica.strip() != bruto_alias.strip():
            logger.info("%s=%r vence %s=%r.", alias, bruto_alias, canonica, bruto_canonica)
        return alias, bruto_alias
    return canonica, bruto_canonica


def carregar_agenda(env: Mapping[str, str]) -> Agenda:
    """Monta a Agenda a partir das variaveis de ambiente; AgendaInvalida se algo estiver errado."""
    nome_dias, bruto_dias = _alias_ou_canonica(env, "DIAS", "COLETA_DIAS", env.get("DIAS"), env.get("COLETA_DIAS"))
    if bruto_dias is None or not bruto_dias.strip() or bruto_dias.strip().lower() in TODOS_OS_DIAS:
        dias: list[int] = []  # vazio = todos os dias
    else:
        dias = parse_dias(bruto_dias, nome_dias)
    nome_hora, bruto_hora = _alias_ou_canonica(
        env, "HORA", "COLETA_HORARIOS", env.get("HORA"), env.get("COLETA_HORARIOS")
    )
    horarios = parse_horarios(bruto_hora, nome_hora)

    nome_tz = (env.get("COLETA_TZ") or "").strip() or TZ_PADRAO
    try:
        tz = ZoneInfo(nome_tz)
    except (ZoneInfoNotFoundError, ValueError, OSError) as erro:
        raise AgendaInvalida(f"COLETA_TZ invalido: '{nome_tz}' nao e um fuso IANA conhecido") from erro

    bruto = (env.get("COLETA_TOLERANCIA_MIN") or "").strip()
    if not bruto:
        tolerancia = TOLERANCIA_PADRAO_MIN
    elif bruto.isascii() and bruto.isdigit():
        tolerancia = int(bruto) if len(bruto) <= 6 else TOLERANCIA_MAX_MIN + 1
        if tolerancia > TOLERANCIA_MAX_MIN:
            raise AgendaInvalida(
                f"COLETA_TOLERANCIA_MIN invalido: '{bruto}' (use de 0 a {TOLERANCIA_MAX_MIN} minutos)"
            )
    else:
        raise AgendaInvalida(f"COLETA_TOLERANCIA_MIN invalido: '{bruto}' (use minutos inteiros >= 0)")
    return Agenda(tuple(dias), tuple(horarios), tz, tolerancia)


def dia_efetivo(ano: int, mes: int, dia: int) -> int:
    """Dia real do mes: 'ultimo' ou dia acima do tamanho do mes viram o ultimo dia."""
    ultimo = calendar.monthrange(ano, mes)[1]
    return ultimo if dia == ULTIMO else min(dia, ultimo)


def _instante(tz: ZoneInfo, ano: int, mes: int, dia: int, hora: time) -> datetime:
    """Datetime local valido; hora inexistente (DST) avanca para a hora seguinte valida."""
    ingenuo = datetime(ano, mes, dia, hora.hour, hora.minute)
    local = ingenuo.replace(tzinfo=tz, fold=0)
    normal = local.astimezone(timezone.utc).astimezone(tz)
    if normal.replace(tzinfo=None) != ingenuo:  # caiu em lacuna: usa o instante normalizado
        return normal
    return local


def _candidatos_do_mes(agenda: Agenda, ano: int, mes: int) -> list[datetime]:
    ultimo = calendar.monthrange(ano, mes)[1]
    dias = sorted({dia_efetivo(ano, mes, d) for d in agenda.dias}) if agenda.dias else list(range(1, ultimo + 1))
    unicos = {}
    for dia in dias:
        for hora in agenda.horarios:
            instante = _instante(agenda.tz, ano, mes, dia, hora)
            unicos[instante.astimezone(timezone.utc)] = instante
    return [unicos[k] for k in sorted(unicos)]


def proximo_disparo(agenda: Agenda, agora: datetime) -> datetime:
    """Primeiro disparo estritamente posterior a 'agora' (datetime com fuso), no fuso da agenda."""
    if agora.tzinfo is None or agora.utcoffset() is None:
        raise ValueError("'agora' precisa ter fuso (tz-aware)")
    local = agora.astimezone(agenda.tz)
    ano, mes = local.year, local.month
    for _ in range(MESES_DE_BUSCA):
        for candidato in _candidatos_do_mes(agenda, ano, mes):
            if candidato > agora:
                return candidato
        mes += 1
        if mes > 12:
            ano, mes = ano + 1, 1
    raise AgendaInvalida("nao foi possivel calcular o proximo disparo dentro de 13 meses")


def proximos_disparos(agenda: Agenda, agora: datetime, n: int = 5) -> list[datetime]:
    """Os proximos n disparos (cada um estritamente apos o anterior)."""
    saida: list[datetime] = []
    ref = agora
    for _ in range(n):
        ref = proximo_disparo(agenda, ref)
        saida.append(ref)
    return saida


def disparos_pulados(agenda: Agenda, apos: datetime, ate: datetime, limite: int = 50) -> list[datetime]:
    """Disparos estritamente apos 'apos' e ate 'ate' (inclusive): os que uma coleta longa fez passar."""
    saida: list[datetime] = []
    ref = apos
    while len(saida) < limite:
        ref = proximo_disparo(agenda, ref)
        if ref > ate:
            break
        saida.append(ref)
    return saida


def atraso_dentro_da_tolerancia(agenda: Agenda, previsto: datetime, agora: datetime) -> bool:
    """True se 'agora' ainda esta dentro da tolerancia apos o disparo previsto."""
    return agora - previsto <= timedelta(minutes=agenda.tolerancia_min)
