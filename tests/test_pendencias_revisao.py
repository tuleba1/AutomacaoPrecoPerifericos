"""Pendencias da revisao do Docker PROD: API valida alvo, lock/agendador resilientes, trava de docker,
encerramento entre lojas, keepalives e documentacao. Sem rede, sem banco, sem sleep real."""

import contextlib
import io
import os
import re
import sys
import unittest
from datetime import datetime, timedelta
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
from api import main as api_main  # noqa: E402
from config.ambiente import AmbienteInvalido, validar_alvo  # noqa: E402
from coletor import __main__ as cli  # noqa: E402
from coletor import agendador  # noqa: E402
from coletor import lock as lock_mod  # noqa: E402
from coletor.agenda import Agenda, parse_dias, parse_horarios  # noqa: E402

try:
    from fastapi.testclient import TestClient
except Exception:  # httpx ausente
    TestClient = None

SP = ZoneInfo("America/Sao_Paulo")
SENHA = "S3nh@Secreta"
SCRIPTS = (preparar_banco, inserir_sites, inserir_tipos_produto,
           migrar_historico_precos, migrar_tipos_produto_categoria)
PROD = {"APP_ENV": "prod", "PROD_DB_NAME": "pcprice_prod", "PROD_DB_HOST": "db.interno"}
PROD_DOCKER = {**PROD, "APP_CONTEXTO": "docker"}


def motor(banco, host="db.interno"):
    return SimpleNamespace(url=SimpleNamespace(database=banco, host=host, password=SENHA, drivername="postgresql+psycopg2"))


@contextlib.contextmanager
def ambiente(env):
    limpo = {k: v for k, v in os.environ.items()
             if k not in ("APP_ENV", "PROD_DB_NAME", "PROD_DB_HOST", "APP_CONTEXTO")}
    with patch.dict(os.environ, {**limpo, **env}, clear=True):
        yield


# ------------------------------------------------------------------ 1. API valida o alvo
class ApiAlvoTests(unittest.TestCase):
    def test_prod_alvo_errado_falha_sem_senha(self):
        for banco, host in (("pcprice_Dev", "db.interno"), ("outro", "db.interno"), ("pcprice_prod", "outro.host")):
            with self.subTest(banco=banco, host=host):
                with self.assertRaises(AmbienteInvalido) as cm:
                    api_main.validar_alvo_do_banco(PROD_DOCKER, motor(banco, host))
                self.assertNotIn(SENHA, str(cm.exception))

    def test_prod_alvo_certo_passa(self):
        api_main.validar_alvo_do_banco(PROD_DOCKER, motor("pcprice_prod"))

    def test_dev_nao_valida(self):
        api_main.validar_alvo_do_banco({"APP_ENV": "dev"}, motor("qualquer_banco"))
        api_main.validar_alvo_do_banco({}, motor("qualquer_banco"))

    @unittest.skipIf(TestClient is None, "httpx ausente")
    def test_startup_prod_com_alvo_errado_nao_sobe(self):
        with ambiente(PROD_DOCKER), patch.object(api_main, "engine", motor("pcprice_Dev")), \
             self.assertLogs("api", "ERROR") as logs:
            with self.assertRaises(AmbienteInvalido):
                with TestClient(api_main.criar_app(False)):
                    pass
        self.assertNotIn(SENHA, "\n".join(logs.output))

    @unittest.skipIf(TestClient is None, "httpx ausente")
    def test_startup_prod_com_alvo_certo_sobe(self):
        with ambiente(PROD_DOCKER), patch.object(api_main, "engine", motor("pcprice_prod")):
            with TestClient(api_main.criar_app(False)) as client:
                self.assertEqual(client.get("/api/saude").json(), {"status": "ok"})

    @unittest.skipIf(TestClient is None, "httpx ausente")
    def test_startup_dev_sobe_sem_validar(self):
        with ambiente({"APP_ENV": "dev"}), patch.object(api_main, "engine", motor("qualquer")):
            with TestClient(api_main.criar_app(False)) as client:
                self.assertEqual(client.get("/api/saude").status_code, 200)


