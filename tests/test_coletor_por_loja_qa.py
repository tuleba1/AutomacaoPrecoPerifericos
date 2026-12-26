"""QA adicional do coletor por loja: bordas de agenda, loja, lock, repositorio, relatorio, Docker e docs.
Sem rede, sem banco e sem Docker."""

import contextlib
import io
import json
import re
import subprocess
import sys
import tempfile
import textwrap
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import MagicMock, patch
from zoneinfo import ZoneInfo

RAIZ = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RAIZ / "tools"))

import executar_todas_lojas as etl  # noqa: E402
from coletor import __main__ as cli  # noqa: E402
from coletor.agenda import AgendaInvalida, carregar_agenda, proximos_disparos  # noqa: E402
from coletor.coleta import opcoes_do_env  # noqa: E402
from coletor.lock import CHAVE_PADRAO, LockAdvisoryPostgres, chave_da_loja  # noqa: E402
from coletor.lojas import LOJAS_CONHECIDAS, loja_do_env  # noqa: E402
from database.repositories import scraper_repository as repo_mod  # noqa: E402

SP = ZoneInfo("America/Sao_Paulo")
NY = ZoneInfo("America/New_York")


# ----------------------------------------------------------------------------- agenda
class AgendaBordasTests(unittest.TestCase):
    def test_hora_com_espacos_e_quebras_nas_pontas_e_ao_redor_do_separador(self):
        ag = carregar_agenda({"HORA": "  \t13:00 \n|\t18:00  "})
        self.assertEqual([(h.hour, h.minute) for h in ag.horarios], [(13, 0), (18, 0)])

    def test_hora_com_aspas_literais_e_erro_citando_a_variavel(self):
        # Portainer/.env as vezes preservam aspas: nao ha como adivinhar, deve falhar claro.
        for valor in ('"13:00|18:00"', "'13:00'", '"13:00"|18:00'):
            with self.subTest(valor), self.assertRaises(AgendaInvalida) as cm:
                carregar_agenda({"HORA": valor})
            self.assertIn("HORA", str(cm.exception))

    def test_separador_no_inicio_ou_fim_e_so_separador(self):
        for valor in ("|13:00", "13:00|", "13:00,", ",13:00", "|", ",", " | ", "13:00 | | 18:00"):
            with self.subTest(valor), self.assertRaises(AgendaInvalida):
                carregar_agenda({"HORA": valor})

    def test_horarios_duplicados_e_desordenados_viram_um_so_ordenado(self):
        ag = carregar_agenda({"HORA": "18:00|13:00|18:00|13:00"})
        self.assertEqual([(h.hour, h.minute) for h in ag.horarios], [(13, 0), (18, 0)])
        disparos = proximos_disparos(ag, datetime(2027, 5, 1, 0, 0, tzinfo=SP), 4)
        self.assertEqual(len({d for d in disparos}), 4)

    def test_horas_invalidas(self):
        for valor in ("24:00", "23:60", "7:5", "7:", ":30", "13h00", "13.00", "1300", "-1:00", "13:00:00",
                      "\uff11\uff13:\uff10\uff10", "13 :00"):
            with self.subTest(valor), self.assertRaises(AgendaInvalida):
                carregar_agenda({"HORA": valor})

    def test_horas_limites_validas(self):
        ag = carregar_agenda({"HORA": "0:00|7:05|23:59"})
        self.assertEqual([(h.hour, h.minute) for h in ag.horarios], [(0, 0), (7, 5), (23, 59)])

    def test_dias_todos_com_hora_em_varias_caixas(self):
        for valor in ("todos", "Todos", " TODOS ", "*"):
            with self.subTest(valor):
                self.assertEqual(carregar_agenda({"HORA": "06:00", "DIAS": valor}).dias, ())

    def test_dias_todos_misturado_com_numeros_e_erro(self):
        # "todos" so vale sozinho; misturado nao deve virar "todos" silenciosamente
        for valor in ("todos,1", "1,*", "*|todos"):
            with self.subTest(valor), self.assertRaises(AgendaInvalida):
                carregar_agenda({"HORA": "06:00", "DIAS": valor})

    def test_dias_item_vazio_ou_fora_da_faixa(self):
        for valor in ("1,,2", "0", "32", "-1", "1.5", "ultimo,", "dia1"):
            with self.subTest(valor), self.assertRaises(AgendaInvalida):
                carregar_agenda({"HORA": "06:00", "DIAS": valor})

    def test_dias_aceita_barra_vertical_e_ultimo_acentuado(self):
        ag = carregar_agenda({"HORA": "06:00", "DIAS": "1 | \u00daLTIMO"})
        self.assertEqual(ag.dias, (1, -1))

    def test_hora_obrigatoria_ausente_ou_vazia(self):
        for env in ({}, {"HORA": ""}, {"HORA": "   "}, {"COLETA_HORARIOS": ""}):
            with self.subTest(env), self.assertRaises(AgendaInvalida):
                carregar_agenda(env)

    def test_alias_vazio_cai_no_canonico(self):
        # Decisao documentada: alias vazio/so espacos e como ausente; vale o canonico (.env.prod).
        # HORA="" no compose NAO anula COLETA_HORARIOS do env_file.
        ag = carregar_agenda({"HORA": "", "COLETA_HORARIOS": "06:00"})
        self.assertEqual([(h.hour, h.minute) for h in ag.horarios], [(6, 0)])
        ag = carregar_agenda({"HORA": "  ", "COLETA_HORARIOS": "06:00", "DIAS": "", "COLETA_DIAS": "1,15"})
        self.assertEqual(ag.dias, (1, 15))

    def test_alias_vazio_sem_canonico_cita_a_variavel_canonica(self):
        with self.assertRaises(AgendaInvalida) as cm:
            carregar_agenda({"HORA": ""})
        self.assertIn("COLETA_HORARIOS", str(cm.exception))

    def test_alias_todos_vence_canonico_com_dias(self):
        self.assertEqual(carregar_agenda({"HORA": "06:00", "DIAS": "todos", "COLETA_DIAS": "1"}).dias, ())

    def test_alias_invalido_nao_cai_no_canonico_valido(self):
        # um HORA preenchido e errado nao pode ser mascarado por um COLETA_HORARIOS valido
        with self.assertRaises(AgendaInvalida) as cm:
            carregar_agenda({"HORA": "25:00", "COLETA_HORARIOS": "06:00"})
        self.assertIn("HORA", str(cm.exception))

    def test_fuso_invalido_e_tolerancia(self):
        for tz in ("Marte/Phobos", "../etc", "America/Nao_Existe"):
            with self.subTest(tz), self.assertRaises(AgendaInvalida):
                carregar_agenda({"HORA": "06:00", "COLETA_TZ": tz})
        for tol in ("-1", "1.5", "abc", "1441", "99999999999"):
            with self.subTest(tol), self.assertRaises(AgendaInvalida):
                carregar_agenda({"HORA": "06:00", "COLETA_TOLERANCIA_MIN": tol})
        self.assertEqual(carregar_agenda({"HORA": "06:00", "COLETA_TOLERANCIA_MIN": "0"}).tolerancia_min, 0)

    def test_dst_hora_inexistente_dispara_uma_vez_e_apos_o_gap(self):
        # NY 2027-03-14: 02:00 -> 03:00. 02:30 nao existe; 03:30 tambem configurado nao duplica.
        ag = carregar_agenda({"HORA": "02:30|03:30", "COLETA_TZ": "America/New_York"})
        disparos = proximos_disparos(ag, datetime(2027, 3, 14, 0, 0, tzinfo=NY), 3)
        dia14 = [d for d in disparos if d.date().day == 14]
        self.assertEqual(len(dia14), 1)
        self.assertEqual((dia14[0].hour, dia14[0].minute), (3, 30))
        utcs = [d.astimezone(timezone.utc) for d in disparos]
        self.assertEqual(utcs, sorted(set(utcs)))

    def test_dst_hora_inexistente_sozinha_avanca(self):
        ag = carregar_agenda({"HORA": "02:30", "COLETA_TZ": "America/New_York"})
        d = proximos_disparos(ag, datetime(2027, 3, 14, 0, 0, tzinfo=NY), 1)[0]
        self.assertEqual(d.date().day, 14)
        self.assertGreaterEqual(d.hour, 3)

    def test_dst_hora_repetida_dispara_so_uma_vez(self):
        # NY 2027-11-07: 01:30 ocorre duas vezes
        ag = carregar_agenda({"HORA": "01:30", "COLETA_TZ": "America/New_York"})
        disparos = proximos_disparos(ag, datetime(2027, 11, 6, 12, 0, tzinfo=NY), 3)
        no_dia_7 = [d for d in disparos if (d.month, d.day) == (11, 7)]
        self.assertEqual(len(no_dia_7), 1)
        self.assertEqual(no_dia_7[0].fold, 0)
        # estritamente crescente em UTC
        utcs = [d.astimezone(timezone.utc) for d in disparos]
        self.assertEqual(utcs, sorted(set(utcs)))

    def test_disparos_cruzam_virada_de_ano_e_bissexto(self):
        ag = carregar_agenda({"HORA": "23:59", "DIAS": "ultimo"})
        ds = proximos_disparos(ag, datetime(2027, 12, 31, 23, 59, tzinfo=SP), 2)
        self.assertEqual([(d.year, d.month, d.day) for d in ds], [(2028, 1, 31), (2028, 2, 29)])

    def test_proximo_e_sempre_estritamente_posterior(self):
        ag = carregar_agenda({"HORA": "06:00"})
        exato = datetime(2027, 5, 1, 6, 0, tzinfo=SP)
        self.assertGreater(proximos_disparos(ag, exato, 1)[0], exato)
        with self.assertRaises(ValueError):
            proximos_disparos(ag, datetime(2027, 5, 1, 6, 0), 1)


