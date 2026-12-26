"""QA complementar do pacote Docker/PROD: bordas de agenda, agendador, guardas, preparacao, Docker estatico e API.

Sem rede, sem banco real, sem sleep real (relogio falso). Todo loop tem orcamento de iteracoes:
se algo nao terminar, o teste falha em vez de ficar preso.
"""

import contextlib
import io
import json
import logging
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import unittest
from datetime import datetime, time, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch
from zoneinfo import ZoneInfo

RAIZ = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RAIZ / "tools"))

import guarda_ambiente  # noqa: E402
import executar_todas_lojas as etl  # noqa: E402
import inserir_sites  # noqa: E402
import inserir_tipos_produto  # noqa: E402
import migrar_historico_precos  # noqa: E402
import migrar_tipos_produto_categoria  # noqa: E402
import preparar_banco  # noqa: E402
from coletor import __main__ as cli  # noqa: E402
from coletor import agendador  # noqa: E402
from coletor.agenda import (  # noqa: E402
    Agenda,
    AgendaInvalida,
    carregar_agenda,
    parse_dias,
    parse_horarios,
    proximo_disparo,
    proximos_disparos,
)
from config.ambiente import AmbienteInvalido, ambiente_atual, validar_alvo  # noqa: E402

SP = ZoneInfo("America/Sao_Paulo")
SENHA = "S3nh@-Ultra-Secreta-123"
SCRIPTS = (preparar_banco, inserir_sites, inserir_tipos_produto,
           migrar_historico_precos, migrar_tipos_produto_categoria)
PROD_ENV = {"APP_ENV": "prod", "APP_CONTEXTO": "docker", "PROD_DB_NAME": "pcprice_prod", "PROD_DB_HOST": "db.interno"}
ENV_CHAVES = ("APP_ENV", "PROD_DB_NAME", "PROD_DB_HOST", "APP_CONTEXTO")


def ag(dias, horarios, tolerancia=15, tz=SP):
    return Agenda(tuple(parse_dias(dias)), tuple(parse_horarios(horarios)), tz, tolerancia)


def em(*args):
    return datetime(*args, tzinfo=SP)


def engine_com_senha(banco, host="db.interno"):
    """Engine falso cuja url e um URL real do SQLAlchemy contendo senha (sem conectar)."""
    from sqlalchemy.engine import make_url

    url = make_url(f"postgresql+psycopg2://app:{SENHA}@{host or 'x'}/{banco or 'x'}").set(database=banco, host=host)
    return SimpleNamespace(url=url)


@contextlib.contextmanager
def ambiente(env):
    """os.environ sem APP_ENV/PROD_*/APP_CONTEXTO herdados, com 'env' aplicado."""
    limpo = {k: v for k, v in os.environ.items() if k not in ENV_CHAVES}
    limpo.update(env)
    with patch.dict(os.environ, limpo, clear=True):
        yield


# --------------------------------------------------------------------------------- agenda
class AgendaBordasTests(unittest.TestCase):
    def test_virada_de_ano_31_12_23h59_com_horario_00h00(self):
        for dias in ("1", "1,ultimo", "ultimo,1,15"):
            with self.subTest(dias):
                self.assertEqual(proximo_disparo(ag(dias, "00:00"), em(2026, 12, 31, 23, 59)), em(2027, 1, 1, 0, 0))

    def test_virada_de_ano_em_utc_devolve_no_fuso_da_agenda(self):
        agora = datetime(2027, 1, 1, 2, 59, tzinfo=timezone.utc)  # = 31/12 23:59 em Sao Paulo (UTC-3)
        r = proximo_disparo(ag("1", "00:00"), agora)
        self.assertEqual(r, em(2027, 1, 1, 0, 0))
        self.assertEqual(r.utcoffset(), timedelta(hours=-3))

    def test_disparo_exatamente_agora_nao_repete(self):
        self.assertEqual(proximo_disparo(ag("ultimo", "00:00"), em(2026, 12, 31, 0, 0)), em(2027, 1, 31, 0, 0))

    def test_ultimo_e_31_no_mesmo_mes_disparam_uma_vez(self):
        a = ag("ultimo,31", "06:00")
        r = proximos_disparos(a, em(2026, 1, 1), 4)
        self.assertEqual(r, [em(2026, 1, 31, 6), em(2026, 2, 28, 6), em(2026, 3, 31, 6), em(2026, 4, 30, 6)])
        self.assertEqual(len(set(r)), len(r))

    def test_ultimo_30_31_em_mes_de_30_dias_dispara_uma_vez(self):
        r = proximos_disparos(ag("ultimo,30,31", "06:00,18:00"), em(2026, 4, 1), 3)
        self.assertEqual(r, [em(2026, 4, 30, 6), em(2026, 4, 30, 18), em(2026, 5, 30, 6)])

    def test_fevereiro_bissexto_2028_com_29_30_31(self):
        r = proximos_disparos(ag("29,30,31", "06:00"), em(2028, 2, 1), 5)
        self.assertEqual(r, [em(2028, 2, 29, 6), em(2028, 3, 29, 6), em(2028, 3, 30, 6), em(2028, 3, 31, 6),
                             em(2028, 4, 29, 6)])

    def test_fevereiro_nao_bissexto_e_seculo_nao_bissexto(self):
        self.assertEqual(proximo_disparo(ag("29,30,31", "06:00"), em(2027, 2, 1)), em(2027, 2, 28, 6))
        self.assertEqual(proximo_disparo(ag("ultimo", "06:00"), em(2100, 2, 1)), em(2100, 2, 28, 6))
        self.assertEqual(proximo_disparo(ag("ultimo", "06:00"), em(2028, 2, 1)), em(2028, 2, 29, 6))

    def test_so_ultimo_acompanha_o_tamanho_de_cada_mes(self):
        r = proximos_disparos(ag("ultimo", "12:00"), em(2026, 1, 1), 12)
        self.assertEqual([d.day for d in r], [31, 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31])
        self.assertEqual([d.month for d in r], list(range(1, 13)))

    def test_horarios_00h00_e_23h59(self):
        a = ag("10", "23:59,00:00")
        self.assertEqual(proximo_disparo(a, em(2026, 5, 10, 0, 0)), em(2026, 5, 10, 23, 59))
        self.assertEqual(proximo_disparo(a, em(2026, 5, 10, 23, 59)), em(2026, 6, 10, 0, 0))
        self.assertEqual(proximo_disparo(a, em(2026, 5, 10, 23, 59, 30)), em(2026, 6, 10, 0, 0))
        self.assertEqual(proximo_disparo(a, em(2026, 5, 9, 23, 59, 59)), em(2026, 5, 10, 0, 0))

    def test_espacos_tabs_e_quebras_de_linha(self):
        self.assertEqual(parse_dias("\t1 ,\t10\t"), [1, 10])
        self.assertEqual(parse_dias("1,\n10"), [1, 10])
        self.assertEqual(parse_horarios(" 06:00\t,\t18:00 \n"), [time(6), time(18)])
        for ruim in ("1 0", "0 6:00"):
            with self.subTest(ruim), self.assertRaises(AgendaInvalida):
                parse_dias(ruim) if ":" not in ruim else parse_horarios(ruim)
        for so_branco in ("\t", " \t\n"):
            with self.assertRaises(AgendaInvalida):
                parse_dias(so_branco)
            with self.assertRaises(AgendaInvalida):
                parse_horarios(so_branco)

    def test_ultimo_em_maiusculas_e_acentuado(self):
        for texto in ("ULTIMO", "Ultimo", "uLtImO", "ÚLTIMO", "Último", " ultimo "):
            with self.subTest(texto):
                self.assertEqual(parse_dias(texto), [-1])
        with self.assertRaises(AgendaInvalida):
            parse_dias("penultimo")

    def test_tolerancia_invalida_erro_claro(self):
        base = {"COLETA_DIAS": "1", "COLETA_HORARIOS": "06:00"}
        for valor in ("-5", "abc", "1.5", "5min", " -1 ", "٣", "+5", "1e2"):
            with self.subTest(valor), self.assertRaises(AgendaInvalida) as cm:
                carregar_agenda({**base, "COLETA_TOLERANCIA_MIN": valor})
            self.assertIn("COLETA_TOLERANCIA_MIN", str(cm.exception))
            self.assertIn(valor.strip(), str(cm.exception))

    def test_tolerancia_validas_e_padrao(self):
        base = {"COLETA_DIAS": "1", "COLETA_HORARIOS": "06:00"}
        self.assertEqual(carregar_agenda({**base, "COLETA_TOLERANCIA_MIN": "0"}).tolerancia_min, 0)
        self.assertEqual(carregar_agenda({**base, "COLETA_TOLERANCIA_MIN": " 30 "}).tolerancia_min, 30)
        self.assertEqual(carregar_agenda({**base, "COLETA_TOLERANCIA_MIN": ""}).tolerancia_min, 15)
        self.assertEqual(carregar_agenda(base).tolerancia_min, 15)

    def test_tolerancia_absurda_deve_falhar_no_boot_e_nao_no_primeiro_disparo(self):
        """BUG (baixa): COLETA_TOLERANCIA_MIN=99999999999999999 passa em carregar_agenda e so estoura
        OverflowError em timedelta(minutes=...) dentro de coletor/agendador.py:79 (no 1o disparo, nao no boot)."""
        env = {"COLETA_DIAS": "1", "COLETA_HORARIOS": "06:00", "COLETA_TOLERANCIA_MIN": "99999999999999999"}
        try:
            a = carregar_agenda(env)
        except AgendaInvalida:
            return  # comportamento desejado: fail-fast
        try:
            timedelta(minutes=a.tolerancia_min)
        except OverflowError:
            self.fail("carregar_agenda aceitou tolerancia que causa OverflowError no loop (coletor/agenda.py:92-93)")

    def test_tz_vazio_ou_ausente_usa_padrao_e_invalido_falha(self):
        base = {"COLETA_DIAS": "1", "COLETA_HORARIOS": "06:00"}
        for tz in (None, "", "   ", "\t"):
            with self.subTest(repr(tz)):
                env = dict(base) if tz is None else {**base, "COLETA_TZ": tz}
                self.assertEqual(carregar_agenda(env).tz.key, "America/Sao_Paulo")
        self.assertEqual(carregar_agenda({**base, "COLETA_TZ": " UTC "}).tz.key, "UTC")
        for tz in ("Mars/Phobos", "../etc", "America/Sao_Paulo\x00"):
            with self.subTest(tz), self.assertRaises(AgendaInvalida) as cm:
                carregar_agenda({**base, "COLETA_TZ": tz})
            self.assertIn("COLETA_TZ", str(cm.exception))

    def test_agora_naive_e_recusado(self):
        with self.assertRaises(ValueError):
            proximo_disparo(ag("1", "06:00"), datetime(2026, 1, 1))


