"""coletor/agendador.py e coletor/__main__.py com relogio/espera/coleta/lock injetados (sem sleep real)."""

import contextlib
import io
import sys
import unittest
from pathlib import Path
from datetime import datetime, timedelta
from unittest.mock import MagicMock, patch
from zoneinfo import ZoneInfo

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))

from coletor import __main__ as cli  # noqa: E402
from coletor import agendador  # noqa: E402
from coletor.agenda import Agenda, parse_dias, parse_horarios  # noqa: E402

SP = ZoneInfo("America/Sao_Paulo")


def agenda(dias="10", horarios="06:00", tolerancia=15):
    return Agenda(tuple(parse_dias(dias)), tuple(parse_horarios(horarios)), SP, tolerancia)


class RelogioFalso:
    def __init__(self, inicio):
        self.agora = inicio
        self.esperas = []

    def __call__(self):
        return self.agora

    def esperar(self, segundos):
        self.esperas.append(segundos)
        self.agora += timedelta(seconds=segundos)
        return False


class ParadaFalsa:
    def __init__(self):
        self._set = False

    def set(self):
        self._set = True

    def is_set(self):
        return self._set


class LockFalso:
    def __init__(self, livre=True):
        self.livre = livre
        self.eventos = []

    def adquirir(self):
        self.eventos.append("adquirir")
        return self.livre

    def liberar(self):
        self.eventos.append("liberar")


class LoopTests(unittest.TestCase):
    def rodar(self, relogio, coleta, lock=None, ag=None, guarda=None, parar_apos=1):
        parar = ParadaFalsa()
        chamadas = []

        def coleta_envolvida():
            chamadas.append(relogio())
            try:
                return coleta()
            finally:
                if len(chamadas) >= parar_apos:
                    parar.set()

        with self.assertLogs("coletor", "DEBUG") as logs:
            agendador.executar_loop(
                ag or agenda(), coleta_envolvida, lock or LockFalso(), relogio, relogio.esperar, parar, guarda
            )
        return chamadas, logs.output

    def test_espera_ate_o_disparo_e_coleta_uma_vez(self):
        relogio = RelogioFalso(datetime(2026, 5, 10, 5, 59, tzinfo=SP))
        chamadas, _ = self.rodar(relogio, lambda: 0)
        self.assertEqual(len(chamadas), 1)
        self.assertGreaterEqual(chamadas[0], datetime(2026, 5, 10, 6, 0, tzinfo=SP))
        self.assertLess(chamadas[0], datetime(2026, 5, 10, 6, 1, tzinfo=SP))
        self.assertTrue(all(e <= agendador.FATIA_ESPERA_S for e in relogio.esperas))

    def test_disparo_perdido_alem_da_tolerancia_e_pulado_sem_recuperar(self):
        relogio = RelogioFalso(datetime(2026, 5, 10, 5, 59, tzinfo=SP))
        original = relogio.esperar

        def dormir_muito(segundos):
            original(segundos)
            relogio.agora += timedelta(hours=3)  # container parado/suspenso
            return False

        coleta = MagicMock(return_value=0)
        parar = ParadaFalsa()
        # apos pular, o proximo disparo e em junho; ao chegar la, para
        chamadas = []

        def esperar(seg):
            if relogio.agora.month == 6:
                parar.set()
                return True
            return dormir_muito(seg)

        with self.assertLogs("coletor", "DEBUG") as logs:
            agendador.executar_loop(agenda(), coleta, LockFalso(), relogio, esperar, parar)
        coleta.assert_not_called()
        self.assertTrue(any("perdido" in l for l in logs.output))

    def test_atraso_dentro_da_tolerancia_ainda_coleta(self):
        relogio = RelogioFalso(datetime(2026, 5, 10, 5, 59, tzinfo=SP))
        original = relogio.esperar

        def atrasar(segundos):
            original(segundos)
            relogio.agora += timedelta(minutes=10)
            return False

        coleta = MagicMock(return_value=0)
        parar = ParadaFalsa()
        coleta.side_effect = lambda: parar.set() or 0
        with self.assertLogs("coletor", "DEBUG"):
            agendador.executar_loop(agenda(), coleta, LockFalso(), relogio, atrasar, parar)
        coleta.assert_called_once()

    def test_lock_ocupado_pula_e_segue(self):
        relogio = RelogioFalso(datetime(2026, 5, 10, 5, 59, tzinfo=SP))
        lock = LockFalso(livre=False)
        coleta = MagicMock(return_value=0)
        parar = ParadaFalsa()
        quantas = []

        def esperar(seg):
            quantas.append(seg)
            if lock.eventos.count("adquirir") >= 1:
                parar.set()
                return True
            return relogio.esperar(seg)

        with self.assertLogs("coletor", "DEBUG") as logs:
            agendador.executar_loop(agenda(), coleta, lock, relogio, esperar, parar)
        coleta.assert_not_called()
        self.assertEqual(lock.eventos, ["adquirir"])  # nao libera lock que nao obteve
        self.assertTrue(any("lock ocupado" in l for l in logs.output))

    def test_excecao_na_coleta_nao_derruba_e_libera_lock(self):
        relogio = RelogioFalso(datetime(2026, 5, 10, 5, 59, tzinfo=SP))
        lock = LockFalso()

        def coleta():
            raise RuntimeError("boom")

        chamadas, logs = self.rodar(relogio, coleta, lock)
        self.assertEqual(lock.eventos, ["adquirir", "liberar"])
        self.assertTrue(any("Traceback" in l and "boom" in l for l in logs))

    def test_codigo_1_nao_derruba(self):
        relogio = RelogioFalso(datetime(2026, 5, 10, 5, 59, tzinfo=SP))
        lock = LockFalso()
        self.rodar(relogio, lambda: 1, lock)
        self.assertEqual(lock.eventos, ["adquirir", "liberar"])

    def test_guarda_e_chamada_antes_da_coleta_e_systemexit_propaga(self):
        relogio = RelogioFalso(datetime(2026, 5, 10, 5, 59, tzinfo=SP))
        coleta = MagicMock(return_value=0)
        guarda = MagicMock(side_effect=SystemExit("ABORTADO"))
        with self.assertLogs("coletor", "DEBUG"), self.assertRaises(SystemExit):
            agendador.executar_loop(agenda(), coleta, LockFalso(), relogio, relogio.esperar, ParadaFalsa(), guarda)
        coleta.assert_not_called()

    def test_parada_durante_espera_encerra_sem_coletar(self):
        relogio = RelogioFalso(datetime(2026, 5, 9, 12, 0, tzinfo=SP))
        coleta = MagicMock(return_value=0)
        with self.assertLogs("coletor", "DEBUG") as logs:
            agendador.executar_loop(agenda(), coleta, LockFalso(), relogio, lambda s: True, ParadaFalsa())
        coleta.assert_not_called()
        self.assertTrue(any("Parada solicitada" in l for l in logs.output))

    def test_loga_proximas_cinco_coletas_no_boot(self):
        relogio = RelogioFalso(datetime(2026, 5, 9, 12, 0, tzinfo=SP))
        with self.assertLogs("coletor", "DEBUG") as logs:
            agendador.executar_loop(agenda("1,10", "06:00,18:00"), MagicMock(), LockFalso(), relogio, lambda s: True, ParadaFalsa())
        self.assertEqual(sum(1 for l in logs.output if "  - 20" in l), 5)

    def test_proximo_disparo_calculado_apos_fim_da_coleta_sem_fila(self):
        relogio = RelogioFalso(datetime(2026, 5, 10, 5, 59, tzinfo=SP))
        ag = agenda("10", "06:00,06:05")
        chamadas = []
        parar = ParadaFalsa()

        def coleta():
            chamadas.append(relogio())
            relogio.agora += timedelta(minutes=30)  # coleta longa passa por 06:05 (perdido/ignorado)
            if len(chamadas) >= 1:
                parar.set()
            return 0

        with self.assertLogs("coletor", "DEBUG"):
            agendador.executar_loop(ag, coleta, LockFalso(), relogio, relogio.esperar, parar)
        self.assertEqual(len(chamadas), 1)  # 06:05 nao vira coleta extra