# ------------------------------------------------------------------ 2. lock fora do try
def agenda(dias="10", horarios="06:00,07:00", tolerancia=15):
    return Agenda(tuple(parse_dias(dias)), tuple(parse_horarios(horarios)), SP, tolerancia)


class LockQuebraUmaVez:
    def __init__(self):
        self.chamadas = 0
        self.eventos = []

    def adquirir(self):
        self.chamadas += 1
        self.eventos.append("adquirir")
        if self.chamadas == 1:
            raise ConnectionError("banco fora do ar")
        return True

    def liberar(self):
        self.eventos.append("liberar")


class AdquirirFalhaTests(unittest.TestCase):
    def test_executar_uma_coleta_nao_propaga_e_nao_coleta(self):
        lock = MagicMock()
        lock.adquirir.side_effect = ConnectionError("banco fora do ar")
        coleta = MagicMock(return_value=0)
        with self.assertLogs("coletor", "ERROR") as logs:
            self.assertIsNone(agendador.executar_uma_coleta(coleta, lock))
        coleta.assert_not_called()
        lock.liberar.assert_not_called()
        self.assertTrue(any("banco indisponivel" in l for l in logs.output))

    def test_loop_segue_para_o_proximo_disparo(self):
        agora = [datetime(2026, 5, 10, 5, 59, tzinfo=SP)]
        esperas = []

        def esperar(seg):
            esperas.append(seg)
            self.assertLess(len(esperas), 500, "orcamento de iteracoes estourado (possivel loop)")
            agora[0] += timedelta(seconds=seg)
            return False

        class Parada:
            def __init__(self):
                self.ligada = False

            def set(self):
                self.ligada = True

            def is_set(self):
                return self.ligada

        parar, momentos = Parada(), []

        def coleta():
            momentos.append(agora[0])
            parar.set()
            return 0

        lock = LockQuebraUmaVez()
        with self.assertLogs("coletor", "DEBUG"):
            agendador.executar_loop(agenda(), coleta, lock, lambda: agora[0], esperar, parar)
        self.assertEqual(lock.eventos, ["adquirir", "adquirir", "liberar"])
        self.assertEqual(len(momentos), 1)
        self.assertGreaterEqual(momentos[0], datetime(2026, 5, 10, 7, 0, tzinfo=SP))  # 2o disparo (07:00)


class AgoraAdquirirFalhaTests(unittest.TestCase):
    def test_agora_erro_ao_adquirir_codigo_1_com_mensagem(self):
        lock = MagicMock()
        lock.adquirir.side_effect = ConnectionError("banco fora do ar")
        coleta = MagicMock()
        with patch.object(cli, "_preparar_coleta", return_value=(coleta, lock, MagicMock())):
            erro = io.StringIO()
            with contextlib.redirect_stderr(erro), self.assertLogs("coletor", "ERROR"):
                codigo = cli.main(["--agora"], {})
        self.assertEqual(codigo, 1)
        self.assertNotEqual(codigo, cli.CODIGO_LOCK_OCUPADO)
        self.assertIn("lock", erro.getvalue())
        coleta.assert_not_called()
        lock.liberar.assert_not_called()