# ------------------------------------------------------------------------------- agendador
class Relogio:
    def __init__(self, inicio):
        self.agora = inicio

    def __call__(self):
        return self.agora


class Parada:
    def __init__(self):
        self._set = False

    def set(self):
        self._set = True

    def is_set(self):
        return self._set


class LockSeq:
    """Lock cujo adquirir() segue uma sequencia de respostas (a ultima se repete)."""

    def __init__(self, *respostas):
        self.respostas = list(respostas) or [True]
        self.eventos = []

    def adquirir(self):
        self.eventos.append("adquirir")
        return self.respostas.pop(0) if len(self.respostas) > 1 else self.respostas[0]

    def liberar(self):
        self.eventos.append("liberar")


class Orcamento(AssertionError):
    pass


def rodar_loop(agenda, coleta, inicio, quando_parar, lock=None, avanco=None, guarda=None, orcamento=500):
    """Roda o loop com relogio falso. 'esperar' avanca o relogio pelos segundos pedidos (ou usa 'avanco');
    para quando quando_parar(relogio) for verdadeiro; falha se exceder o orcamento (anti-loop infinito)."""
    relogio = Relogio(inicio)
    parar = Parada()
    lock = lock or LockSeq(True)
    chamadas = []
    n = {"esperas": 0}

    def esperar(seg):
        n["esperas"] += 1
        if n["esperas"] > orcamento:
            raise Orcamento("loop nao terminou dentro do orcamento de esperas")
        if quando_parar(relogio):
            parar.set()
            return True
        if avanco:
            avanco(relogio, seg)
        else:
            relogio.agora += timedelta(seconds=seg)
        return False

    def coleta_env():
        chamadas.append(relogio())
        return coleta(relogio, parar)

    with patch.object(agendador.logger, "disabled", False):
        with _captura_logs() as logs:
            agendador.executar_loop(agenda, coleta_env, lock, relogio, esperar, parar, guarda)
    return chamadas, logs, lock


class _captura_logs:
    def __enter__(self):
        self.lista = []
        self.h = logging.Handler()
        self.h.emit = lambda r: self.lista.append(
            (r.levelname, r.getMessage() + ("\n" + logging.Formatter().formatException(r.exc_info) if r.exc_info else ""))
        )
        logging.getLogger("coletor").addHandler(self.h)
        self._nivel = logging.getLogger("coletor").level
        logging.getLogger("coletor").setLevel(logging.DEBUG)
        return self.lista

    def __exit__(self, *a):
        logging.getLogger("coletor").removeHandler(self.h)
        logging.getLogger("coletor").setLevel(self._nivel)


def pular_para(delta):
    """avanco: no primeiro 'esperar' salta o relogio para (proximo disparo + delta)."""
    estado = {"feito": False}

    def _avanco(relogio, seg):
        if estado["feito"]:
            relogio.agora += timedelta(seconds=seg)
            return
        estado["feito"] = True
        relogio.agora = em(2026, 5, 10, 6, 0) + delta

    return _avanco