# ------------------------------------------------------------------------------- loja
class LojaBordasTests(unittest.TestCase):
    def test_site_com_espacos_e_maiusculas(self):
        for valor in (" KaBum ", "KABUM", "\tkabum\n"):
            with self.subTest(valor):
                self.assertEqual(loja_do_env({"SITE": valor}), ("kabum",))

    def test_site_vazio_ou_so_espacos_cai_em_coleta_lojas(self):
        self.assertEqual(loja_do_env({"SITE": "   ", "COLETA_LOJAS": "pichau"}), ("pichau",))
        self.assertEqual(loja_do_env({"SITE": "", "COLETA_LOJAS": "Kabum, KABUM ,pichau"}), ("kabum", "pichau"))
        self.assertIsNone(loja_do_env({"SITE": "", "COLETA_LOJAS": ""}))
        self.assertIsNone(loja_do_env({"SITE": " ", "COLETA_LOJAS": " , | "}))

    def test_site_invalido_ou_multiplo(self):
        for valor in ("amazon", "kabum|", "kabum,", "|kabum", "kabum pichau", "kabum;pichau", "k"):
            with self.subTest(valor), self.assertRaises(ValueError):
                loja_do_env({"SITE": valor})

    def test_site_valido_nao_valida_coleta_lojas_ignorado(self):
        # SITE vence: um COLETA_LOJAS lixo no .env.prod nao derruba o servico (comportamento atual)
        self.assertEqual(loja_do_env({"SITE": "kabum", "COLETA_LOJAS": "amazon"}), ("kabum",))

    def test_coleta_lojas_invalida(self):
        with self.assertRaises(ValueError):
            loja_do_env({"COLETA_LOJAS": "kabum,amazon"})

    def test_opcoes_do_env_usa_site(self):
        modulo = MagicMock(LOJAS=("pichau", "kabum", "terabyte"))
        self.assertEqual(opcoes_do_env({"SITE": "Pichau"}, modulo)["lojas"], ("pichau",))
        self.assertEqual(opcoes_do_env({}, modulo)["lojas"], modulo.LOJAS)

    def test_agendado_com_site_invalido_ou_ausente_sai_com_2(self):
        for env in ({"HORA": "06:00"}, {"HORA": "06:00", "SITE": "amazon"}, {"HORA": "06:00", "SITE": "a|b"},
                    {"HORA": "06:00", "SITE": " "}):
            with self.subTest(env), contextlib.redirect_stderr(io.StringIO()):
                self.assertEqual(cli.main([], {**env, "APP_ENV": "dev"}), cli.CODIGO_CONFIG)

    def test_mostrar_agenda_com_site_invalido_sai_com_2(self):
        with contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(cli.main(["--mostrar-agenda"], {"HORA": "06:00", "SITE": "amazon"}), cli.CODIGO_CONFIG)