# ------------------------------------------------------------------ 4. trava docker em coleta/preparacao
class TravaDockerTests(unittest.TestCase):
    def _coleta(self, env, **kw):
        with ambiente(env), patch.object(guarda_ambiente, "engine", motor("pcprice_prod")):
            return guarda_ambiente.exigir_alvo_coleta(**kw)

    def test_coleta_prod_fora_do_docker_aborta(self):
        with self.assertRaises(SystemExit) as cm:
            self._coleta(PROD)
        self.assertIn("APP_CONTEXTO=docker", str(cm.exception))
        self.assertIn("--permitir-fora-docker", str(cm.exception))

    def test_coleta_prod_com_docker_ou_escape_passa(self):
        self.assertEqual(self._coleta(PROD_DOCKER), "pcprice_prod")
        self.assertEqual(self._coleta(PROD, permitir_fora_docker=True), "pcprice_prod")

    def test_coleta_dev_nao_exige_docker(self):
        with ambiente({"APP_ENV": "dev"}), patch.object(guarda_ambiente, "engine", motor("pcprice_Dev")):
            self.assertEqual(guarda_ambiente.exigir_alvo_coleta(), "pcprice_Dev")

    def preparar(self, env, *args, **kw):
        with ambiente(env), patch.object(guarda_ambiente, "engine", motor("pcprice_prod")), \
             contextlib.redirect_stdout(io.StringIO()):
            return guarda_ambiente.exigir_alvo_preparacao(*args, **kw)

    def test_preparacao_prod_fora_do_docker_aborta_mesmo_confirmando(self):
        with self.assertRaises(SystemExit) as cm:
            self.preparar(PROD, "pcprice_prod")
        self.assertIn("--permitir-fora-docker", str(cm.exception))

    def test_preparacao_prod_escape_e_docker(self):
        self.assertEqual(self.preparar(PROD, "pcprice_prod", permitir_fora_docker=True), ("pcprice_prod", True))
        self.assertEqual(self.preparar(PROD_DOCKER, "pcprice_prod"), ("pcprice_prod", True))

    def test_simular_continua_permitido_fora_do_docker(self):
        self.assertEqual(self.preparar(PROD, None, simular=True), ("pcprice_prod", True))

    def test_escape_nao_dispensa_confirmacao_nem_alvo(self):
        with self.assertRaises(SystemExit):
            self.preparar(PROD, None, permitir_fora_docker=True)
        with ambiente(PROD), patch.object(guarda_ambiente, "engine", motor("pcprice_Dev")), self.assertRaises(SystemExit):
            guarda_ambiente.exigir_alvo_coleta(permitir_fora_docker=True)

    def test_scripts_de_preparacao_repassam_o_escape(self):
        for modulo in SCRIPTS:
            with self.subTest(modulo.__name__):
                with ambiente(PROD), patch.object(guarda_ambiente, "engine", motor("pcprice_prod")), \
                     patch("database.connection.SessionLocal") as sessao, \
                     contextlib.redirect_stdout(io.StringIO()), self.assertRaises(SystemExit) as cm:
                    modulo.main(["--confirmar-banco", "pcprice_prod"])
                self.assertIn("--permitir-fora-docker", str(cm.exception))
                sessao.assert_not_called()
                with ambiente(PROD), patch.object(guarda_ambiente, "engine", motor("pcprice_prod")), \
                     patch("database.connection.SessionLocal") as sessao, \
                     contextlib.redirect_stdout(io.StringIO()):
                    self.assertEqual(modulo.main(["--simular"]), 0)  # simular fora do docker
                sessao.assert_not_called()

    def test_cli_coleta_tem_a_flag_e_repassa(self):
        args = etl._argumentos(["--permitir-fora-docker", "--pausa", "0"])
        self.assertTrue(args.permitir_fora_docker)
        for argv, esperado in (([], False), (["--permitir-fora-docker"], True), (["--dry-run"], True)):
            with self.subTest(argv), patch("guarda_ambiente.exigir_alvo_coleta", return_value="x") as guarda, \
                 patch.object(etl, "descobrir_categorias", return_value=["mouse"]), \
                 patch.object(etl, "executar_coleta", return_value=([], 0)), \
                 contextlib.redirect_stdout(io.StringIO()):
                etl.main(["--lojas", "kabum", "--pausa", "0", *argv])
            guarda.assert_called_once_with(permitir_fora_docker=esperado)