class AgendadorBordasTests(unittest.TestCase):
    INICIO = em(2026, 5, 10, 5, 59)

    def _atrasado(self, atraso, tolerancia=15):
        parou = lambda r: r.agora > em(2026, 5, 10, 7, 0)  # noqa: E731 - nao deve coletar de novo no dia 10
        chamadas, logs, _ = rodar_loop(
            ag("10", "06:00", tolerancia), lambda r, p: p.set() or 0, self.INICIO, parou, avanco=pular_para(atraso)
        )
        return chamadas, logs

    def test_atraso_exatamente_na_tolerancia_ainda_coleta(self):
        chamadas, _ = self._atrasado(timedelta(minutes=15))
        self.assertEqual(chamadas, [em(2026, 5, 10, 6, 15)])

    def test_atraso_um_segundo_alem_da_tolerancia_pula_e_loga(self):
        chamadas, logs = self._atrasado(timedelta(minutes=15, seconds=1))
        self.assertEqual(chamadas, [])
        self.assertTrue(any(n == "WARNING" and "perdido" in m for n, m in logs), logs)

    def test_tolerancia_zero(self):
        self.assertEqual(self._atrasado(timedelta(0), 0)[0], [em(2026, 5, 10, 6, 0)])
        self.assertEqual(self._atrasado(timedelta(seconds=1), 0)[0], [])

    def test_coleta_longa_pula_horarios_intermediarios_sem_fila(self):
        def coleta(relogio, parar):
            relogio.agora += timedelta(minutes=12)  # passa por 06:05 e 06:10
            return 0

        parou = lambda r: r.agora >= em(2026, 5, 10, 6, 30)  # noqa: E731
        chamadas, logs, lock = rodar_loop(ag("10", "06:00,06:05,06:10,18:00"), coleta, self.INICIO, parou)
        self.assertEqual(chamadas, [em(2026, 5, 10, 6, 0)])  # nenhuma coleta extra "em fila"
        self.assertEqual(lock.eventos, ["adquirir", "liberar"])
        aguardando = [m for n, m in logs if m.startswith("Aguardando")]
        self.assertTrue(aguardando[-1].endswith("") and "18:00:00" in aguardando[-1], aguardando)
        self.assertFalse(any("06:05" in m or "06:10" in m for m in aguardando[1:]), aguardando)

    def test_horario_pulado_por_coleta_longa_deve_ser_logado(self):
        """BUG (baixa, documentado): ao terminar uma coleta que cruzou horarios, o agendador nao registra
        que 06:05/06:10 foram pulados (coletor/agendador.py:89-90 so loga o proximo). Esperado: aviso."""
        def coleta(relogio, parar):
            relogio.agora += timedelta(minutes=12)
            return 0

        parou = lambda r: r.agora >= em(2026, 5, 10, 6, 30)  # noqa: E731
        _, logs, _ = rodar_loop(ag("10", "06:00,06:05,06:10,18:00"), coleta, self.INICIO, parou)
        pos = [m for n, m in logs if n == "WARNING" and ("06:05" in m or "pulad" in m.lower())]
        self.assertTrue(pos, "nenhum aviso sobre horarios pulados")

    def test_lock_ocupado_pula_sem_coleta_e_segue_para_o_proximo_horario(self):
        lock = LockSeq(False, True)
        parou = lambda r: r.agora >= em(2026, 5, 10, 7, 0)  # noqa: E731
        chamadas, logs, _ = rodar_loop(ag("10", "06:00,06:05"), lambda r, p: 0, self.INICIO, parou, lock=lock)
        self.assertEqual(chamadas, [em(2026, 5, 10, 6, 5)])  # so a 2a tentativa coletou
        self.assertEqual(lock.eventos, ["adquirir", "adquirir", "liberar"])  # nao libera o que nao obteve
        self.assertTrue(any("lock ocupado" in m for _, m in logs))

    def test_codigo_1_nao_derruba_o_loop_e_proximo_horario_roda(self):
        resultados = iter([1, 0])
        parou = lambda r: r.agora >= em(2026, 5, 10, 7, 0)  # noqa: E731
        chamadas, logs, lock = rodar_loop(ag("10", "06:00,06:05"), lambda r, p: next(resultados), self.INICIO, parou)
        self.assertEqual(chamadas, [em(2026, 5, 10, 6, 0), em(2026, 5, 10, 6, 5)])
        self.assertEqual(lock.eventos, ["adquirir", "liberar"] * 2)
        self.assertTrue(any(n == "WARNING" and "codigo 1" in m for n, m in logs))

    def test_excecao_na_primeira_coleta_nao_impede_a_segunda(self):
        def coleta(relogio, parar):
            if len(chamadas_ref) == 1:
                raise RuntimeError("falha da loja")
            return 0

        chamadas_ref = []
        parou = lambda r: r.agora >= em(2026, 5, 10, 7, 0)  # noqa: E731
        orig = coleta

        def com_registro(r, p):
            chamadas_ref.append(1)
            return orig(r, p)

        chamadas, logs, lock = rodar_loop(ag("10", "06:00,06:05"), com_registro, self.INICIO, parou)
        self.assertEqual(len(chamadas), 2)
        self.assertEqual(lock.eventos, ["adquirir", "liberar"] * 2)
        self.assertTrue(any(n == "ERROR" and "falha da loja" in m for n, m in logs))

    def test_parada_pedida_no_meio_da_espera_encerra_sem_coletar(self):
        coleta = MagicMock(return_value=0)
        parou = lambda r: r.agora >= em(2026, 5, 10, 5, 59, 30)  # noqa: E731
        chamadas, logs, lock = rodar_loop(ag("10", "06:00"), lambda r, p: coleta(), self.INICIO, parou)
        coleta.assert_not_called()
        self.assertEqual(lock.eventos, [])
        self.assertTrue(any("Parada solicitada" in m for _, m in logs))

    def test_parada_ocorre_entre_o_fim_da_espera_e_a_coleta(self):
        """parar.set() chega exatamente quando a espera termina: nao coleta."""
        parar = Parada()
        relogio = Relogio(em(2026, 5, 10, 5, 59, 50))

        def esperar(seg):
            relogio.agora += timedelta(seconds=seg)
            parar.set()
            return False  # espera completou, mas o pedido de parada ja esta marcado

        coleta = MagicMock(return_value=0)
        with _captura_logs():
            agendador.executar_loop(ag("10", "06:00"), coleta, LockSeq(True), relogio, esperar, parar)
        coleta.assert_not_called()

    def test_lock_sempre_liberado_mesmo_com_excecao_ou_saida_forcada(self):
        for erro in (RuntimeError("x"), OSError("y"), SystemExit(3), KeyboardInterrupt()):
            with self.subTest(type(erro).__name__):
                lock = LockSeq(True)

                def coleta(erro=erro):
                    raise erro

                with _captura_logs():
                    if isinstance(erro, Exception):
                        self.assertIsNone(agendador.executar_uma_coleta(coleta, lock))
                    else:
                        with self.assertRaises(type(erro)):
                            agendador.executar_uma_coleta(coleta, lock)
                self.assertEqual(lock.eventos, ["adquirir", "liberar"])

    def test_lock_ocupado_nao_chama_coleta_nem_libera(self):
        lock, coleta = LockSeq(False), MagicMock()
        with _captura_logs():
            self.assertIsNone(agendador.executar_uma_coleta(coleta, lock))
        coleta.assert_not_called()
        self.assertEqual(lock.eventos, ["adquirir"])

    def test_orcamento_protege_contra_loop_infinito(self):
        """Salvaguarda do proprio teste: se ninguem pedir parada, o helper falha em vez de travar."""
        with self.assertRaises(Orcamento):
            rodar_loop(ag("10", "06:00"), lambda r, p: 0, self.INICIO, lambda r: False, orcamento=20)


class SigtermTests(unittest.TestCase):
    def test_sigterm_e_sigint_durante_a_espera_encerram_o_coletor_com_zero(self):
        class RelogioFixo(datetime):
            @classmethod
            def now(cls, tz=None):
                return datetime(2026, 5, 9, 12, 0, tzinfo=tz)

        handlers = {}
        coleta = MagicMock(return_value=0)
        guarda = MagicMock()
        resultado = {}
        env = {"SITE": "kabum", "COLETA_DIAS": "10", "COLETA_HORARIOS": "06:00"}

        def alvo():
            try:
                resultado["codigo"] = cli.executar_agendado(env)
            except BaseException as erro:  # noqa: BLE001
                resultado["erro"] = erro

        with patch.object(cli, "datetime", RelogioFixo), \
             patch.object(cli.signal, "signal", side_effect=lambda s, h: handlers.__setitem__(s, h)), \
             patch.object(cli, "_preparar_coleta", return_value=(coleta, LockSeq(True), guarda)), \
             _captura_logs() as logs:
            fio = threading.Thread(target=alvo, daemon=True)  # daemon: nunca trava o interpretador
            fio.start()
            for _ in range(200):  # ate 10 s esperando os handlers serem registrados
                if cli.signal.SIGTERM in handlers:
                    break
                threading.Event().wait(0.05)
            self.assertIn(cli.signal.SIGTERM, handlers)
            self.assertIn(cli.signal.SIGINT, handlers)
            self.assertTrue(fio.is_alive())  # esta esperando o disparo de amanha
            handlers[cli.signal.SIGTERM](cli.signal.SIGTERM, None)
            fio.join(10)
        self.assertFalse(fio.is_alive(), "o coletor nao encerrou apos SIGTERM")
        self.assertEqual(resultado, {"codigo": 0})
        coleta.assert_not_called()
        guarda.assert_not_called()
        self.assertTrue(any("Sinal" in m for _, m in logs))