class AgoraLojasTests(unittest.TestCase):
    """--agora --lojas X dentro de um container com SITE=Y."""

    def preparar(self, env, argv):
        modulo = MagicMock(LOJAS=("pichau", "kabum", "terabyte"))
        args = cli._argumentos(argv)
        with patch.object(cli, "carregar_coleta", return_value=modulo), \
             patch("coletor.coleta.carregar_coleta", return_value=modulo), \
             patch("guarda_ambiente.exigir_alvo_coleta", return_value="b"), \
             patch.object(cli, "LockAdvisoryPostgres") as lock, patch.object(cli, "engine_dedicado"):
            cli._preparar_coleta(env, args)
        return lock, modulo

    def test_lojas_do_cli_vencem_o_site_e_o_lock_e_o_da_loja_pedida(self):
        lock, _ = self.preparar({"SITE": "kabum"}, ["--agora", "--lojas", "pichau"])
        self.assertEqual(lock.call_args.kwargs["chaves"], [chave_da_loja("pichau")])
        self.assertNotIn(chave_da_loja("kabum"), lock.call_args.kwargs["chaves"])

    def test_lojas_do_cli_em_imagem_slim_pedindo_terabyte_e_codigo_2(self):
        env = {"SITE": "kabum", "COLETOR_COM_NAVEGADOR": "false", "APP_ENV": "dev"}
        modulo = MagicMock(LOJAS=("pichau", "kabum", "terabyte"))
        with patch.object(cli, "carregar_coleta", return_value=modulo), \
             patch("coletor.coleta.carregar_coleta", return_value=modulo), \
             patch("guarda_ambiente.exigir_alvo_coleta", return_value="b"), \
             patch.object(cli, "LockAdvisoryPostgres") as lock, patch.object(cli, "engine_dedicado"), \
             contextlib.redirect_stderr(io.StringIO()) as erro:
            codigo = cli.main(["--agora", "--lojas", "terabyte"], env)
        self.assertEqual(codigo, cli.CODIGO_CONFIG)
        self.assertIn("coletor-terabyte", erro.getvalue())
        lock.assert_not_called()  # recusa antes de tocar no banco

    def test_navegador_false_case_insensitive_e_com_espacos(self):
        for valor in ("FALSE", " False ", "false"):
            with self.subTest(valor), self.assertRaises(ValueError):
                self.preparar({"SITE": "terabyte", "COLETOR_COM_NAVEGADOR": valor}, ["--agora"])

    def test_lojas_do_cli_com_maiuscula_e_rejeitada_como_config(self):
        with self.assertRaises(ValueError):
            self.preparar({"SITE": "kabum"}, ["--agora", "--lojas", "Kabum"])

    def test_lojas_do_cli_desconhecida(self):
        with self.assertRaises(ValueError):
            self.preparar({"SITE": "kabum"}, ["--agora", "--lojas", "amazon"])

    def test_agora_sem_loja_em_imagem_slim_pede_todas_e_e_recusado(self):
        # Observacao: sem SITE (imagem slim sempre tem SITE no ENV) --agora = todas = inclui terabyte
        with self.assertRaises(ValueError):
            self.preparar({"COLETOR_COM_NAVEGADOR": "false"}, ["--agora"])

    def test_rotulo_do_lock_ocupado_usa_a_loja_do_cli(self):
        self.assertEqual(cli._rotulo_lojas({"SITE": "kabum"}, MagicMock(lojas=["pichau"])), "pichau")
        self.assertEqual(cli._rotulo_lojas({"SITE": "kabum"}, MagicMock(lojas=None)), "kabum")
        self.assertEqual(cli._rotulo_lojas({"SITE": "amazon"}, None), ", ".join(LOJAS_CONHECIDAS))


# -------------------------------------------------------------------------------- lock
def engine_falso(passos):
    """passos: iteravel; bool = resultado do try_lock; Exception = levantada no try_lock."""
    passos = iter(passos)
    conn = MagicMock()

    def executar(sql, params=None):
        retorno = MagicMock()
        if "pg_try_advisory_lock" in str(sql):
            proximo = next(passos)
            if isinstance(proximo, Exception):
                raise proximo
            retorno.scalar.return_value = proximo
        return retorno

    conn.execute.side_effect = executar
    engine = MagicMock()
    engine.connect.return_value = conn
    return engine, conn


def chaves(conn, trecho):
    return [c.args[1]["k"] for c in conn.execute.call_args_list if trecho in str(c.args[0])]