# ------------------------------------------------------------------ 5. PROD_DB_HOST
class ProdHostTests(unittest.TestCase):
    def test_sem_host_apenas_avisa(self):
        with self.assertLogs("config.ambiente", "WARNING") as logs:
            validar_alvo("prod", "pcprice_prod", "qualquer", {"PROD_DB_NAME": "pcprice_prod"})
        self.assertIn("PROD_DB_HOST", logs.output[0])

    def test_com_host_nao_avisa(self):
        with self.assertNoLogs("config.ambiente", "WARNING"):
            validar_alvo("prod", "pcprice_prod", "db.interno", PROD)

    def test_change_me_e_invalido(self):
        for env, trecho in (
            ({"PROD_DB_NAME": "pcprice_prod", "PROD_DB_HOST": "CHANGE_ME"}, "PROD_DB_HOST"),
            ({"PROD_DB_NAME": "pcprice_prod", "PROD_DB_HOST": " change_me "}, "PROD_DB_HOST"),
            ({"PROD_DB_NAME": "CHANGE_ME", "PROD_DB_HOST": "db"}, "PROD_DB_NAME"),
        ):
            with self.subTest(env), self.assertRaises(AmbienteInvalido) as cm:
                validar_alvo("prod", "CHANGE_ME" if "NAME" in trecho else "pcprice_prod", "CHANGE_ME", env)
            self.assertIn(trecho, str(cm.exception))
            self.assertIn("CHANGE_ME", str(cm.exception))


# ------------------------------------------------------------------ 6. encerrar entre lojas
def falso_executar(chamadas):
    def f(loja, categoria):
        chamadas.append((loja, categoria))
        return {**etl._linha_base(loja, categoria), "status": "sucesso", "duracao_s": 0.0}
    return f


class EncerrarEntreLojasTests(unittest.TestCase):
    def test_sem_callback_comportamento_igual(self):
        chamadas = []
        with patch.object(etl.time, "sleep"):
            linhas = etl.executar_plano(["kabum", "pichau"], ["mouse", "ssd"], 0, falso_executar(chamadas))
        self.assertEqual(len(chamadas), 4)
        self.assertTrue(all(l["status"] == "sucesso" for l in linhas))

    def test_restantes_viram_pulado_encerrando(self):
        chamadas = []
        executadas = falso_executar(chamadas)
        with patch.object(etl.time, "sleep"):
            linhas = etl.executar_plano(
                ["kabum", "pichau"], ["mouse", "ssd"], 0, executadas, deve_parar=lambda: len(chamadas) >= 1
            )
        self.assertEqual(chamadas, [("kabum", "mouse")])
        self.assertEqual(len(linhas), 4)
        self.assertEqual(linhas[0]["status"], "sucesso")
        for linha in linhas[1:]:
            self.assertEqual((linha["status"], linha["erro"]), ("pulado", "pulado (encerrando)"))

    def test_parar_antes_de_tudo_nao_executa_nada(self):
        chamadas = []
        linhas = etl.executar_plano(["kabum"], ["mouse"], 0, falso_executar(chamadas), deve_parar=lambda: True)
        self.assertEqual(chamadas, [])
        self.assertEqual(linhas[0]["erro"], "pulado (encerrando)")

    def test_relatorio_e_gravado_e_codigo_0(self):
        import json
        import tempfile

        with tempfile.TemporaryDirectory() as pasta, \
             patch.object(etl, "amostras_por_loja", return_value={}), \
             patch.object(etl, "executar_uma", side_effect=AssertionError("nao deveria executar")), \
             contextlib.redirect_stdout(io.StringIO()):
            linhas, codigo = etl.executar_coleta(
                lojas=("kabum",), categorias=["mouse", "ssd"], pausa=0, banco="b",
                pasta_relatorio=pasta, deve_parar=lambda: True,
            )
            dados = json.loads(next(Path(pasta).glob("*.json")).read_text(encoding="utf-8"))
        self.assertEqual(codigo, 0)
        self.assertEqual([e["erro"] for e in dados["execucoes"]], ["pulado (encerrando)"] * 2)
        self.assertEqual(len(linhas), 2)

    def test_executar_coleta_repassa_deve_parar_somente_se_informado(self):
        for cb, esperado in ((None, {}), (lambda: False, "cb")):
            with self.subTest(esperado), patch.object(etl, "executar_plano", return_value=[]) as plano, \
                 patch.object(etl, "amostras_por_loja", return_value={}), \
                 patch.object(etl, "_pasta_relatorio", return_value=Path(os.devnull).parent / "x_nao_usado"), \
                 patch.object(Path, "mkdir"), patch.object(Path, "write_text"), \
                 contextlib.redirect_stdout(io.StringIO()):
                etl.executar_coleta(lojas=("kabum",), categorias=["mouse"], pausa=0, deve_parar=cb)
            if cb is None:
                self.assertNotIn("deve_parar", plano.call_args.kwargs)
            else:
                self.assertIs(plano.call_args.kwargs["deve_parar"], cb)

    def test_preparar_coleta_repassa_deve_parar_ao_executar_coleta(self):
        modulo = MagicMock(LOJAS=("kabum",))
        modulo.executar_coleta.return_value = ([], 0)
        sinal = lambda: False  # noqa: E731
        with patch.object(cli, "carregar_coleta", return_value=modulo), \
             patch("coletor.coleta.carregar_coleta", return_value=modulo), \
             patch("guarda_ambiente.exigir_alvo_coleta", return_value="b"), \
             patch.object(cli, "LockAdvisoryPostgres"), patch.object(cli, "engine_dedicado"):
            coleta, _, _ = cli._preparar_coleta({}, None, sinal)
            coleta()
        self.assertIs(modulo.executar_coleta.call_args.kwargs["deve_parar"], sinal)

    def test_stop_grace_period_300s(self):
        self.assertIn("stop_grace_period: 300s", (RAIZ / "docker-compose.yml").read_text(encoding="utf-8"))