class CliBordasTests(unittest.TestCase):
    ENV = {"SITE": "kabum", "COLETA_DIAS": "1", "COLETA_HORARIOS": "06:00"}

    def rodar(self, argv, env):
        saida, erro = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(saida), contextlib.redirect_stderr(erro):
            codigo = cli.main(argv, env)
        return codigo, saida.getvalue(), erro.getvalue()

    def test_prod_sem_docker_recusa_agendado_e_agora_com_codigo_2_sem_tocar_no_banco(self):
        variantes = [
            {"APP_ENV": "prod"},
            {"APP_ENV": " PROD "},
            {"APP_ENV": "prod", "APP_CONTEXTO": ""},
            {"APP_ENV": "prod", "APP_CONTEXTO": "podman"},
            {"APP_ENV": "prod", "APP_CONTEXTO": "dockerx"},
            {"APP_ENV": "prod", "APP_CONTEXTO": "false"},
        ]
        for argv in ([], ["--agora"], ["--agora", "--lojas", "kabum"]):
            for extra in variantes:
                with self.subTest(argv=argv, env=extra), \
                     patch.object(cli, "_preparar_coleta", side_effect=AssertionError("tocou na coleta")) as prep, \
                     patch.object(cli, "LockAdvisoryPostgres", side_effect=AssertionError("tocou no lock")):
                    codigo, _, erro = self.rodar(argv, {**self.ENV, **extra})
                self.assertEqual(codigo, cli.CODIGO_CONFIG)
                self.assertIn("APP_CONTEXTO=docker", erro)
                prep.assert_not_called()

    def test_prod_com_contexto_docker_em_qualquer_caixa_prossegue(self):
        for contexto in ("docker", "DOCKER", " Docker "):
            with self.subTest(contexto):
                lock = LockSeq(True)
                with patch.object(cli, "_preparar_coleta", return_value=(lambda: 0, lock, MagicMock())):
                    codigo, _, _ = self.rodar(["--agora"], {**self.ENV, "APP_ENV": "prod", "APP_CONTEXTO": contexto})
                self.assertEqual(codigo, 0)

    def test_mostrar_agenda_em_prod_sem_docker_e_somente_leitura_e_permitido(self):
        """Comportamento documentado: --mostrar-agenda nao passa por _travas_de_ambiente (nao toca no banco)."""
        with patch.object(cli, "_preparar_coleta", side_effect=AssertionError):
            codigo, saida, _ = self.rodar(["--mostrar-agenda"], {**self.ENV, "APP_ENV": "prod"})
        self.assertEqual(codigo, 0)
        self.assertIn("Proximas 5 coletas", saida)

    def test_agora_lock_ocupado_75_nao_chama_coleta_nem_libera(self):
        lock, coleta = LockSeq(False), MagicMock()
        with patch.object(cli, "_preparar_coleta", return_value=(coleta, lock, MagicMock())):
            codigo, _, _ = self.rodar(["--agora"], {})
        self.assertEqual(codigo, 75)
        coleta.assert_not_called()
        self.assertEqual(lock.eventos, ["adquirir"])

    def test_agora_excecao_na_coleta_propaga_mas_libera_o_lock(self):
        lock = LockSeq(True)
        with patch.object(cli, "_preparar_coleta", return_value=(MagicMock(side_effect=RuntimeError("boom")), lock, MagicMock())):
            with self.assertRaises(RuntimeError):
                self.rodar(["--agora"], {})
        self.assertEqual(lock.eventos, ["adquirir", "liberar"])

    def test_agora_loja_invalida_codigo_2(self):
        modulo = MagicMock(LOJAS=("pichau", "kabum", "terabyte"))
        lock = LockSeq(True)
        with patch.object(cli, "carregar_coleta", return_value=modulo), \
             patch("coletor.coleta.carregar_coleta", return_value=modulo), \
             patch("guarda_ambiente.exigir_alvo_coleta", return_value="pcprice_Dev"), \
             patch.object(cli, "LockAdvisoryPostgres", return_value=lock):
            codigo, _, erro = self.rodar(["--agora", "--lojas", "amazon"], {})
        self.assertEqual(codigo, 2)
        self.assertIn("--lojas", erro)
        self.assertEqual(lock.eventos, [])  # falha antes de adquirir o lock

    def test_max_paginas_invalido_e_agora_com_mostrar_agenda(self):
        for argv in (["--agora", "--max-paginas", "0"], ["--agora", "--mostrar-agenda"], ["--max-paginas", "x"]):
            with self.subTest(argv), self.assertRaises(SystemExit), contextlib.redirect_stderr(io.StringIO()):
                cli._argumentos(argv)


# ---------------------------------------------------------------------------------- guardas
class AmbienteComportamentoTests(unittest.TestCase):
    """Comportamento definido pelo codigo (config/ambiente.py): strip + lower; vazio/ausente = dev;
    somente-espacos = INVALIDO (falha fechada, diferente de string vazia)."""

    def test_normalizacao_de_app_env(self):
        for bruto, esperado in (("PROD", "prod"), (" prod ", "prod"), ("\tProd\n", "prod"), ("Dev", "dev"),
                                (" DEV ", "dev"), ("", "dev")):
            with self.subTest(repr(bruto)):
                self.assertEqual(ambiente_atual({"APP_ENV": bruto}), esperado)
        self.assertEqual(ambiente_atual({}), "dev")

    def test_somente_espacos_equivale_a_vazio_e_vira_dev(self):
        # consistente com "": apos strip, vazio => dev (nunca prod por acidente)
        for bruto in ("   ", "\t", ""):
            with self.subTest(repr(bruto)):
                self.assertEqual(ambiente_atual({"APP_ENV": bruto}), "dev")

    def test_valores_invalidos(self):
        for bruto in ("production", "prod1", "pro d", "staging", "prod,dev", "0", "true"):
            with self.subTest(bruto), self.assertRaises(AmbienteInvalido):
                ambiente_atual({"APP_ENV": bruto})

    def test_guarda_dev_nao_aceita_prod_com_prod_db_name_igual(self):
        with ambiente({"APP_ENV": "PROD", "PROD_DB_NAME": "PCPRICE_DEV"}), \
             patch.object(guarda_ambiente, "engine", engine_com_senha("pcprice_Dev")):
            with self.assertRaises(SystemExit):
                guarda_ambiente.exigir_alvo_coleta()

    def test_prod_case_insensitive_no_banco_e_host(self):
        env = {"APP_ENV": "PROD", "APP_CONTEXTO": "docker", "PROD_DB_NAME": "PcPrice_PROD", "PROD_DB_HOST": " DB.Interno "}
        with ambiente(env), patch.object(guarda_ambiente, "engine", engine_com_senha("pcprice_prod", "db.INTERNO")):
            self.assertEqual(guarda_ambiente.exigir_alvo_coleta(), "pcprice_prod")

    def test_host_divergente_ou_ausente_recusa(self):
        for host in ("outro.host", "db.interno.evil", "", None, "localhost"):
            with self.subTest(host), ambiente(PROD_ENV), \
                 patch.object(guarda_ambiente, "engine", engine_com_senha("pcprice_prod", host)):
                with self.assertRaises(SystemExit) as cm:
                    guarda_ambiente.exigir_alvo_coleta()
                self.assertIn("PROD_DB_HOST", str(cm.exception))

    def test_prod_banco_com_nome_do_dev_em_qualquer_caixa(self):
        for nome in ("pcprice_dev", "PCPRICE_DEV", "pcprice_Dev", " pcprice_dev "):
            with self.subTest(nome), self.assertRaises(AmbienteInvalido):
                validar_alvo("prod", nome, "db.interno", {**PROD_ENV, "PROD_DB_NAME": nome})

    def test_prod_banco_vazio_ou_none_recusa(self):
        for nome in ("", None, "   "):
            with self.subTest(repr(nome)), self.assertRaises(AmbienteInvalido):
                validar_alvo("prod", nome, "db.interno", PROD_ENV)