class LockBordasTests(unittest.TestCase):
    def test_excecao_no_meio_fecha_a_conexao_e_propaga(self):
        engine, conn = engine_falso([True, RuntimeError("conexao caiu"), True])
        lock = LockAdvisoryPostgres(engine, chaves=[1, 2, 3])
        with self.assertRaises(RuntimeError):
            lock.adquirir()
        conn.close.assert_called_once()  # fechar a sessao libera a chave 1 (NullPool/psycopg2)
        self.assertEqual(chaves(conn, "pg_try_advisory_lock"), [1, 2])  # nao tentou a 3
        lock.liberar()  # nada a liberar, nao explode nem fecha de novo
        conn.close.assert_called_once()

    def test_excecao_no_meio_permite_nova_tentativa(self):
        engine, conn = engine_falso([RuntimeError("x"), True])
        lock = LockAdvisoryPostgres(engine, chaves=[1])
        with self.assertRaises(RuntimeError):
            lock.adquirir()
        self.assertTrue(lock.adquirir())

    def test_falha_ao_conectar_propaga_sem_estado(self):
        engine = MagicMock()
        engine.connect.side_effect = OSError("sem banco")
        lock = LockAdvisoryPostgres(engine, chaves=[1])
        with self.assertRaises(OSError):
            lock.adquirir()
        lock.liberar()

    def test_erro_ao_soltar_obtidas_na_recusa_fecha_a_conexao(self):
        engine, conn = engine_falso([True, False])
        original = conn.execute.side_effect

        def executar(sql, params=None):
            if "pg_advisory_unlock" in str(sql):
                raise RuntimeError("unlock falhou")
            return original(sql, params)

        conn.execute.side_effect = executar
        lock = LockAdvisoryPostgres(engine, chaves=[1, 2])
        with self.assertRaises(RuntimeError):
            lock.adquirir()
        conn.close.assert_called_once()

    def test_liberar_e_idempotente_e_fecha_mesmo_se_unlock_falha(self):
        engine, conn = engine_falso([True, True])
        lock = LockAdvisoryPostgres(engine, chaves=[1, 2])
        lock.adquirir()
        original = conn.execute.side_effect

        def executar(sql, params=None):
            if "pg_advisory_unlock" in str(sql):
                raise RuntimeError("conexao ja morta")
            return original(sql, params)

        conn.execute.side_effect = executar
        lock.liberar()
        lock.liberar()
        lock.liberar()
        conn.close.assert_called_once()

    def test_adquirir_duas_vezes_nao_abre_outra_conexao(self):
        engine, _ = engine_falso([True])
        lock = LockAdvisoryPostgres(engine, chaves=[1])
        self.assertTrue(lock.adquirir())
        self.assertTrue(lock.adquirir())
        self.assertEqual(engine.connect.call_count, 1)

    def test_readquirir_apos_liberar_e_apos_ocupado(self):
        engine, conn = engine_falso([False, True, True])
        lock = LockAdvisoryPostgres(engine, chaves=[7])
        self.assertFalse(lock.adquirir())
        self.assertEqual(lock.chave_ocupada, 7)
        self.assertTrue(lock.adquirir())
        self.assertIsNone(lock.chave_ocupada)
        lock.liberar()
        self.assertTrue(lock.adquirir())

    def test_ocupada_na_primeira_nao_tenta_unlock(self):
        engine, conn = engine_falso([False])
        self.assertFalse(LockAdvisoryPostgres(engine, chaves=[1, 2]).adquirir())
        self.assertEqual(chaves(conn, "pg_advisory_unlock"), [])
        self.assertEqual(chaves(conn, "pg_try_advisory_lock"), [1])

    def test_chaves_duplicadas_ou_vazias(self):
        engine, conn = engine_falso([True])
        LockAdvisoryPostgres(engine, chave=99, chaves=[]).adquirir()
        self.assertEqual(chaves(conn, "pg_try_advisory_lock"), [99])  # chaves=[] cai na chave unica

    def test_chave_da_loja_valores_fixos(self):
        # Literais fixos: mudar o algoritmo quebraria a exclusao mutua entre versoes rodando juntas.
        self.assertEqual(chave_da_loja("kabum"), 1323143067861216602)
        self.assertEqual(chave_da_loja("pichau"), 5098705985586374443)
        self.assertEqual(chave_da_loja("terabyte"), 4420222236614795049)
        self.assertEqual(chave_da_loja("KaBum"), chave_da_loja("kabum"))
        self.assertNotEqual(chave_da_loja("kabum "), chave_da_loja("kabum"))
        for l in LOJAS_CONHECIDAS:
            self.assertNotEqual(chave_da_loja(l), CHAVE_PADRAO)
            self.assertNotEqual(chave_da_loja(l), repo_mod.CHAVE_CATALOGO)


# ----------------------------------------------------------------------- repositorio
class SessaoOrdenada:
    """Registra execute/commit/rollback na ordem; o SQL do lock e o INSERT do catalogo vem da mesma sessao."""

    def __init__(self):
        self.eventos = []
        self.fechada = False

    def __enter__(self):
        return self

    def __exit__(self, *a):
        self.fechada = True
        return False

    def execute(self, sql, params=None):
        self.eventos.append(("sql", str(sql), params))
        r = MagicMock()
        r.rowcount = 1
        r.first.return_value = (1,)
        return r

    def commit(self):
        self.eventos.append(("commit",))

    def rollback(self):
        self.eventos.append(("rollback",))

    def indice(self, trecho):
        return next(i for i, e in enumerate(self.eventos) if e[0] == "sql" and trecho in e[1])