# ------------------------------------------------------------------ 7. keepalives
class KeepalivesTests(unittest.TestCase):
    def test_engine_dedicado_psycopg2_com_keepalives_e_nullpool(self):
        origem = SimpleNamespace(url=SimpleNamespace(drivername="postgresql+psycopg2"))
        with patch.object(lock_mod, "create_engine") as criar:
            lock_mod.engine_dedicado(origem)
        criar.assert_called_once()
        kw = criar.call_args.kwargs
        self.assertEqual(kw["connect_args"], {"connect_timeout": 10, "keepalives": 1, "keepalives_idle": 60,
                                              "keepalives_interval": 10, "keepalives_count": 5})
        self.assertIs(kw["poolclass"], lock_mod.NullPool)
        self.assertIs(criar.call_args.args[0], origem.url)

    def test_outro_driver_devolve_o_mesmo_engine(self):
        origem = SimpleNamespace(url=SimpleNamespace(drivername="sqlite"))
        with patch.object(lock_mod, "create_engine") as criar:
            self.assertIs(lock_mod.engine_dedicado(origem), origem)
        criar.assert_not_called()

    def test_engine_real_nao_conecta(self):
        from sqlalchemy import create_engine

        real = create_engine("postgresql+psycopg2://u:p@127.0.0.1:1/x")
        dedicado = lock_mod.engine_dedicado(real)
        self.assertIsNot(dedicado, real)
        self.assertEqual(dedicado.url.database, "x")


