"""Guarda de PROD em database/connection.py e ordem de carga do ambiente em api/main.py. Sem conexao real."""

import ast
import os
import subprocess
import sys
import unittest
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RAIZ))

from config.ambiente import AmbienteInvalido  # noqa: E402
from database.connection import validar_alvo_prod  # noqa: E402

URL = "postgresql+psycopg2://u:segredo123@dbprod:5432/{nome}"


class ValidarAlvoProdTests(unittest.TestCase):
    def test_dev_nao_valida(self):
        validar_alvo_prod(URL.format(nome="qualquer"), {"APP_ENV": "dev"})
        validar_alvo_prod(URL.format(nome="qualquer"), {})

    def test_prod_banco_diferente_levanta_sem_vazar_senha(self):
        env = {"APP_ENV": "prod", "PROD_DB_NAME": "pcprice", "PROD_DB_HOST": "dbprod"}
        with self.assertRaises(AmbienteInvalido) as ctx:
            validar_alvo_prod(URL.format(nome="outro"), env)
        self.assertNotIn("segredo123", str(ctx.exception))

    def test_prod_sem_prod_db_name_levanta(self):
        with self.assertRaises(AmbienteInvalido):
            validar_alvo_prod(URL.format(nome="pcprice"), {"APP_ENV": "prod"})

    def test_prod_host_diferente_levanta(self):
        env = {"APP_ENV": "prod", "PROD_DB_NAME": "pcprice", "PROD_DB_HOST": "outrohost"}
        with self.assertRaises(AmbienteInvalido):
            validar_alvo_prod(URL.format(nome="pcprice"), env)

    def test_prod_alvo_correto_passa_sem_docker(self):
        env = {"APP_ENV": "prod", "PROD_DB_NAME": "pcprice", "PROD_DB_HOST": "dbprod"}
        validar_alvo_prod(URL.format(nome="pcprice"), env)


class ImportEmSubprocessoTests(unittest.TestCase):
    def rodar(self, extra):
        env = {k: v for k, v in os.environ.items() if not k.startswith(("DB_", "PROD_DB", "DATABASE_URL", "APP_", "ENV_FILE"))}
        env.update(extra)
        return subprocess.run(
            [sys.executable, "-c", "import database.connection"],
            cwd=RAIZ, env=env, capture_output=True, text=True, timeout=60,
        )

    def test_import_em_prod_com_banco_errado_falha(self):
        r = self.rodar({"APP_ENV": "prod", "DB_NAME": "outro", "DB_PASSWORD": "segredo123", "PROD_DB_NAME": "pcprice"})
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("AmbienteInvalido", r.stderr)
        self.assertNotIn("segredo123", r.stderr)

    def test_import_em_dev_nao_valida(self):
        r = self.rodar({"APP_ENV": "dev", "DB_NAME": "qualquer"})
        self.assertEqual(r.returncode, 0, r.stderr)


class ValidarAlvoProdBordasTests(unittest.TestCase):
    ENV = {"APP_ENV": "prod", "PROD_DB_NAME": "pcprice", "PROD_DB_HOST": "dbprod"}

    def test_url_com_porta_customizada_passa(self):
        validar_alvo_prod("postgresql+psycopg2://u:p@dbprod:5433/pcprice", self.ENV)

    def test_nome_do_banco_e_host_ignoram_maiusculas(self):
        validar_alvo_prod("postgresql+psycopg2://u:p@DBPROD:5432/PcPrice", self.ENV)

    def test_senha_com_caracteres_especiais_codificados(self):
        validar_alvo_prod("postgresql+psycopg2://u:p%40ss%2Fw@dbprod/pcprice", self.ENV)

    def test_banco_de_dev_em_prod_levanta_mesmo_com_prod_db_name_igual(self):
        env = dict(self.ENV, PROD_DB_NAME="pcprice_Dev")
        with self.assertRaises(AmbienteInvalido):
            validar_alvo_prod(URL.format(nome="pcprice_Dev"), env)

    def test_host_ausente_na_url_com_prod_db_host_definido_levanta(self):
        with self.assertRaises(AmbienteInvalido):
            validar_alvo_prod("postgresql+psycopg2://u:p@/pcprice", self.ENV)

    def test_prod_db_host_ausente_apenas_avisa(self):
        env = {"APP_ENV": "prod", "PROD_DB_NAME": "pcprice"}
        with self.assertLogs("config.ambiente", level="WARNING"):
            validar_alvo_prod(URL.format(nome="pcprice"), env)

    def test_placeholders_change_me_levantam(self):
        for chave in ("PROD_DB_NAME", "PROD_DB_HOST"):
            env = dict(self.ENV, **{chave: "CHANGE_ME"})
            with self.assertRaises(AmbienteInvalido, msg=chave):
                validar_alvo_prod(URL.format(nome="pcprice"), env)

    def test_app_env_invalido_levanta(self):
        with self.assertRaises(AmbienteInvalido):
            validar_alvo_prod(URL.format(nome="pcprice"), {"APP_ENV": "staging"})