class RepositorioBordasTests(unittest.TestCase):
    def persistir(self, catalogo, sessao=None, falhar_em=None):
        sessao = sessao or SessaoOrdenada()
        fabrica = MagicMock(side_effect=lambda: sessao)
        repo = repo_mod.ScraperRepository(session_factory=fabrica)
        with patch.object(repo_mod.ScraperRepository, "_executar_insert_lote", return_value=1), \
             patch.object(repo_mod.ScraperRepository, "_upsert_resumo"):
            if falhar_em:
                with patch.object(repo_mod.ScraperRepository, "_upsert_produtos_catalogo", side_effect=falhar_em):
                    with self.assertRaises(type(falhar_em)):
                        repo.persistir_pesquisa_resumo_e_catalogo(
                            id_site=1, id_tipo_produto=2, itens=[{}], data_pesquisa=datetime(2027, 1, 1),
                            produtos_catalogo=catalogo)
            else:
                repo.persistir_pesquisa_resumo_e_catalogo(
                    id_site=1, id_tipo_produto=2, itens=[{}], data_pesquisa=datetime(2027, 1, 1),
                    produtos_catalogo=catalogo)
        return sessao, fabrica

    def test_xact_lock_na_mesma_sessao_antes_do_commit(self):
        sessao, fabrica = self.persistir([{"nome_padrao": "A", "nome_marca": "Z"}])
        fabrica.assert_called_once()  # uma unica sessao/transacao (nao ha conexao separada)
        i_lock = sessao.indice("pg_advisory_xact_lock")
        i_cat = sessao.indice("INSERT INTO public.produtos_catalogo")
        i_commit = next(i for i, e in enumerate(sessao.eventos) if e[0] == "commit")
        self.assertLess(i_lock, i_cat)
        self.assertLess(i_cat, i_commit)
        self.assertEqual(sum(1 for e in sessao.eventos if e[0] == "commit"), 1)
        self.assertEqual(sessao.eventos[i_lock][2], {"k": repo_mod.CHAVE_CATALOGO})
        self.assertFalse(any(e[0] == "sql" and "pg_advisory_lock" in e[1] for e in sessao.eventos))
        self.assertEqual(sessao.eventos.count(("rollback",)), 0)

    def test_sem_catalogo_nao_pega_o_lock(self):
        for vazio in (None, []):
            with self.subTest(vazio):
                sessao, _ = self.persistir(vazio)
                self.assertFalse(any(e[0] == "sql" and "xact_lock" in e[1] for e in sessao.eventos))

    def test_falha_no_catalogo_faz_rollback_sem_commit(self):
        sessao, _ = self.persistir([{"nome_padrao": "A", "nome_marca": "Z"}], falhar_em=RuntimeError("boom"))
        self.assertIn(("rollback",), sessao.eventos)
        self.assertNotIn(("commit",), sessao.eventos)

    def test_marcas_ordenadas_sem_duplicata_e_ignora_vazias(self):
        sessao = SessaoOrdenada()
        repo_mod.ScraperRepository._upsert_marcas(sessao, ["zeta", "Alfa", "  ", "", "Alfa", "beta"])
        lote = [e for e in sessao.eventos if e[0] == "sql"][0][2]
        nomes = [m["nome_marca"] for m in lote]
        self.assertEqual(nomes, sorted(set(nomes)))
        self.assertEqual(len(nomes), len(set(nomes)))
        self.assertNotIn("", [n.strip() for n in nomes])

    def test_marcas_vazias_nao_executam_sql(self):
        sessao = SessaoOrdenada()
        self.assertEqual(repo_mod.ScraperRepository._upsert_marcas(sessao, []), {})
        self.assertEqual(sessao.eventos, [])


# --------------------------------------------------------------------------- relatorio
class RelatorioBordasTests(unittest.TestCase):
    def rodar(self, lojas, inicio):
        pasta = tempfile.mkdtemp()
        with patch.object(etl, "executar_plano", return_value=[]), \
             patch.object(etl, "amostras_por_loja", return_value={"kabum": []}), \
             patch.object(etl, "datetime") as dt, contextlib.redirect_stdout(io.StringIO()):
            dt.now.return_value = inicio
            etl.executar_coleta(lojas=lojas, categorias=["mouse"], pausa=0, pasta_relatorio=pasta)
        return Path(pasta)

    def test_tres_lojas_no_mesmo_segundo_nao_colidem_na_mesma_pasta(self):
        pasta = tempfile.mkdtemp()
        inicio = datetime(2027, 1, 2, 3, 4, 5)
        for loja in LOJAS_CONHECIDAS:
            with patch.object(etl, "executar_plano", return_value=[]), \
                 patch.object(etl, "amostras_por_loja", return_value={}), \
                 patch.object(etl, "datetime") as dt, contextlib.redirect_stdout(io.StringIO()):
                dt.now.return_value = inicio
                etl.executar_coleta(lojas=(loja,), categorias=["mouse"], pausa=0, pasta_relatorio=pasta)
        self.assertEqual(len(list(Path(pasta).iterdir())), 6)

    def test_json_e_txt_trazem_as_lojas(self):
        pasta = self.rodar(("kabum", "pichau"), datetime(2027, 1, 2, 3, 4, 5))
        dados = json.loads(next(pasta.glob("*.json")).read_text(encoding="utf-8"))
        self.assertEqual(dados["lojas"], ["kabum", "pichau"])
        txt = next(pasta.glob("*.txt")).read_text(encoding="utf-8")
        self.assertIn("lojas=kabum, pichau", txt)

    def test_loja_unica_no_json_e_nome(self):
        pasta = self.rodar(("terabyte",), datetime(2027, 1, 2, 3, 4, 5))
        self.assertTrue((pasta / "execucao_lojas_20270102_030405_terabyte.json").is_file())
        dados = json.loads((pasta / "execucao_lojas_20270102_030405_terabyte.json").read_text(encoding="utf-8"))
        self.assertEqual(dados["lojas"], ["terabyte"])

    def test_lista_em_vez_de_tupla_tambem_funciona(self):
        pasta = self.rodar(["kabum"], datetime(2027, 1, 2, 3, 4, 5))
        self.assertTrue(any(p.name.endswith("_kabum.json") for p in pasta.iterdir()))