# ------------------------------------------------------------------ 8. ValueError so na configuracao
class ValueErrorTests(unittest.TestCase):
    def rodar(self, argv, env=None):
        saida, erro = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(saida), contextlib.redirect_stderr(erro):
            codigo = cli.main(argv, env or {})
        return codigo, erro.getvalue()

    def test_valueerror_da_coleta_e_codigo_1_e_libera_lock(self):
        lock = MagicMock()
        lock.adquirir.return_value = True
        coleta = MagicMock(side_effect=ValueError("valor ruim na coleta"))
        with patch.object(cli, "_preparar_coleta", return_value=(coleta, lock, MagicMock())), \
             self.assertLogs("coletor", "ERROR"):
            codigo, erro = self.rodar(["--agora"])
        self.assertEqual(codigo, 1)
        self.assertIn("ERRO DE COLETA", erro)
        self.assertNotIn("CONFIGURACAO", erro)
        lock.liberar.assert_called_once()

    def test_valueerror_na_configuracao_continua_codigo_2(self):
        with patch.object(cli, "_preparar_coleta", side_effect=ValueError("COLETA_PAUSA invalido")):
            codigo, erro = self.rodar(["--agora"])
        self.assertEqual(codigo, cli.CODIGO_CONFIG)
        self.assertIn("ERRO DE CONFIGURACAO", erro)

    def test_agenda_invalida_continua_codigo_2(self):
        codigo, erro = self.rodar(["--mostrar-agenda"], {"COLETA_DIAS": "40", "COLETA_HORARIOS": "06:00"})
        self.assertEqual(codigo, 2)
        self.assertIn("ERRO DE CONFIGURACAO", erro)

    def test_valueerror_inesperado_fora_da_configuracao_nao_vira_codigo_2(self):
        # ex.: bug no loop do agendador: nao e erro de configuracao, deve aparecer como excecao
        with patch.object(cli, "_preparar_coleta", return_value=(MagicMock(), MagicMock(), MagicMock())), \
             patch.object(cli.agendador, "executar_loop", side_effect=ValueError("bug")), \
             patch.object(cli.signal, "signal"), self.assertLogs("coletor", "INFO"):
            with self.assertRaises(ValueError):
                self.rodar([], {"SITE": "kabum", "COLETA_DIAS": "1", "COLETA_HORARIOS": "06:00"})


# ------------------------------------------------------------------ 3 e 9. Docker e documentacao
def sem_comentarios(texto):
    return "\n".join(l for l in texto.splitlines() if not l.lstrip().startswith("#"))


class DockerEDocsTests(unittest.TestCase):
    docs = (RAIZ / "docs" / "SCRAPERS_E_DASHBOARD.md").read_text(encoding="utf-8")
    compose = (RAIZ / "docker-compose.yml").read_text(encoding="utf-8")
    dockerfile = (RAIZ / "Dockerfile").read_text(encoding="utf-8")

    def secao10(self):
        return self.docs.split("## 10. Deploy em PROD (Docker)")[1]

    def test_home_gravavel_no_coletor(self):
        corpo = sem_comentarios(self.dockerfile)
        for alvo in ("coletor-leve", "coletor-navegador"):
            with self.subTest(alvo):
                coletor = corpo.split(f"AS {alvo}")[1].split("\nFROM ")[0]
                self.assertTrue("--create-home" in coletor or "mkdir -p /home/app" in coletor)
                self.assertIn("HOME=/home/app", coletor)
                self.assertRegex(coletor, r"chown -R app:app [^\n]*/home/app")
                self.assertLess(coletor.index("HOME=/home/app"), coletor.index("USER app"))

    def test_seccomp_comentado_e_nao_ativo(self):
        self.assertIn("# security_opt:", self.compose)
        self.assertIn("seccomp", self.compose)
        coletor = sem_comentarios(self.compose).split("  api:")[0]
        self.assertNotIn("seccomp", coletor)
        self.assertNotIn("security_opt", coletor)

    def test_sandbox_continua_false_por_padrao(self):
        exemplo = (RAIZ / ".env.prod.example").read_text(encoding="utf-8")
        self.assertRegex(exemplo, r"(?m)^SCRAPER_NO_SANDBOX=false$")
        self.assertNotIn("SCRAPER_NO_SANDBOX", sem_comentarios(self.compose))

    def test_doc_smoke_test_antes_do_up(self):
        s = self.secao10()
        comando = "docker compose run --rm coletor-kabum --agora --lojas kabum --categorias mouse --max-paginas 1"
        self.assertIn(comando, s)
        self.assertIn("SCRAPER_NO_SANDBOX=true", s)
        self.assertIn("seccomp", s)
        self.assertLess(s.index("Smoke test"), s.index("docker compose up -d"))

    def test_doc_regra_do_docker_e_flag(self):
        s = self.secao10()
        self.assertIn("--permitir-fora-docker", s)
        self.assertIn("--simular", s)

    def test_doc_reinicio_em_loop_build_nao_testado_e_plurais(self):
        s = self.secao10()
        self.assertIn("docker compose logs coletor", s)
        self.assertIn("--mostrar-agenda", s)
        self.assertRegex(s, r"(?i)ainda n[aã]o foi testado")
        self.assertIn("fontes", s)
        self.assertIn("placas-mae", s)

    def test_doc_pgbouncer_e_dev_sem_validacao_da_api(self):
        s = self.secao10()
        self.assertIn("PgBouncer", s)
        self.assertIn("transaction", s)
        self.assertRegex(s, r"(?i)APP_ENV=dev.*n[aã]o valida|n[aã]o valida.*APP_ENV=dev")

    def test_doc_stop_grace_e_encerrando(self):
        s = self.secao10()
        self.assertIn("300", s)
        self.assertIn("pulado (encerrando)", s)