class SenhaNuncaApareceTests(unittest.TestCase):
    def _coletar(self, chamada):
        saida, erro = io.StringIO(), io.StringIO()
        texto_erro = ""
        with contextlib.redirect_stdout(saida), contextlib.redirect_stderr(erro):
            try:
                chamada()
            except SystemExit as e:
                texto_erro = str(e.code) + " " + str(e.__cause__ or "") + " " + repr(e)
        return saida.getvalue() + erro.getvalue() + texto_erro

    def test_mensagens_de_guarda_nao_contem_a_senha(self):
        cenarios = [
            ({"APP_ENV": "dev"}, "pcprice_prod", "db.interno"),
            ({}, "pcprice_prod", "db.interno"),
            (PROD_ENV, "pcprice_Dev", "db.interno"),
            (PROD_ENV, "pcprice_prod", "outro.host"),
            (PROD_ENV, "outro_banco", "db.interno"),
            ({"APP_ENV": "prod"}, "pcprice_prod", "db.interno"),  # sem PROD_DB_NAME
            ({"APP_ENV": "invalido"}, "pcprice_prod", "db.interno"),
        ]
        for env, banco, host in cenarios:
            for chamada in (lambda: guarda_ambiente.exigir_alvo_coleta(),
                            lambda: guarda_ambiente.exigir_alvo_preparacao(None, False),
                            lambda: guarda_ambiente.exigir_alvo_preparacao("errado", False),
                            lambda: guarda_ambiente.exigir_banco_dev()):
                with self.subTest(env=env, banco=banco, host=host), ambiente(env), \
                     patch.object(guarda_ambiente, "engine", engine_com_senha(banco, host)):
                    texto = self._coletar(chamada)
                self.assertNotIn(SENHA, texto)
                self.assertNotIn("S3nh@", texto)

    def test_saida_dos_scripts_de_preparacao_nao_contem_a_senha(self):
        for modulo in SCRIPTS:
            for env, banco in ((PROD_ENV, "pcprice_prod"), ({"APP_ENV": "dev"}, "pcprice_Dev")):
                with self.subTest(modulo=modulo.__name__, banco=banco), ambiente(env), \
                     patch.object(guarda_ambiente, "engine", engine_com_senha(banco)), \
                     patch("database.connection.SessionLocal") as sessao:
                    texto = self._coletar(lambda: modulo.main(["--simular"]))
                sessao.assert_not_called()
                self.assertNotIn(SENHA, texto)


class PreparacaoSegurancaTests(unittest.TestCase):
    def test_simular_em_prod_nunca_abre_sessao_nem_toca_no_engine_em_nenhum_script(self):
        for modulo in SCRIPTS:
            with self.subTest(modulo.__name__), ambiente(PROD_ENV), \
                 patch.object(guarda_ambiente, "engine", engine_com_senha("pcprice_prod")), \
                 patch("database.connection.SessionLocal") as sessao, \
                 contextlib.redirect_stdout(io.StringIO()) as saida:
                codigo = modulo.main(["--simular"])
            self.assertEqual(codigo, 0)
            sessao.assert_not_called()
            self.assertTrue(saida.getvalue())

    def test_simular_em_prod_nao_executa_nenhuma_etapa(self):
        etapas = [
            patch.object(preparar_banco, "_aplicar_baseline", side_effect=AssertionError("baseline")),
            patch.object(migrar_historico_precos, "aplicar", side_effect=AssertionError("historico")),
            patch.object(inserir_sites, "aplicar", side_effect=AssertionError("sites")),
            patch.object(migrar_tipos_produto_categoria, "aplicar", side_effect=AssertionError("migrar")),
            patch.object(inserir_tipos_produto, "aplicar", side_effect=AssertionError("tipos")),
            patch.object(preparar_banco, "verificar", side_effect=AssertionError("verificar")),
        ]
        with contextlib.ExitStack() as pilha:
            for p in etapas:
                pilha.enter_context(p)
            self.assertTrue(preparar_banco.preparar(None, True))

    def test_dev_recusa_banco_nao_dev_sempre_mesmo_com_confirmar_banco(self):
        argvs = (["--confirmar-banco", "pcprice_prod"], ["--confirmar-banco", "pcprice_prod", "--simular"], ["--simular"], [])
        envs = ({"APP_ENV": "dev"}, {}, {"APP_ENV": " DEV "}, {"APP_ENV": "dev", **{k: v for k, v in PROD_ENV.items() if k != "APP_ENV"}})
        for modulo in SCRIPTS:
            for env in envs:
                for argv in argvs:
                    with self.subTest(modulo=modulo.__name__, env=env, argv=argv), ambiente(env), \
                         patch.object(guarda_ambiente, "engine", engine_com_senha("pcprice_prod")), \
                         patch("database.connection.SessionLocal") as sessao, \
                         contextlib.redirect_stdout(io.StringIO()):
                        with self.assertRaises(SystemExit) as cm:
                            modulo.main(argv)
                    self.assertIn("ABORTADO", str(cm.exception))
                    sessao.assert_not_called()

    def test_prod_banco_dev_recusa_mesmo_com_confirmar_banco(self):
        for modulo in SCRIPTS:
            with self.subTest(modulo.__name__), ambiente(PROD_ENV), \
                 patch.object(guarda_ambiente, "engine", engine_com_senha("pcprice_Dev")), \
                 patch("database.connection.SessionLocal") as sessao, contextlib.redirect_stdout(io.StringIO()):
                with self.assertRaises(SystemExit):
                    modulo.main(["--confirmar-banco", "pcprice_Dev"])
            sessao.assert_not_called()

    def test_prod_banco_sem_nome_recusa(self):
        with ambiente(PROD_ENV), patch.object(guarda_ambiente, "engine", engine_com_senha(None)):
            with self.assertRaises(SystemExit):
                guarda_ambiente.exigir_alvo_preparacao("", False)


# ----------------------------------------------------------------------- preparar_banco
class PrepararBancoBordasTests(unittest.TestCase):
    def _patch_etapas(self, ordem, falhar_em=None):
        def etapa(nome, retorno):
            def f(*a, **k):
                ordem.append(nome)
                if nome == falhar_em:
                    raise RuntimeError(f"falha em {nome}")
                return retorno
            return f

        return [
            patch.object(preparar_banco, "_aplicar_baseline", side_effect=etapa("baseline", "b")),
            patch.object(migrar_historico_precos, "aplicar", side_effect=etapa("historico", (1, 2))),
            patch.object(inserir_sites, "aplicar", side_effect=etapa("sites", [])),
            patch.object(migrar_tipos_produto_categoria, "aplicar", side_effect=etapa("migrar_tipos", {"atualizados": 0, "desativados": 0})),
            patch.object(inserir_tipos_produto, "aplicar", side_effect=etapa("tipos", (0, 1))),
            patch.object(preparar_banco, "verificar", side_effect=etapa("verificar", [])),
        ]

    def _main_com_falha(self, etapa):
        ordem = []
        sessao = MagicMock()
        sessao.__enter__.return_value = sessao
        with contextlib.ExitStack() as pilha:
            for p in self._patch_etapas(ordem, etapa):
                pilha.enter_context(p)
            pilha.enter_context(ambiente({"APP_ENV": "dev"}))
            pilha.enter_context(patch.object(guarda_ambiente, "engine", engine_com_senha("pcprice_Dev")))
            pilha.enter_context(patch("database.connection.SessionLocal", return_value=sessao))
            saida = pilha.enter_context(contextlib.redirect_stdout(io.StringIO()))
            with self.assertRaises(RuntimeError):
                preparar_banco.main([])
        return ordem, sessao, saida.getvalue()

    def test_falha_em_etapa_intermediaria_faz_rollback_e_interrompe(self):
        todas = ["baseline", "historico", "sites", "migrar_tipos", "tipos", "verificar"]
        for i, etapa in enumerate(todas):
            with self.subTest(etapa):
                ordem, sessao, saida = self._main_com_falha(etapa)
                self.assertEqual(ordem, todas[: i + 1])  # nada roda depois da falha
                sessao.rollback.assert_called_once()
                sessao.commit.assert_not_called()
                self.assertNotIn("OK: banco preparado", saida)

    def test_sucesso_comita_uma_unica_vez_e_nunca_faz_rollback(self):
        ordem = []
        sessao = MagicMock()
        sessao.__enter__.return_value = sessao
        with contextlib.ExitStack() as pilha:
            for p in self._patch_etapas(ordem):
                pilha.enter_context(p)
            pilha.enter_context(ambiente({"APP_ENV": "dev"}))
            pilha.enter_context(patch.object(guarda_ambiente, "engine", engine_com_senha("pcprice_Dev")))
            pilha.enter_context(patch("database.connection.SessionLocal", return_value=sessao))
            pilha.enter_context(contextlib.redirect_stdout(io.StringIO()))
            self.assertEqual(preparar_banco.main([]), 0)
        sessao.commit.assert_called_once()
        sessao.rollback.assert_not_called()

    def test_verificar_levanta_se_site_ativo_ausente(self):
        sessao = MagicMock()
        sessao.execute.side_effect = [
            MagicMock(**{"scalar.return_value": "ok"}) for _ in (*preparar_banco.TABELAS_BASE, *preparar_banco.VIEWS)
        ] + [iter([("pichau",)])]
        with self.assertRaises(preparar_banco.VerificacaoFalhou) as cm:
            preparar_banco.verificar(sessao)
        self.assertIn("sites ativos ausentes", str(cm.exception))

    def test_baseline_executa_antes_de_qualquer_outra_etapa_e_so_uma_vez(self):
        ordem = []
        with contextlib.ExitStack() as pilha:
            for p in self._patch_etapas(ordem):
                pilha.enter_context(p)
            preparar_banco.preparar(MagicMock(), False)
        self.assertEqual(ordem.count("baseline"), 1)
        self.assertEqual(ordem[0], "baseline")
        self.assertEqual(ordem[-1], "verificar")

    def test_inserir_sites_e_idempotente_nao_reinsere(self):
        sql = []

        class Sessao:
            def __init__(self, existe):
                self.existe = existe

            def execute(self, stmt, params=None):
                sql.append(str(stmt))
                return SimpleNamespace(first=lambda: (1,) if self.existe else None)

        inserir_sites.aplicar(Sessao(existe=False))
        self.assertEqual(sum("INSERT" in s for s in sql), len(inserir_sites.SITES))
        sql.clear()
        msgs = inserir_sites.aplicar(Sessao(existe=True))
        self.assertFalse(any("INSERT" in s for s in sql))
        self.assertTrue(all(m.startswith("ja existe") for m in msgs))

    def test_comandos_de_historico_sao_idempotentes_e_nao_destrutivos(self):
        for cmd in migrar_historico_precos.COMANDOS:
            plano = " ".join(cmd.split()).upper()
            with self.subTest(plano[:60]):
                self.assertTrue("IF NOT EXISTS" in plano or plano.startswith("CREATE OR REPLACE VIEW"), plano)
                self.assertNotRegex(plano, r"\bDROP\b|\bTRUNCATE\b|\bDELETE\b|\bGRANT\b|\bOWNER\b|\bINSERT\b")