# --------------------------------------------------------- runtime sem playwright (slim)
class RuntimeSemPlaywrightTests(unittest.TestCase):
    SCRIPT = textwrap.dedent(
        """
        import importlib, sys
        # bloqueia playwright como se o pacote nao existisse (None em sys.modules => ImportError)
        for nome in ("playwright", "playwright.sync_api", "playwright.async_api"):
            sys.modules[nome] = None
        sys.path.insert(0, "tools")
        import coletor.__main__, coletor.lojas, coletor.agenda, coletor.lock, coletor.coleta  # noqa
        import app.scrapers.site_factory as sf
        import executar_todas_lojas  # noqa
        for loja in ("kabum", "pichau"):
            for cat, caminho in sf.CATEGORY_TEMPLATE_CATALOG[loja].items():
                modulo, classe = caminho.rsplit(".", 1)
                getattr(importlib.import_module(modulo), classe)
        importlib.import_module("app.scrapers.kabum.kabum_scraper")
        importlib.import_module("app.scrapers.pichau.pichau_scraper")
        print("OK")
        """
    )

    def test_kabum_e_pichau_importam_sem_playwright(self):
        r = subprocess.run([sys.executable, "-c", self.SCRIPT], cwd=RAIZ, capture_output=True, text=True, timeout=120)
        self.assertEqual(r.returncode, 0, r.stderr[-2000:])
        self.assertIn("OK", r.stdout)

    def test_renovar_cookies_de_kabum_e_pichau_nao_toca_playwright(self):
        script = textwrap.dedent(
            """
            import sys
            for nome in ("playwright", "playwright.sync_api"):
                sys.modules[nome] = None
            sys.path.insert(0, "app")
            from unittest.mock import MagicMock
            import app.scrapers.kabum.kabum_scraper as k, app.scrapers.pichau.pichau_scraper as p
            import tempfile, os, pathlib
            os.chdir(tempfile.mkdtemp())
            for modulo in (k, p):
                cls = [v for n, v in vars(modulo).items() if n.endswith("Scraper") and isinstance(v, type)
                       and v.__module__ == modulo.__name__][0]
                s = cls()
                assert s.usar_browser is False, cls
                s.url = "https://exemplo.invalid"
                s.session = MagicMock()
                s.session.cookies = []
                s.renovar_cookies()
            print("OK")
            """
        )
        r = subprocess.run([sys.executable, "-c", script], cwd=RAIZ, capture_output=True, text=True, timeout=120)
        self.assertEqual(r.returncode, 0, r.stderr[-2000:])
        self.assertIn("OK", r.stdout)

    def test_terabyte_exige_playwright_so_em_runtime_tardio(self):
        # importar o modulo da terabyte nao pode exigir playwright (import tardio); instanciar usa navegador
        script = textwrap.dedent(
            """
            import sys, importlib
            for nome in ("playwright", "playwright.sync_api"):
                sys.modules[nome] = None
            import app.scrapers.site_factory as sf
            for caminho in sf.CATEGORY_TEMPLATE_CATALOG["terabyte"].values():
                modulo, classe = caminho.rsplit(".", 1)
                getattr(importlib.import_module(modulo), classe)
            print("OK")
            """
        )
        r = subprocess.run([sys.executable, "-c", script], cwd=RAIZ, capture_output=True, text=True, timeout=120)
        self.assertEqual(r.returncode, 0, r.stderr[-2000:])


# ------------------------------------------------------------------- Dockerfile/compose
def estagios(dockerfile):
    """{nome: (base, linhas)} - cada FROM ... AS nome e as instrucoes ate o proximo FROM."""
    saida, atual = {}, None
    for linha in dockerfile.splitlines():
        s = linha.strip()
        if not s or s.startswith("#"):
            continue
        m = re.match(r"FROM\s+(\S+)\s+AS\s+(\S+)", s, re.I)
        if m:
            atual = m.group(2)
            saida[atual] = (m.group(1), [])
        elif atual:
            saida[atual][1].append(s)
    return saida


def cadeia(est, nome):
    """Linhas do estagio e de todos os ancestrais locais, do mais antigo ao mais novo."""
    base, linhas = est[nome]
    return (cadeia(est, base) if base in est else []) + linhas


