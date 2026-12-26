"""Um coletor por loja: aliases SITE/HORA/DIAS, lock por loja, catalogo serializado, relatorio e Docker.
Sem rede, sem banco e sem Docker."""

import contextlib
import io
import os
import re
import subprocess
import sys
import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from unittest.mock import MagicMock, patch
from zoneinfo import ZoneInfo

RAIZ = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RAIZ / "tools"))

import executar_todas_lojas as etl  # noqa: E402
from coletor import __main__ as cli  # noqa: E402
from coletor.agenda import (  # noqa: E402
    Agenda, AgendaInvalida, carregar_agenda, parse_horarios, proximos_disparos,
)
from coletor.lock import CHAVE_PADRAO, LockAdvisoryPostgres, chave_da_loja  # noqa: E402
from coletor.lojas import LOJAS_COM_NAVEGADOR, LOJAS_CONHECIDAS, loja_do_env  # noqa: E402
from database.repositories import scraper_repository as repo_mod  # noqa: E402

SP = ZoneInfo("America/Sao_Paulo")


# ----------------------------------------------------------------------------- agenda
class AgendaAliasTests(unittest.TestCase):
    def test_dias_vazio_todos_e_asterisco_sao_todos_os_dias(self):
        for valor in ("", "  ", "todos", "TODOS", "*"):
            with self.subTest(valor):
                self.assertEqual(carregar_agenda({"HORA": "06:00", "DIAS": valor}).dias, ())
        self.assertEqual(carregar_agenda({"HORA": "06:00", "COLETA_DIAS": "*"}).dias, ())

    def test_todos_os_dias_dispara_dia_a_dia(self):
        ag = carregar_agenda({"HORA": "06:00"})
        disparos = proximos_disparos(ag, datetime(2027, 2, 27, 7, 0, tzinfo=SP), 3)
        self.assertEqual([d.day for d in disparos], [28, 1, 2])
        self.assertEqual([d.month for d in disparos], [2, 3, 3])

    def test_fevereiro_31_dispara_uma_vez(self):
        ag = carregar_agenda({"HORA": "06:00", "DIAS": "28,29,30,31"})
        disparos = proximos_disparos(ag, datetime(2027, 2, 1, 0, 0, tzinfo=SP), 2)
        self.assertEqual([(d.month, d.day) for d in disparos], [(2, 28), (3, 28)])

    def test_separadores_equivalentes(self):
        esperado = parse_horarios("13:00,18:00")
        for texto in ("13:00|18:00", "13:00 | 18:00", "13:00,18:00", " 13:00 ,  18:00 "):
            with self.subTest(texto):
                self.assertEqual(parse_horarios(texto), esperado)
                self.assertEqual(carregar_agenda({"HORA": texto}).horarios, tuple(esperado))

    def test_item_vazio_e_erro(self):
        for texto in ("13:00||18:00", "13:00|", "|13:00", "13:00,,18:00"):
            with self.subTest(texto), self.assertRaises(AgendaInvalida):
                carregar_agenda({"HORA": texto})

    def test_espaco_nao_e_separador(self):
        with self.assertRaises(AgendaInvalida):
            carregar_agenda({"HORA": "13:00 18:00"})

    def test_alias_vence_canonico_e_loga(self):
        env = {"HORA": "13:00", "COLETA_HORARIOS": "06:00", "DIAS": "5", "COLETA_DIAS": "1"}
        with self.assertLogs("coletor", "INFO") as logs:
            ag = carregar_agenda(env)
        self.assertEqual([h.hour for h in ag.horarios], [13])
        self.assertEqual(ag.dias, (5,))
        texto = "\n".join(logs.output)
        self.assertIn("HORA", texto)
        self.assertIn("DIAS", texto)

    def test_mensagens_citam_a_variavel_usada(self):
        with self.assertRaises(AgendaInvalida) as cm:
            carregar_agenda({"HORA": "25:00"})
        self.assertIn("HORA", str(cm.exception))
        with self.assertRaises(AgendaInvalida) as cm:
            carregar_agenda({"COLETA_HORARIOS": "25:00"})
        self.assertIn("COLETA_HORARIOS", str(cm.exception))
        with self.assertRaises(AgendaInvalida) as cm:
            carregar_agenda({"HORA": "06:00", "DIAS": "40"})
        self.assertIn("DIAS", str(cm.exception))
        with self.assertRaises(AgendaInvalida) as cm:
            carregar_agenda({})
        self.assertIn("COLETA_HORARIOS", str(cm.exception))

    def test_mostrar_agenda_loja_e_todos_os_dias(self):
        saida = io.StringIO()
        with contextlib.redirect_stdout(saida):
            codigo = cli.mostrar_agenda({"HORA": "13:00|18:00", "SITE": "Kabum"}, datetime(2027, 1, 1, tzinfo=SP))
        self.assertEqual(codigo, 0)
        self.assertIn("kabum", saida.getvalue())
        self.assertIn("todos os dias", saida.getvalue())

    def test_mostrar_agenda_sem_loja_nao_toca_na_coleta(self):
        saida = io.StringIO()
        with patch.object(cli, "carregar_coleta", side_effect=AssertionError("tocou")), \
             contextlib.redirect_stdout(saida):
            codigo = cli.mostrar_agenda({"HORA": "13:00"}, datetime(2027, 1, 1, tzinfo=SP))
        self.assertEqual(codigo, 0)
        self.assertIn("nao definida", saida.getvalue())