class BaselineIdempotenciaTests(unittest.TestCase):
    sql = (RAIZ / "database" / "schema" / "baseline.sql").read_text(encoding="utf-8")
    codigo = re.sub(r"--[^\n]*", "", sql)

    def test_todo_create_table_e_if_not_exists(self):
        todos = re.findall(r"(?i)\bCREATE\s+(?:UNLOGGED\s+|TEMP(?:ORARY)?\s+)?TABLE\b", self.codigo)
        idem = re.findall(r"(?i)\bCREATE\s+TABLE\s+IF\s+NOT\s+EXISTS\b", self.codigo)
        self.assertTrue(todos)
        self.assertEqual(len(todos), len(idem))

    def test_so_ddl_idempotente_sem_dados_nem_privilegios(self):
        proibidos = r"(?i)\b(OWNER|GRANT|REVOKE|INSERT|UPDATE|DELETE|DROP|TRUNCATE|COPY|SET\s+ROLE|CREATE\s+ROLE|CREATE\s+USER|CREATE\s+DATABASE|ALTER\s+DATABASE|ALTER\s+SYSTEM|CREATE\s+SCHEMA)\b"
        self.assertNotRegex(self.codigo, proibidos)
        self.assertNotRegex(self.codigo, r"(?m)^\s*\\")  # meta-comandos do psql
        self.assertNotRegex(self.codigo, r"(?i)CREATE\s+OR\s+REPLACE\s+(?!VIEW)")

    def test_create_type_so_dentro_de_bloco_do_com_duplicate_object(self):
        tipos = list(re.finditer(r"(?i)CREATE\s+TYPE\b", self.codigo))
        self.assertTrue(tipos)
        for m in tipos:
            antes = self.codigo[: m.start()]
            self.assertGreater(antes.upper().rfind("DO $$"), antes.upper().rfind("$$\n;") if "$$\n;" in antes else -1)
        blocos = re.findall(r"(?is)DO\s+\$\$(.*?)\$\$", self.codigo)
        for bloco in blocos:
            self.assertRegex(bloco, r"(?i)EXCEPTION\s+WHEN\s+duplicate_object")

    def test_alter_table_se_houver_usa_if_not_exists_e_indices_tambem(self):
        for alter in re.findall(r"(?is)ALTER\s+TABLE\b[^;]*;", self.codigo):
            self.assertRegex(alter, r"(?i)IF\s+NOT\s+EXISTS")
        for criacao in re.findall(r"(?i)CREATE\s+(?:UNIQUE\s+)?INDEX\s+(.*?)\s+ON\b", self.codigo):
            self.assertTrue(criacao.upper().startswith("IF NOT EXISTS"), criacao)

    def test_dois_pontos_duplos_e_percentual_ausentes(self):
        """exec_driver_sql com psycopg2 interpreta '%'; e ':' duplo e frequente em casts."""
        self.assertNotIn("%", self.sql)
        self.assertNotIn("::", self.sql)


# ------------------------------------------------------------------------ Docker estatico
def _regex_dockerignore(padrao):
    padrao = padrao.strip().rstrip("/")
    saida, i = "", 0
    while i < len(padrao):
        if padrao.startswith("**/", i):
            saida += "(?:.*/)?"
            i += 3
        elif padrao.startswith("**", i):
            saida += ".*"
            i += 2
        elif padrao[i] == "*":
            saida += "[^/]*"
            i += 1
        elif padrao[i] == "?":
            saida += "[^/]"
            i += 1
        else:
            saida += re.escape(padrao[i])
            i += 1
    return re.compile(saida)


def regras_dockerignore():
    regras = []
    for linha in (RAIZ / ".dockerignore").read_text(encoding="utf-8").splitlines():
        linha = linha.strip()
        if not linha or linha.startswith("#"):
            continue
        negada = linha.startswith("!")
        regras.append((negada, _regex_dockerignore(linha.lstrip("!"))))
    return regras


def excluido_pelo_docker(caminho, regras=None):
    """Semantica do Docker: ultima regra que casa vence; uma regra casa o caminho ou algum diretorio pai."""
    regras = regras if regras is not None else regras_dockerignore()
    partes = caminho.split("/")
    prefixos = ["/".join(partes[: i + 1]) for i in range(len(partes))]
    excluido = False
    for negada, rx in regras:
        if any(rx.fullmatch(p) for p in prefixos):
            excluido = not negada
    return excluido