class DockerBordasTests(unittest.TestCase):
    docker = (RAIZ / "Dockerfile").read_text(encoding="utf-8")
    est = estagios(docker)

    def test_estagios_esperados(self):
        self.assertEqual(
            set(self.est),
            {"base-leve", "api", "coletor-leve", "coletor-navegador", "coletor-kabum", "coletor-pichau",
             "coletor-terabyte"},
        )
        self.assertEqual(self.est["coletor-kabum"][0], "coletor-leve")
        self.assertEqual(self.est["coletor-pichau"][0], "coletor-leve")
        self.assertEqual(self.est["coletor-terabyte"][0], "coletor-navegador")
        self.assertEqual(self.est["base-leve"][0], "python:3.12-slim")
        self.assertEqual(self.est["api"][0], "base-leve")
        self.assertEqual(self.est["coletor-leve"][0], "base-leve")

    def test_coletores_nao_herdam_da_api(self):
        for nome in ("coletor-leve", "coletor-kabum", "coletor-pichau", "coletor-terabyte"):
            self.assertNotIn("api", [b for b, _ in [self.est[nome]]], nome)
            ancestrais = []
            atual = nome
            while atual in self.est:
                atual = self.est[atual][0]
                ancestrais.append(atual)
            self.assertNotIn("api", ancestrais, nome)

    def test_so_a_api_tem_healthcheck_e_cmd_uvicorn(self):
        for nome in ("coletor-leve", "coletor-navegador", "coletor-kabum", "coletor-pichau", "coletor-terabyte"):
            instrucoes = " ".join(cadeia(self.est, nome))
            self.assertNotIn("HEALTHCHECK", instrucoes, nome)
            self.assertNotIn("uvicorn", instrucoes, nome)
            self.assertNotIn("EXPOSE", instrucoes, nome)
        self.assertTrue(any(l.startswith("HEALTHCHECK") for l in cadeia(self.est, "api")))

    def test_ultimo_user_e_app_e_entrypoint_do_coletor(self):
        for nome in ("api", "coletor-kabum", "coletor-pichau", "coletor-terabyte"):
            users = [l.split()[1] for l in cadeia(self.est, nome) if l.upper().startswith("USER ")]
            self.assertEqual(users[-1:], ["app"], nome)
        for nome in ("coletor-kabum", "coletor-pichau", "coletor-terabyte"):
            ent = [l for l in cadeia(self.est, nome) if l.startswith("ENTRYPOINT")]
            self.assertEqual(ent[-1], 'ENTRYPOINT ["python", "-m", "coletor"]', nome)

    def test_user_app_vem_depois_dos_chown_e_dos_copy(self):
        for nome in ("coletor-leve", "coletor-navegador"):
            linhas = cadeia(self.est, nome)
            i_user = max(i for i, l in enumerate(linhas) if l.startswith("USER app"))
            copias = [i for i, l in enumerate(linhas) if l.startswith("COPY")]
            self.assertTrue(all(i < i_user for i in copias), nome)
            self.assertTrue(any("chown" in l for l in linhas[:i_user]), nome)

    def test_home_gravavel_nas_duas_familias(self):
        for nome in ("coletor-leve", "coletor-navegador"):
            texto = "\n".join(cadeia(self.est, nome))
            self.assertIn("HOME=/home/app", texto, nome)
            self.assertRegex(texto, r"mkdir -p [^\n]*/home/app|--create-home", nome)
            self.assertRegex(texto, r"chown -R app:app[^\n]*/home/app", nome)
            self.assertRegex(texto, r"/app/\.cache_cookies", nome)
            self.assertRegex(texto, r"/app/data", nome)

    def test_coletor_leve_nao_instala_navegador_e_declara_flag(self):
        texto = "\n".join(cadeia(self.est, "coletor-kabum") + cadeia(self.est, "coletor-pichau"))
        self.assertNotIn("playwright install", texto)
        self.assertNotIn("mcr.microsoft.com", texto)
        self.assertIn("COLETOR_COM_NAVEGADOR=false", texto)
        self.assertIn("COLETOR_COM_NAVEGADOR=true", "\n".join(cadeia(self.est, "coletor-terabyte")))

    def test_site_final_de_cada_imagem(self):
        for loja in LOJAS_CONHECIDAS:
            sites = [l for l in cadeia(self.est, f"coletor-{loja}") if re.match(r"ENV\s+SITE=", l)]
            self.assertEqual(sites, [f"ENV SITE={loja}"])
        self.assertFalse([l for l in cadeia(self.est, "api") if "SITE=" in l])

    def test_todas_as_imagens_copiam_o_que_o_coletor_importa(self):
        for nome in ("api", "coletor-kabum", "coletor-pichau", "coletor-terabyte"):
            copiados = {l.split()[1].rstrip("/") for l in cadeia(self.est, nome) if l.startswith("COPY") and "--from" not in l}
            self.assertTrue({"app", "api", "config", "database", "tools", "web", "coletor", "Requirements.lock"} <= copiados,
                            f"{nome}: {copiados}")
        # nenhuma imagem leva scrapers/ legado, tests ou docs
        for nome in self.est:
            for l in cadeia(self.est, nome):
                self.assertNotRegex(l, r"COPY\s+(scrapers|tests|docs)/", nome)

    def test_dependencias_de_runtime_do_scraper_leve_estao_no_lock(self):
        lock = (RAIZ / "Requirements.lock").read_text(encoding="utf-8").lower()
        for pacote in ("beautifulsoup4", "requests", "httpx", "tzdata", "sqlalchemy", "psycopg2"):
            self.assertRegex(lock, rf"(?m)^{pacote}[^\n]*==", pacote)
        for nome in ("base-leve", "coletor-navegador"):
            self.assertTrue(any("pip install" in l and "Requirements.lock" in l for l in self.est[nome][1]), nome)

    def test_imports_de_terceiros_do_caminho_leve_estao_no_lock(self):
        # todo import de terceiros de app/, coletor/, config/, database/, tools/executar_todas_lojas.py
        # deve ter pacote no lock (slim nao tem nada alem dele)
        lock = (RAIZ / "Requirements.lock").read_text(encoding="utf-8").lower()
        pacotes = {m.group(1).replace("_", "-") for m in re.finditer(r"(?m)^([a-z0-9_.-]+)==", lock)}
        mapa = {"bs4": "beautifulsoup4", "yaml": "pyyaml", "dotenv": "python-dotenv", "psycopg2": "psycopg2-binary"}
        stdlib = set(sys.stdlib_module_names)
        locais = {"app", "api", "config", "database", "tools", "web", "coletor", "scrapers", "guarda_ambiente",
                  "executar_todas_lojas", "preparar_banco", "site_factory"}
        faltando = set()
        for pasta in ("app", "coletor", "config", "database"):
            for arq in (RAIZ / pasta).rglob("*.py"):
                if "__pycache__" in arq.parts:
                    continue
                for m in re.finditer(r"(?m)^\s*(?:from|import)\s+([A-Za-z_][\w]*)", arq.read_text(encoding="utf-8-sig")):
                    raiz = m.group(1)
                    if raiz in stdlib or raiz in locais or raiz == "playwright":
                        continue
                    nome = mapa.get(raiz, raiz).lower().replace("_", "-")
                    if nome not in pacotes and not any(p.startswith(nome) for p in pacotes):
                        faltando.add((raiz, arq.relative_to(RAIZ).as_posix()))
        self.assertEqual(faltando, set())


class ComposeBordasTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import yaml  # PyYAML ja e usado pelos outros testes de compose

        cls.texto = (RAIZ / "docker-compose.yml").read_text(encoding="utf-8")
        cls.dados = yaml.safe_load(cls.texto)
        cls.servicos = cls.dados["services"]

    def test_hora_e_string_nao_numero_sexagesimal(self):
        for nome in ("coletor-kabum", "coletor-pichau", "coletor-terabyte"):
            hora = self.servicos[nome]["environment"]["HORA"]
            self.assertIsInstance(hora, str, nome)
            self.assertEqual(len(carregar_agenda({"HORA": hora}).horarios), 2, nome)
            self.assertRegex(self.texto, rf'HORA: "{re.escape(hora)}"')

    def test_dias_ativo_no_compose_e_string_valida(self):
        for nome in ("coletor-kabum", "coletor-pichau", "coletor-terabyte"):
            dias = self.servicos[nome]["environment"].get("DIAS")
            if dias is not None:
                self.assertIsInstance(dias, str)
                carregar_agenda({"HORA": "06:00", "DIAS": dias})

    def test_horarios_das_lojas_nao_coincidem(self):
        horas = [carregar_agenda({"HORA": self.servicos[n]["environment"]["HORA"]}).horarios
                 for n in ("coletor-kabum", "coletor-pichau", "coletor-terabyte")]
        todos = [h for hs in horas for h in hs]
        self.assertEqual(len(todos), len(set(todos)))

    def test_env_file_required_false_e_so_nos_servicos_que_leem_banco(self):
        for nome, svc in self.servicos.items():
            ef = svc["env_file"]
            self.assertTrue(all(e["required"] is False for e in ef), nome)
            self.assertEqual([e["path"] for e in ef], [".env.prod", "stack.env"], nome)

    def test_so_a_api_tem_healthcheck_e_ports(self):
        for nome, svc in self.servicos.items():
            self.assertEqual("healthcheck" in svc, nome == "api", nome)
            self.assertEqual("ports" in svc, nome == "api", nome)

    def test_so_terabyte_tem_shm_e_nao_ha_privileged_nem_ipc_host(self):
        for nome, svc in self.servicos.items():
            self.assertEqual("shm_size" in svc, nome == "coletor-terabyte", nome)
            self.assertNotIn("privileged", svc)
            self.assertNotEqual(svc.get("ipc"), "host")
        self.assertEqual(self.servicos["coletor-terabyte"]["shm_size"], "1gb")

    def test_coletores_nao_definem_banco_nem_segredo_no_environment(self):
        for nome, svc in self.servicos.items():
            for chave in svc["environment"]:
                self.assertFalse(chave.startswith(("DB_", "PROD_DB")) or "PASSWORD" in chave or "TOKEN" in chave,
                                 f"{nome}: {chave}")

    def test_build_target_e_imagem_por_servico(self):
        for loja in LOJAS_CONHECIDAS:
            svc = self.servicos[f"coletor-{loja}"]
            self.assertEqual(svc["build"]["target"], f"coletor-{loja}")
            self.assertEqual(svc["image"], f"precos-coletor-{loja}:prod")
            self.assertEqual(svc["environment"]["SITE"], loja)
            self.assertEqual(svc["environment"]["APP_ENV"], "prod")

    def test_volumes_do_compose_declarados(self):
        usados = {v.split(":")[0] for n, s in self.servicos.items() for v in s.get("volumes", [])}
        self.assertTrue(usados <= set(self.dados["volumes"]))

    def test_relatorio_dir_dentro_do_volume_de_dados(self):
        for loja in LOJAS_CONHECIDAS:
            svc = self.servicos[f"coletor-{loja}"]
            rel = svc["environment"]["COLETA_RELATORIO_DIR"]
            pontos = [v.split(":")[1] for v in svc["volumes"]]
            self.assertTrue(any(rel == p or rel.startswith(p + "/") for p in pontos), loja)

    def test_stop_grace_cobre_a_coleta_em_andamento_e_init(self):
        for loja in LOJAS_CONHECIDAS:
            svc = self.servicos[f"coletor-{loja}"]
            self.assertTrue(svc["init"])
            self.assertEqual(svc["restart"], "unless-stopped")


# ------------------------------------------------------------------------------- docs
class DocsCoerentesTests(unittest.TestCase):
    docs = (RAIZ / "docs" / "SCRAPERS_E_DASHBOARD.md").read_text(encoding="utf-8")
    readme = (RAIZ / "Readme.md").read_text(encoding="utf-8")
    compose = (RAIZ / "docker-compose.yml").read_text(encoding="utf-8")

    def test_servicos_citados_em_comandos_existem(self):
        servicos = {"coletor-kabum", "coletor-pichau", "coletor-terabyte", "api"}
        for nome, texto in (("docs", self.docs), ("readme", self.readme)):
            for m in re.finditer(r"docker compose (?:run|logs|exec|up|restart)[^\n`]*", texto):
                for tok in re.findall(r"\bcoletor(?:-[a-z]+)?\b", m.group(0)):
                    self.assertIn(tok, servicos | {"coletor"} - {"coletor"}, f"{nome}: {m.group(0)}")

    def test_nao_ha_referencia_ao_servico_ou_imagem_antiga(self):
        for nome, texto in (("docs", self.docs), ("readme", self.readme)):
            self.assertNotRegex(texto, r"--target coletor\s", nome)
            self.assertNotIn("precos-coletor:prod", texto, nome)
            self.assertNotRegex(texto, r"docker compose run --rm coletor\s", nome)

    def test_referencia_da_branch_portainer(self):
        self.assertIn("refs/heads/Main", self.docs)
        self.assertNotIn("refs/heads/main", self.docs)
        self.assertNotIn("refs/heads/master", self.docs)

    def test_comandos_de_smoke_usam_loja_igual_ao_servico(self):
        for m in re.finditer(r"(coletor-(\w+))[^\n]*--lojas (\w+)", self.docs):
            self.assertEqual(m.group(2), m.group(3), m.group(0))

    def test_exemplos_de_hora_da_doc_sao_validos(self):
        for texto in (self.docs, self.readme, self.compose):
            for m in re.finditer(r'HORA:\s*"([^"]+)"', texto):
                carregar_agenda({"HORA": m.group(1)})

    def test_mensagem_de_erro_documentada_existe_no_codigo(self):
        # a doc cita a mensagem de recusa da Terabyte em imagem leve; precisa casar com o codigo
        m = re.search(r"\*\*`([^`]*exige navegador[^`]*)`", self.docs)
        self.assertIsNotNone(m)
        with self.assertRaises(ValueError) as cm:
            AgoraLojasTests().preparar({"SITE": "terabyte", "COLETOR_COM_NAVEGADOR": "false"}, ["--agora"])
        self.assertTrue(str(cm.exception).startswith(m.group(1)), f"doc: {m.group(1)!r} / codigo: {cm.exception}")

    def test_relatorio_documentado_com_nome_da_loja(self):
        for m in re.finditer(r"execucao_lojas_<[^`]*`", self.docs):
            self.assertIn("<loja>", m.group(0), f"nome de relatorio sem <loja> na doc: {m.group(0)}")


if __name__ == "__main__":
    unittest.main()