# ------------------------------------------------------------------------------- loja
class LojaDoEnvTests(unittest.TestCase):
    def test_site_normaliza(self):
        self.assertEqual(loja_do_env({"SITE": " Kabum "}), ("kabum",))

    def test_loja_invalida_ou_multipla_em_site(self):
        for valor in ("amazon", "kabum,pichau", "kabum|pichau"):
            with self.subTest(valor), self.assertRaises(ValueError):
                loja_do_env({"SITE": valor})

    def test_coleta_lojas_aceita_varias(self):
        self.assertEqual(loja_do_env({"COLETA_LOJAS": "kabum, pichau"}), ("kabum", "pichau"))
        with self.assertRaises(ValueError):
            loja_do_env({"COLETA_LOJAS": "kabum,amazon"})

    def test_site_vence_coleta_lojas_e_sem_nada_e_none(self):
        self.assertEqual(loja_do_env({"SITE": "pichau", "COLETA_LOJAS": "kabum"}), ("pichau",))
        self.assertIsNone(loja_do_env({}))
        self.assertIsNone(loja_do_env({"SITE": "", "COLETA_LOJAS": ""}))

    def test_constantes(self):
        self.assertEqual(LOJAS_COM_NAVEGADOR, frozenset({"terabyte"}))
        self.assertEqual(set(LOJAS_CONHECIDAS), set(etl.LOJAS))
        self.assertEqual(LOJAS_CONHECIDAS, etl.LOJAS)

    def test_agendado_sem_loja_e_codigo_2(self):
        env = {"HORA": "06:00"}
        with patch.object(cli, "_preparar_coleta", side_effect=AssertionError("tocou")), \
             contextlib.redirect_stderr(io.StringIO()) as erro:
            codigo = cli.main([], env)
        self.assertEqual(codigo, cli.CODIGO_CONFIG)
        self.assertIn("SITE", erro.getvalue())


# -------------------------------------------------------------------------------- lock
def engine_falso(resultados):
    """resultados: iteravel de bool devolvido por cada pg_try_advisory_lock, na ordem."""
    resultados = iter(resultados)
    conn = MagicMock()

    def executar(sql, params=None):
        retorno = MagicMock()
        if "pg_try_advisory_lock" in str(sql):
            retorno.scalar.return_value = next(resultados)
        return retorno

    conn.execute.side_effect = executar
    engine = MagicMock()
    engine.connect.return_value = conn
    return engine, conn


def chamadas(conn, trecho):
    return [c.args[1]["k"] for c in conn.execute.call_args_list if trecho in str(c.args[0])]