class ExecutarUmaColetaTests(unittest.TestCase):
    def test_retorna_codigo(self):
        lock = LockFalso()
        with self.assertLogs("coletor", "DEBUG"):
            self.assertEqual(agendador.executar_uma_coleta(lambda: 0, lock), 0)
        self.assertEqual(lock.eventos, ["adquirir", "liberar"])


class CliTests(unittest.TestCase):
    ENV = {"COLETA_DIAS": "1,31", "COLETA_HORARIOS": "06:00"}

    def rodar(self, argv, env, **patches):
        saida, erro = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(saida), contextlib.redirect_stderr(erro):
            codigo = cli.main(argv, env)
        return codigo, saida.getvalue(), erro.getvalue()

    def test_mostrar_agenda_nao_toca_no_banco(self):
        with patch.object(cli, "carregar_coleta") as coleta, patch("database.connection.SessionLocal") as sessao:
            codigo, saida, _ = self.rodar(["--mostrar-agenda"], self.ENV)
        self.assertEqual(codigo, 0)
        coleta.assert_not_called()
        sessao.assert_not_called()
        self.assertIn("Proximas 5 coletas", saida)
        self.assertEqual(saida.count("\n  - "), 5)

    def test_mostrar_agenda_fevereiro_dia_31(self):
        agora = datetime(2027, 2, 1, 0, 0, tzinfo=SP)
        saida = io.StringIO()
        with contextlib.redirect_stdout(saida):
            cli.mostrar_agenda(self.ENV, agora)
        self.assertIn("2027-02-28 06:00", saida.getvalue())
        self.assertNotIn("2027-02-31", saida.getvalue())

    def test_agenda_invalida_falha_rapido_com_codigo_2(self):
        for argv in (["--mostrar-agenda"], []):
            codigo, _, erro = self.rodar(argv, {"COLETA_DIAS": "40", "COLETA_HORARIOS": "06:00", "APP_CONTEXTO": "docker"})
            self.assertEqual(codigo, cli.CODIGO_CONFIG)
            self.assertIn("COLETA_DIAS", erro)

    def test_prod_sem_contexto_docker_recusado(self):
        with patch.object(cli, "carregar_coleta") as coleta:
            codigo, _, erro = self.rodar([], {**self.ENV, "APP_ENV": "prod"})
        self.assertEqual(codigo, cli.CODIGO_CONFIG)
        self.assertIn("APP_CONTEXTO=docker", erro)
        coleta.assert_not_called()

    def test_agora_prod_sem_contexto_docker_recusado(self):
        codigo, _, erro = self.rodar(["--agora"], {"APP_ENV": "prod"})
        self.assertEqual(codigo, cli.CODIGO_CONFIG)

    def test_app_env_invalido(self):
        codigo, _, erro = self.rodar(["--agora"], {"APP_ENV": "staging"})
        self.assertEqual(codigo, cli.CODIGO_CONFIG)
        self.assertIn("APP_ENV", erro)

    def test_flags_de_agora_sem_agora_sao_rejeitadas(self):
        with self.assertRaises(SystemExit), contextlib.redirect_stderr(io.StringIO()):
            cli._argumentos(["--lojas", "kabum"])

    def test_agora_lock_ocupado_retorna_75(self):
        lock = LockFalso(livre=False)
        with patch.object(cli, "_preparar_coleta", return_value=(MagicMock(), lock, MagicMock())):
            codigo, _, _ = self.rodar(["--agora"], {})
        self.assertEqual(codigo, cli.CODIGO_LOCK_OCUPADO)
        self.assertEqual(lock.eventos, ["adquirir"])

    def test_agora_retorna_codigo_da_coleta_e_libera_lock(self):
        lock = LockFalso()
        coleta = MagicMock(return_value=1)
        with patch.object(cli, "_preparar_coleta", return_value=(coleta, lock, MagicMock())):
            codigo, _, _ = self.rodar(["--agora"], {})
        self.assertEqual(codigo, 1)
        self.assertEqual(lock.eventos, ["adquirir", "liberar"])

    def test_agora_com_filtros_repassa_opcoes(self):
        modulo = MagicMock(LOJAS=("pichau", "kabum", "terabyte"))
        modulo.resolver_categorias.return_value = ["mouse"]
        modulo.executar_coleta.return_value = ([], 0)
        lock = LockFalso()
        with patch.object(cli, "carregar_coleta", return_value=modulo), \
             patch("coletor.coleta.carregar_coleta", return_value=modulo), \
             patch("guarda_ambiente.exigir_alvo_coleta", return_value="pcprice_Dev"), \
             patch.object(cli, "LockAdvisoryPostgres", return_value=lock):
            codigo, _, _ = self.rodar(
                ["--agora", "--lojas", "kabum", "--categorias", "mouse", "--max-paginas", "1"], {}
            )
        self.assertEqual(codigo, 0)
        kwargs = modulo.executar_coleta.call_args.kwargs
        self.assertEqual(kwargs["lojas"], ("kabum",))
        self.assertEqual(kwargs["categorias"], ["mouse"])
        self.assertEqual(kwargs["max_paginas"], 1)
        self.assertEqual(kwargs["banco"], "pcprice_Dev")