class DockerignoreSemanticaTests(unittest.TestCase):
    def test_segredos_excluidos_e_exemplos_mantidos(self):
        for caminho in (".env", ".env.prod", ".env.local", ".env.staging", "app.conf", ".cache_cookies/x.json",
                        ".git/config", ".venv/Scripts/python.exe", "data/relatorios/a.json", "_patch.diff",
                        "Pagina inicial.html", "tests/evidencias/x.json", "pkg/__pycache__/m.pyc", "scrapers/base/BaseScraper.py",
                        "docs/SCRAPERS_E_DASHBOARD.md"):
            with self.subTest(caminho):
                self.assertTrue(excluido_pelo_docker(caminho), caminho)
        for caminho in (".env.dev.example", ".env.prod.example"):
            with self.subTest(caminho):
                self.assertFalse(excluido_pelo_docker(caminho), caminho)

    def test_codigo_de_runtime_nao_e_excluido(self):
        for caminho in ("app/scrapers/base/BaseScraper.py", "app/scrapers/site_factory.py", "api/main.py", "coletor/__main__.py",
                        "config/ambiente.py", "database/connection.py", "database/schema/baseline.sql",
                        "tools/preparar_banco.py", "tools/executar_todas_lojas.py", "tools/guarda_ambiente.py", "web/index.html",
                        "Requirements.lock"):
            with self.subTest(caminho):
                self.assertTrue((RAIZ / caminho).exists(), f"{caminho} nao existe")
                self.assertFalse(excluido_pelo_docker(caminho), caminho)

    def test_diretorios_copiados_pelo_dockerfile_existem_e_nao_sao_excluidos(self):
        dockerfile = (RAIZ / "Dockerfile").read_text(encoding="utf-8")
        origens = set(re.findall(r"(?m)^COPY\s+(\S+?)/?\s+\./", dockerfile))
        self.assertTrue({"app", "api", "config", "database", "tools", "web", "coletor"} <= origens, origens)
        for origem in origens:
            with self.subTest(origem):
                self.assertTrue((RAIZ / origem).exists(), origem)
                self.assertFalse(excluido_pelo_docker(origem), origem)


class RuntimeSemScrapersLegadoTests(unittest.TestCase):
    """CRITICO: o .dockerignore exclui scrapers/ (legado da raiz). Monta o contexto exatamente como o Dockerfile
    (COPY + .dockerignore) e importa API, coletor, ferramentas e todos os modulos de app/ em outro processo."""

    SCRIPT = r"""
import importlib, json, pkgutil, sys
ctx = sys.argv[1]
sys.path.insert(0, ctx)
sys.path.insert(0, ctx + "/tools")
resultado = {"falhas": [], "fora": []}
def tentar(nome):
    try:
        return importlib.import_module(nome)
    except BaseException as e:  # noqa
        resultado["falhas"].append(f"{nome}: {type(e).__name__}: {e}")
tentar("app.scrapers.site_factory")          # primeiro, como no runtime (ele ajusta o sys.path)
for nome in ("api.main", "coletor.__main__", "coletor.coleta", "coletor.agendador", "coletor.lojas", "preparar_banco",
             "executar_todas_lojas", "inserir_sites", "migrar_historico_precos"):
    tentar(nome)
import app
for mi in pkgutil.walk_packages(app.__path__, "app."):
    tentar(mi.name)
sf = sys.modules.get("app.scrapers.site_factory")
if sf:
    for loja, grupos in sf.CATEGORY_TEMPLATE_CATALOG.items():
        for grupo, caminho in grupos.items():
            try:
                sf.SiteFactory._carregar_exec(caminho)
            except BaseException as e:  # noqa
                resultado["falhas"].append(f"{loja}/{grupo}: {type(e).__name__}: {e}")
import os
for nome, m in list(sys.modules.items()):
    f = getattr(m, "__file__", None)
    if f and (nome.split(".")[0] in ("api", "coletor", "app", "scrapers", "config", "database")):
        if not os.path.realpath(f).startswith(os.path.realpath(ctx)):
            resultado["fora"].append(f"{nome}: {f}")
print("@@" + json.dumps(resultado))
"""

    def test_imports_funcionam_sem_a_pasta_scrapers_da_raiz(self):
        regras = regras_dockerignore()
        dockerfile = (RAIZ / "Dockerfile").read_text(encoding="utf-8")
        origens = sorted(set(re.findall(r"(?m)^COPY\s+(\S+?)/?\s+\./", dockerfile)))
        with tempfile.TemporaryDirectory() as tmp:
            ctx = Path(tmp) / "ctx"
            for origem in origens:
                for pasta, subs, arquivos in os.walk(RAIZ / origem):
                    rel_pasta = Path(pasta).relative_to(RAIZ).as_posix()
                    subs[:] = [s for s in subs if not excluido_pelo_docker(f"{rel_pasta}/{s}", regras)]
                    for arq in arquivos:
                        rel = f"{rel_pasta}/{arq}"
                        if excluido_pelo_docker(rel, regras):
                            continue
                        destino = ctx / rel
                        destino.parent.mkdir(parents=True, exist_ok=True)
                        shutil.copy2(RAIZ / rel, destino)
            self.assertFalse((ctx / "scrapers").exists())
            env = {k: v for k, v in os.environ.items() if k not in ENV_CHAVES}
            env.update({
                "DATABASE_URL": "postgresql+psycopg2://u:p@127.0.0.1:1/pcprice_prod",  # nunca conecta (engine preguicoso)
                "APP_ENV": "prod", "APP_CONTEXTO": "docker", "PROD_DB_NAME": "pcprice_prod", "API_DOCS": "false",
                "PYTHONDONTWRITEBYTECODE": "1",
            })
            proc = subprocess.run(
                [sys.executable, "-I", "-c", self.SCRIPT, str(ctx)],
                cwd=ctx, env=env, capture_output=True, text=True, timeout=180,
            )
        linhas = [l for l in proc.stdout.splitlines() if l.startswith("@@")]
        self.assertTrue(linhas, f"script falhou: rc={proc.returncode}\n{proc.stderr[-2000:]}")
        resultado = json.loads(linhas[-1][2:])
        self.assertEqual(resultado["falhas"], [], "imports quebrados sem scrapers/ da raiz")
        self.assertEqual(resultado["fora"], [], "modulos carregados de fora do contexto da imagem")


class ComposeBordasTests(unittest.TestCase):
    compose = "\n".join(l for l in (RAIZ / "docker-compose.yml").read_text(encoding="utf-8").splitlines()
                        if not l.lstrip().startswith("#"))

    def test_sem_postgres_nem_portas_expostas_do_coletor_nem_privilegios(self):
        self.assertNotRegex(self.compose.lower(), r"image:\s*postgres|\bpostgres:\s*$")
        self.assertNotRegex(self.compose, r"(?i)privileged:\s*true|network_mode:\s*host|pid:\s*host|ipc:\s*host")
        self.assertNotIn("docker.sock", self.compose)
        portas = re.findall(r'(?m)^\s*-\s*"?([\d.:]+:\d+)"?\s*$', self.compose)
        self.assertEqual(portas, ["127.0.0.1:8000:8000"])

    def test_nenhuma_credencial_literal_no_compose(self):
        self.assertNotRegex(self.compose, r"(?i)(password|senha|secret|token)\s*[:=]\s*\S")