class FluxoProdAlvoCorretoTests(unittest.TestCase):
    """Alvo correto em PROD: import funciona (create_engine nao conecta) por DB_* e por DATABASE_URL."""

    BASE = {"APP_ENV": "prod", "APP_CONTEXTO": "docker", "PROD_DB_NAME": "pcprice", "PROD_DB_HOST": "dbprod"}

    def rodar(self, codigo, extra):
        env = {k: v for k, v in os.environ.items() if not k.startswith(("DB_", "PROD_DB", "DATABASE_URL", "APP_", "ENV_FILE", "COLETA_"))}
        env.update(self.BASE)
        env.update(extra)
        return subprocess.run([sys.executable, "-c", codigo], cwd=RAIZ, env=env, capture_output=True, text=True, timeout=60)

    def test_import_por_db_vars_com_maiusculas(self):
        r = self.rodar("import database.connection as c; print(c.engine.url.database)",
                       {"DB_NAME": "PcPrice", "DB_HOST": "DBPROD"})
        self.assertEqual(r.returncode, 0, r.stderr)

    def test_import_por_database_url_com_porta(self):
        r = self.rodar("import database.connection as c; print(c.engine.url.port)",
                       {"DATABASE_URL": "postgresql+psycopg2://u:p@dbprod:5433/pcprice"})
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(r.stdout.strip(), "5433")

    def test_database_url_tem_precedencia_e_e_validada(self):
        r = self.rodar("import database.connection",
                       {"DATABASE_URL": "postgresql+psycopg2://u:segredo123@dbprod/outro", "DB_NAME": "pcprice", "DB_HOST": "dbprod"})
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("AmbienteInvalido", r.stderr)
        self.assertNotIn("segredo123", r.stderr)

    def test_host_errado_por_db_vars_falha(self):
        r = self.rodar("import database.connection", {"DB_NAME": "pcprice", "DB_HOST": "outro"})
        self.assertIn("AmbienteInvalido", r.stderr)

    def test_prod_db_host_com_porta_nao_casa_com_host(self):
        # PROD_DB_HOST deve ser so o host (sem :porta); com porta, o import falha de forma explicita.
        r = self.rodar("import database.connection", {"PROD_DB_HOST": "dbprod:5432", "DB_NAME": "pcprice", "DB_HOST": "dbprod"})
        self.assertIn("AmbienteInvalido", r.stderr)

    def test_mostrar_agenda_nao_importa_database_connection_nem_valida_banco(self):
        codigo = (
            "import sys, runpy; sys.argv=['coletor','--mostrar-agenda']\n"
            "try:\n    runpy.run_module('coletor', run_name='__main__')\n"
            "except SystemExit as e:\n    print('exit', e.code)\n"
            "print('conn', 'database.connection' in sys.modules)"
        )
        r = self.rodar(codigo, {"COLETA_DIAS": "1", "COLETA_HORARIOS": "03:00", "DB_NAME": "banco_errado"})
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("exit 0", r.stdout)
        self.assertIn("conn False", r.stdout)

    def test_lifespan_da_api_com_alvo_correto(self):
        codigo = (
            "import asyncio\nfrom api.main import app, _lifespan\n"
            "async def r():\n    async with _lifespan(app):\n        print('lifespan ok')\n"
            "asyncio.run(r())"
        )
        r = self.rodar(codigo, {"DB_NAME": "pcprice", "DB_HOST": "dbprod"})
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("lifespan ok", r.stdout)

    def test_api_main_com_banco_errado_falha_no_import(self):
        r = self.rodar("import api.main", {"DB_NAME": "outro", "DB_HOST": "dbprod"})
        self.assertIn("AmbienteInvalido", r.stderr)

    def test_preparar_banco_simular_prod_alvo_correto(self):
        r = subprocess.run(
            [sys.executable, "tools/preparar_banco.py", "--simular", "--permitir-fora-docker", "--confirmar-banco", "pcprice"],
            cwd=RAIZ, capture_output=True, text=True, timeout=60,
            env={**{k: v for k, v in os.environ.items() if not k.startswith(("DB_", "PROD_DB", "DATABASE_URL", "APP_", "ENV_FILE"))},
                 "APP_ENV": "prod", "PROD_DB_NAME": "pcprice", "PROD_DB_HOST": "dbprod", "DB_NAME": "pcprice", "DB_HOST": "dbprod"},
        )
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("SIMULACAO (PROD", r.stdout)


class OrdemDeCargaApiTests(unittest.TestCase):
    def test_carregar_ambiente_antes_de_api_routers(self):
        arvore = ast.parse((RAIZ / "api" / "main.py").read_text(encoding="utf-8"))
        linha_chamada = linha_import = None
        for no in arvore.body:
            if isinstance(no, ast.Expr) and isinstance(no.value, ast.Call):
                f = no.value.func
                if getattr(f, "id", None) == "carregar_ambiente" and linha_chamada is None:
                    linha_chamada = no.lineno
            if isinstance(no, ast.ImportFrom) and (no.module or "").startswith("api.routers") and linha_import is None:
                linha_import = no.lineno
        self.assertIsNotNone(linha_chamada, "carregar_ambiente() nao e chamado no nivel do modulo")
        self.assertIsNotNone(linha_import)
        self.assertLess(linha_chamada, linha_import)


if __name__ == "__main__":
    unittest.main()