class OpcoesDoEnvTests(unittest.TestCase):
    def modulo(self):
        m = MagicMock(LOJAS=("pichau", "kabum", "terabyte"))
        m.resolver_categorias.side_effect = lambda t: list(t)
        return m

    def test_vazio_usa_padroes(self):
        from coletor.coleta import opcoes_do_env

        o = opcoes_do_env({"COLETA_LOJAS": "", "COLETA_CATEGORIAS": " ", "COLETA_PAUSA": ""}, self.modulo())
        self.assertEqual(o, {"lojas": ("pichau", "kabum", "terabyte"), "categorias": None})

    def test_valores(self):
        from coletor.coleta import opcoes_do_env

        o = opcoes_do_env({"COLETA_LOJAS": "Kabum, pichau", "COLETA_CATEGORIAS": "mouse,ssd", "COLETA_PAUSA": "1.5"}, self.modulo())
        self.assertEqual(o["lojas"], ("kabum", "pichau"))
        self.assertEqual(o["categorias"], ["mouse", "ssd"])
        self.assertEqual(o["pausa"], 1.5)

    def test_invalidos(self):
        from coletor.coleta import opcoes_do_env

        for env, var in (({"COLETA_LOJAS": "amazon"}, "COLETA_LOJAS"), ({"COLETA_PAUSA": "x"}, "COLETA_PAUSA"), ({"COLETA_PAUSA": "-1"}, "COLETA_PAUSA")):
            with self.subTest(env), self.assertRaises(ValueError) as cm:
                opcoes_do_env(env, self.modulo())
            self.assertIn(var, str(cm.exception))


if __name__ == "__main__":
    unittest.main()