class AjustesFinaisTests(unittest.TestCase):
    def test_connect_timeout_nos_keepalives(self):
        self.assertEqual(lock_mod.KEEPALIVES["connect_timeout"], 10)
        origem = SimpleNamespace(url=SimpleNamespace(drivername="postgresql+psycopg2"))
        with patch.object(lock_mod, "create_engine") as criar:
            lock_mod.engine_dedicado(origem)
        self.assertEqual(criar.call_args.kwargs["connect_args"]["connect_timeout"], 10)

    def test_log_de_coleta_interrompida(self):
        lock = MagicMock()
        lock.adquirir.return_value = True
        parar = MagicMock()
        for ligado, trecho in ((True, "interrompida"), (False, "concluida com sucesso")):
            parar.is_set.return_value = ligado
            with self.subTest(ligado), self.assertLogs("coletor", "INFO") as logs:
                agendador.executar_uma_coleta(lambda: 0, lock, parar)
            self.assertTrue(any(trecho in l for l in logs.output))
            self.assertEqual(any("concluida com sucesso" in l for l in logs.output), not ligado)

    def _main(self, env, argv, banco="pcprice_prod"):
        with ambiente(env), patch.object(guarda_ambiente, "engine", motor(banco)), \
             patch.object(etl, "descobrir_categorias", return_value=["mouse"]), \
             patch.object(etl, "executar_coleta", return_value=([], 0)) as coleta, \
             contextlib.redirect_stdout(io.StringIO()):
            try:
                return etl.main(["--lojas", "kabum", "--pausa", "0", *argv]), coleta
            except SystemExit as e:
                return e, coleta

    def test_prod_fora_docker_exige_confirmar_banco(self):
        r, coleta = self._main(PROD, ["--permitir-fora-docker"])
        self.assertIsInstance(r, SystemExit)
        self.assertIn("--confirmar-banco", str(r))
        coleta.assert_not_called()
        r, coleta = self._main(PROD, ["--permitir-fora-docker", "--confirmar-banco", "errado"])
        self.assertIsInstance(r, SystemExit)
        coleta.assert_not_called()

    def test_prod_fora_docker_com_confirmacao_coleta(self):
        r, coleta = self._main(PROD, ["--permitir-fora-docker", "--confirmar-banco", "pcprice_prod"])
        self.assertEqual(r, 0)
        coleta.assert_called_once()

    def test_dry_run_e_listar_nao_exigem_confirmacao(self):
        r, _ = self._main(PROD, ["--dry-run"])
        self.assertEqual(r, 0)
        r, _ = self._main(PROD, ["--listar"])
        self.assertEqual(r, 0)

    def test_docker_nao_exige_confirmar_banco(self):
        r, coleta = self._main(PROD_DOCKER, [])
        self.assertEqual(r, 0)

    def test_doc_smoke_grava_dados_reais(self):
        s = DockerEDocsTests.docs.split("## 10. Deploy em PROD (Docker)")[1]
        self.assertIn("grava dados reais no banco de PROD", s)


if __name__ == "__main__":
    unittest.main()