class ChaveDaLojaTests(unittest.TestCase):
    def test_estavel_com_literais_fixos(self):
        # valores fixos: mudar o algoritmo quebraria o lock entre versoes que rodam juntas
        self.assertEqual(chave_da_loja("kabum"), chave_da_loja("KABUM"))
        valores = {l: chave_da_loja(l) for l in LOJAS_CONHECIDAS}
        import hashlib

        for loja, valor in valores.items():
            esperado = int.from_bytes(hashlib.sha256(f"precos-coleta:{loja}".encode()).digest()[:8], "big") & (2**63 - 1)
            self.assertEqual(valor, esperado)

    def test_distintas_positivas_e_bigint(self):
        valores = [chave_da_loja(l) for l in LOJAS_CONHECIDAS]
        self.assertEqual(len(set(valores)), 3)
        self.assertNotIn(CHAVE_PADRAO, valores)
        for v in valores:
            self.assertTrue(0 < v < 2**63)


class LockPorLojaTests(unittest.TestCase):
    def test_adquire_todas_na_mesma_conexao(self):
        engine, conn = engine_falso([True, True])
        lock = LockAdvisoryPostgres(engine, chaves=[1, 2])
        self.assertTrue(lock.adquirir())
        self.assertEqual(engine.connect.call_count, 1)
        self.assertEqual(chamadas(conn, "pg_try_advisory_lock"), [1, 2])
        conn.close.assert_not_called()

    def test_tudo_ou_nada_libera_as_obtidas(self):
        engine, conn = engine_falso([True, False])
        lock = LockAdvisoryPostgres(engine, chaves=[1, 2])
        self.assertFalse(lock.adquirir())
        self.assertEqual(chamadas(conn, "pg_advisory_unlock"), [1])
        self.assertEqual(lock.chave_ocupada, 2)
        conn.close.assert_called_once()
        lock.liberar()  # sem efeito
        conn.close.assert_called_once()

    def test_liberar_solta_todas_e_fecha(self):
        engine, conn = engine_falso([True, True, True])
        lock = LockAdvisoryPostgres(engine, chaves=[1, 2, 3])
        lock.adquirir()
        lock.liberar()
        self.assertEqual(chamadas(conn, "pg_advisory_unlock"), [1, 2, 3])
        conn.close.assert_called_once()

    def test_assinatura_antiga_usa_chave_padrao(self):
        engine, conn = engine_falso([True])
        LockAdvisoryPostgres(engine).adquirir()
        self.assertEqual(chamadas(conn, "pg_try_advisory_lock"), [CHAVE_PADRAO])