class EnvProdCoberturaTests(unittest.TestCase):
    """Todas as variaveis lidas pelo codigo devem estar documentadas no .env.prod.example (ativas ou comentadas)."""

    # Opcionais e fora do fluxo de PROD, com motivo:
    OPCIONAIS = {
        "ENV_FILE": "seletor do arquivo de variaveis fora do Docker (config/arquivo_env.py); no container nao e lido",
        "APP_CONTEXTO": "definida pelo Dockerfile (ENV), nao pelo usuario",
        "COLETOR_COM_NAVEGADOR": "definida pelo Dockerfile (ENV) conforme o target; trava a Terabyte na imagem leve",
        "DATABASE_URL": "alternativa a DB_*; o guard valida o banco efetivo de qualquer forma",
        "PRODUCT_NAME": "legado/CLI do run_scraper (nao usado pelo coletor)",
        "TEMPLATE_PRODUTO": "legado/CLI do run_scraper (nao usado pelo coletor)",
        "SCRAPER_USER_AGENT": "override opcional de User-Agent",
        "PICHAU_URL": "override opcional de URL (dinamico por loja: <LOJA>_URL)",
        "PICHAU_USER_AGENT": "override opcional de User-Agent (dinamico por loja)",
        "VISUALIZER_LIMIT": "ferramenta de desktop (nao entra no container)",
        "VISUALIZER_TIPO_PRODUTO": "ferramenta de desktop (nao entra no container)",
    }

    @staticmethod
    def lidas():
        import ast

        achadas = {}
        for pasta in ("coletor", "config", "tools", "api", "app", "database"):
            for arq in (RAIZ / pasta).rglob("*.py"):
                if "__pycache__" in arq.parts:
                    continue
                arvore = ast.parse(arq.read_text(encoding="utf-8-sig"))
                for no in ast.walk(arvore):
                    nome = None
                    if isinstance(no, ast.Call) and no.args and isinstance(no.args[0], ast.Constant) \
                            and isinstance(no.args[0].value, str) and isinstance(no.func, ast.Attribute):
                        if no.func.attr == "getenv" or (no.func.attr == "get" and ast.unparse(no.func.value) in ("os.environ", "env")):
                            nome = no.args[0].value
                    elif isinstance(no, ast.Subscript) and ast.unparse(no.value) == "os.environ" \
                            and isinstance(no.slice, ast.Constant):
                        nome = no.slice.value
                    if nome:
                        achadas.setdefault(nome, set()).add(f"{arq.relative_to(RAIZ).as_posix()}:{no.lineno}")
        return achadas

    def documentadas(self):
        texto = (RAIZ / ".env.prod.example").read_text(encoding="utf-8")
        return set(re.findall(r"(?m)^#?\s*([A-Z][A-Z0-9_]+)=", texto))

    def test_toda_variavel_lida_esta_documentada_ou_justificada(self):
        faltando = {k: sorted(v) for k, v in self.lidas().items()
                    if k not in self.documentadas() and k not in self.OPCIONAIS}
        self.assertEqual(faltando, {}, "variaveis lidas pelo codigo e ausentes de .env.prod.example")

    def test_lista_de_opcionais_nao_ficou_obsoleta(self):
        lidas = self.lidas()
        obsoletas = [k for k in self.OPCIONAIS if k not in lidas]
        self.assertEqual(obsoletas, [])

    def test_exemplo_nao_define_variavel_que_ninguem_le(self):
        lidas = set(self.lidas())
        sistema = {"TZ"}  # lida pelo sistema operacional do container
        sobra = self.documentadas() - lidas - sistema
        self.assertEqual(sobra, set(), "variaveis documentadas e nunca lidas")

    def test_valores_ativos_nao_parecem_segredo_real(self):
        for linha in (RAIZ / ".env.prod.example").read_text(encoding="utf-8").splitlines():
            if linha.startswith("#") or "=" not in linha:
                continue
            chave, valor = linha.split("=", 1)
            if re.search(r"PASS|SECRET|TOKEN|KEY|USER", chave):
                self.assertEqual(valor.strip(), "CHANGE_ME", chave)
            self.assertNotRegex(valor, r"(?i)postgres(ql)?://|://\S+:\S+@")

    def test_env_prod_real_nunca_esta_versionado(self):
        rastreados = subprocess.run(["git", "ls-files", ".env.prod", ".env", "app.conf"], cwd=RAIZ,
                                    capture_output=True, text=True, timeout=30).stdout.split()
        self.assertEqual(rastreados, [])


# ------------------------------------------------------------------------------- API PROD
class ApiProdBordasTests(unittest.TestCase):
    def cliente(self, docs):
        try:
            from fastapi.testclient import TestClient

            from api.main import criar_app

            return TestClient(criar_app(docs))
        except Exception as erro:  # httpx ausente
            self.skipTest(str(erro))

    def test_docs_desligado_404_em_todas_as_rotas_de_documentacao_e_metodos(self):
        c = self.cliente(False)
        for rota in ("/docs", "/docs/oauth2-redirect", "/redoc", "/openapi.json"):
            with self.subTest(rota):
                self.assertEqual(c.get(rota).status_code, 404)
                self.assertIn(c.post(rota).status_code, (404, 405))

    def test_saude_200_sem_tocar_no_banco_mesmo_com_sessao_que_falha(self):
        from api.deps import get_session

        c = self.cliente(False)

        def sessao_que_falha():
            raise AssertionError("o healthcheck nao pode abrir sessao")
            yield  # pragma: no cover

        c.app.dependency_overrides[get_session] = sessao_que_falha
        with patch("database.connection.SessionLocal", side_effect=AssertionError("tocou no banco")), \
             patch("api.deps.SessionLocal", side_effect=AssertionError("tocou no banco")):
            r = c.get("/api/saude")
        self.assertEqual((r.status_code, r.json()), (200, {"status": "ok"}))
        self.assertNotEqual(c.post("/api/saude").status_code, 200)

    def test_saude_fora_do_schema_openapi(self):
        c = self.cliente(True)
        self.assertNotIn("/api/saude", c.get("/openapi.json").json()["paths"])

    def test_app_do_modulo_respeita_api_docs_false_do_ambiente(self):
        import importlib

        try:
            from fastapi.testclient import TestClient
            import api.main as principal
        except Exception as erro:
            self.skipTest(str(erro))
        try:
            with patch.dict(os.environ, {"API_DOCS": "false"}):
                importlib.reload(principal)
                self.assertIsNone(principal.app.docs_url)
                c = TestClient(principal.app)
                self.assertEqual([c.get(r).status_code for r in ("/docs", "/redoc", "/openapi.json")], [404, 404, 404])
            with patch.dict(os.environ, {"API_DOCS": "true"}):
                importlib.reload(principal)
                self.assertEqual(principal.app.docs_url, "/docs")
        finally:
            os.environ.pop("API_DOCS", None)
            importlib.reload(principal)


# ------------------------------------------------------------------------------ regressao
class RegressaoExecutarTodasLojasTests(unittest.TestCase):
    def test_main_em_dev_coleta_e_grava_relatorio(self):
        linhas_ok = [{"loja": "kabum", "categoria": "mouse", "status": "sucesso", "coletados": 3, "validos": 3,
                      "descartados": 0, "motivos_descarte": {}, "gravados": 3, "erro": None, "duracao_s": 0.1}]
        linhas_falha = [dict(linhas_ok[0], status="falha", erro="boom")]
        for linhas, esperado in ((linhas_ok, 0), (linhas_falha, 1)):
            with self.subTest(esperado), tempfile.TemporaryDirectory() as pasta, \
                 patch.dict(os.environ, {"APP_ENV": "dev", "COLETA_RELATORIO_DIR": pasta}), \
                 patch.object(etl, "executar_plano", return_value=linhas) as plano, \
                 patch.object(etl, "amostras_por_loja", return_value={}), \
                 patch("guarda_ambiente.exigir_banco_dev", return_value="pcprice_Dev"), \
                 contextlib.redirect_stdout(io.StringIO()):
                codigo = etl.main(["--lojas", "kabum", "--categorias", "mouse", "--max-paginas", "2", "--pausa", "0"])
                self.assertEqual(codigo, esperado)
                plano.assert_called_once()
                self.assertEqual(plano.call_args.args[0], ["kabum"])
                self.assertEqual(os.environ["KABUM_MAX_PAGINAS"], "2")
                arquivos = sorted(p.suffix for p in Path(pasta).iterdir())
                self.assertEqual(arquivos, [".json", ".txt"])
                dados = json.loads(next(Path(pasta).glob("*.json")).read_text(encoding="utf-8"))
                self.assertEqual(dados["banco"], "pcprice_Dev")

    def test_main_aborta_antes_de_coletar_se_o_banco_nao_for_dev(self):
        with patch.dict(os.environ, {"APP_ENV": "dev"}), \
             patch.object(guarda_ambiente, "engine", engine_com_senha("pcprice_prod")), \
             patch.object(etl, "executar_plano") as plano:
            with self.assertRaises(SystemExit):
                etl.main(["--categorias", "mouse"])
        plano.assert_not_called()

    def test_main_dry_run_e_listar_nao_gravam(self):
        with patch.dict(os.environ, {"APP_ENV": "dev"}), \
             patch("guarda_ambiente.exigir_banco_dev", return_value="pcprice_Dev"), \
             patch.object(etl, "executar_plano") as plano, patch.object(Path, "write_text") as escrita, \
             contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(etl.main(["--categorias", "mouse", "--dry-run"]), 0)
            self.assertEqual(etl.main(["--listar"]), 0)
        plano.assert_not_called()
        escrita.assert_not_called()


if __name__ == "__main__":
    unittest.main()