# ------------------------------------------------------------------------------ __main__
class PrepararColetaPorLojaTests(unittest.TestCase):
    def preparar(self, env, args=None):
        modulo = MagicMock(LOJAS=("pichau", "kabum", "terabyte"))
        with patch.object(cli, "carregar_coleta", return_value=modulo), \
             patch("coletor.coleta.carregar_coleta", return_value=modulo), \
             patch("guarda_ambiente.exigir_alvo_coleta", return_value="b"), \
             patch.object(cli, "LockAdvisoryPostgres") as lock, patch.object(cli, "engine_dedicado"):
            cli._preparar_coleta(env, args)
        return lock

    def test_chaves_sao_as_lojas_efetivas_ordenadas(self):
        lock = self.preparar({"SITE": "kabum"})
        self.assertEqual(lock.call_args.kwargs["chaves"], [chave_da_loja("kabum")])
        lock = self.preparar({"COLETA_LOJAS": "terabyte,kabum"})
        self.assertEqual(lock.call_args.kwargs["chaves"], [chave_da_loja("kabum"), chave_da_loja("terabyte")])

    def test_lojas_do_cli_substituem_as_do_env(self):
        args = MagicMock(lojas=["pichau"], categorias=None, max_paginas=None)
        lock = self.preparar({"SITE": "kabum"}, args)
        self.assertEqual(lock.call_args.kwargs["chaves"], [chave_da_loja("pichau")])

    def test_sem_loja_trava_todas(self):
        lock = self.preparar({})
        self.assertEqual(len(lock.call_args.kwargs["chaves"]), 3)

    def test_terabyte_em_imagem_sem_navegador_e_erro_de_configuracao(self):
        for env in ({"SITE": "terabyte", "COLETOR_COM_NAVEGADOR": "false"},
                    {"COLETA_LOJAS": "kabum,terabyte", "COLETOR_COM_NAVEGADOR": "false"}):
            with self.subTest(env), self.assertRaises(ValueError) as cm:
                self.preparar(env)
            self.assertIn("terabyte", str(cm.exception))
        self.preparar({"SITE": "terabyte", "COLETOR_COM_NAVEGADOR": "true"})
        self.preparar({"SITE": "kabum", "COLETOR_COM_NAVEGADOR": "false"})

    def test_terabyte_sem_navegador_sai_com_codigo_2(self):
        env = {"HORA": "06:00", "SITE": "terabyte", "COLETOR_COM_NAVEGADOR": "false"}
        modulo = MagicMock(LOJAS=("pichau", "kabum", "terabyte"))
        with patch.object(cli, "carregar_coleta", return_value=modulo), \
             patch("coletor.coleta.carregar_coleta", return_value=modulo), \
             patch("guarda_ambiente.exigir_alvo_coleta", return_value="b"), \
             contextlib.redirect_stderr(io.StringIO()) as erro:
            codigo = cli.main([], env)
        self.assertEqual(codigo, cli.CODIGO_CONFIG)
        self.assertIn("coletor-terabyte", erro.getvalue())

    def test_lock_ocupado_cita_a_loja(self):
        lock = MagicMock()
        lock.adquirir.return_value = False
        env = {"SITE": "pichau"}
        with patch.object(cli, "_preparar_coleta", return_value=(MagicMock(), lock, MagicMock())), \
             self.assertLogs("coletor", "ERROR") as logs:
            codigo = cli.executar_agora(env, MagicMock(lojas=None))
        self.assertEqual(codigo, cli.CODIGO_LOCK_OCUPADO)
        self.assertTrue(any("pichau" in l for l in logs.output))

    def test_agendador_lock_ocupado_cita_a_loja(self):
        from coletor import agendador

        lock = MagicMock()
        lock.adquirir.return_value = False
        with self.assertLogs("coletor", "WARNING") as logs:
            self.assertIsNone(agendador.executar_uma_coleta(lambda: 0, lock, None, "kabum"))
        self.assertTrue(any("kabum" in l for l in logs.output))


# --------------------------------------------------------------------------- repositorio
class SessaoFalsa:
    def __init__(self):
        self.executados = []
        self.commits = 0

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def execute(self, sql, params=None):
        self.executados.append((str(sql), params))
        r = MagicMock()
        r.rowcount = 1
        r.first.return_value = (1,)
        return r

    def commit(self):
        self.commits += 1

    def rollback(self):
        pass


class CatalogoConcorrenteTests(unittest.TestCase):
    def test_lock_transacional_antes_do_catalogo(self):
        sessao = SessaoFalsa()
        repo = repo_mod.ScraperRepository(session_factory=lambda: sessao)
        with patch.object(repo_mod.ScraperRepository, "_executar_insert_lote", return_value=1), \
             patch.object(repo_mod.ScraperRepository, "_upsert_resumo"):
            repo.persistir_pesquisa_resumo_e_catalogo(
                id_site=1, id_tipo_produto=2, itens=[{"x": 1}], data_pesquisa=datetime(2027, 1, 1),
                produtos_catalogo=[{"nome_padrao": "A", "nome_marca": "Z"}],
            )
        sqls = [s for s, _ in sessao.executados]
        i_lock = next(i for i, s in enumerate(sqls) if "pg_advisory_xact_lock" in s)
        i_marcas = next(i for i, s in enumerate(sqls) if "INSERT INTO public.marcas" in s)
        i_cat = next(i for i, s in enumerate(sqls) if "INSERT INTO public.produtos_catalogo" in s)
        self.assertLess(i_lock, i_marcas)
        self.assertLess(i_lock, i_cat)
        self.assertEqual(sessao.executados[i_lock][1], {"k": repo_mod.CHAVE_CATALOGO})
        self.assertNotEqual(repo_mod.CHAVE_CATALOGO, CHAVE_PADRAO)

    def test_marcas_em_ordem_estavel(self):
        sessao = SessaoFalsa()
        repo_mod.ScraperRepository._upsert_marcas(sessao, ["Zeta", "Alfa", "Zeta", "Beta"])
        lote = sessao.executados[0][1]
        self.assertEqual([m["nome_marca"] for m in lote], ["Alfa", "Beta", "Zeta"])


# --------------------------------------------------------------------------- relatorio
class RelatorioPorLojaTests(unittest.TestCase):
    def rodar(self, lojas, inicio):
        with tempfile.TemporaryDirectory() as pasta, \
             patch.object(etl, "executar_plano", return_value=[]), \
             patch.object(etl, "amostras_por_loja", return_value={}) as amostras, \
             patch.object(etl, "datetime") as dt, \
             contextlib.redirect_stdout(io.StringIO()):
            dt.now.return_value = inicio
            etl.executar_coleta(lojas=lojas, categorias=["mouse"], pausa=0, pasta_relatorio=pasta)
            nomes = sorted(p.name for p in Path(pasta).iterdir())
        return nomes, amostras

    def test_nome_com_a_loja_e_sem_colisao_no_mesmo_segundo(self):
        inicio = datetime(2027, 1, 2, 3, 4, 5)
        a, _ = self.rodar(("kabum",), inicio)
        b, _ = self.rodar(("pichau",), inicio)
        self.assertEqual(a, ["execucao_lojas_20270102_030405_kabum.json", "execucao_lojas_20270102_030405_kabum.txt"])
        self.assertEqual(b, ["execucao_lojas_20270102_030405_pichau.json", "execucao_lojas_20270102_030405_pichau.txt"])
        self.assertFalse(set(a) & set(b))

    def test_varias_lojas_viram_todas_e_amostras_so_das_lojas_executadas(self):
        nomes, _ = self.rodar(("kabum", "pichau"), datetime(2027, 1, 2, 3, 4, 5))
        self.assertEqual(nomes[0], "execucao_lojas_20270102_030405_todas.json")
        _, amostras = self.rodar(("kabum",), datetime(2027, 1, 2, 3, 4, 5))
        self.assertEqual(list(amostras.call_args.kwargs["lojas"]), ["kabum"])

    def test_amostras_consulta_so_as_lojas_pedidas(self):
        sessao = MagicMock()
        sessao.__enter__.return_value = sessao
        sessao.execute.return_value.mappings.return_value.all.return_value = []
        with patch("database.connection.SessionLocal", return_value=sessao):
            r = etl.amostras_por_loja(datetime(2027, 1, 1), 5, lojas=("kabum",))
        self.assertEqual(list(r), ["kabum"])
        self.assertEqual(sessao.execute.call_count, 1)


# ------------------------------------------------------------------------------ Docker
class NavegadorSoNaTerabyteTests(unittest.TestCase):
    def test_usar_browser_e_playwright_so_onde_esperado(self):
        com_browser = set()
        for arq in (RAIZ / "app").rglob("*.py"):
            texto = arq.read_text(encoding="utf-8-sig")
            if re.search(r"usar_browser\s*=\s*True", texto) or "sync_playwright" in texto:
                com_browser.add(arq.relative_to(RAIZ).as_posix())
        permitidos = {a for a in com_browser if "/terabyte/" in a or a.endswith("BaseScraper.py")}
        self.assertEqual(com_browser, permitidos, f"fora da Terabyte/BaseScraper: {com_browser - permitidos}")
        self.assertTrue(any("/terabyte/" in a for a in com_browser))

    def test_sem_env_file_prod_falha_fechado(self):
        env = {k: v for k, v in os.environ.items()
               if not k.startswith(("DB_", "PROD_DB", "DATABASE_URL", "APP_", "ENV_FILE"))}
        env.update({"APP_ENV": "prod", "APP_CONTEXTO": "docker"})
        r = subprocess.run([sys.executable, "-c", "import database.connection"],
                           cwd=RAIZ, env=env, capture_output=True, text=True, timeout=60)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("AmbienteInvalido", r.stderr)


if __name__ == "__main__":
    unittest.main()
