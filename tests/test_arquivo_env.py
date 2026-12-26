"""Testes do carregador de ambiente (config/arquivo_env.py).

Tudo em diretorio temporario, com env/raiz passados por parametro: nunca toca em os.environ nem no .env real.
"""

import ast
import logging
import os
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RAIZ))

from config import arquivo_env  # noqa: E402
from config.ambiente import AmbienteInvalido  # noqa: E402
from config.arquivo_env import carregar_ambiente  # noqa: E402


class Base(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.raiz = Path(self._tmp.name)
        arquivo_env._avisados.clear()
        self.addCleanup(arquivo_env._avisados.clear)

    def escrever(self, nome, texto):
        caminho = self.raiz / nome
        caminho.write_text(texto, encoding="utf-8")
        return caminho

    def carregar(self, env):
        return carregar_ambiente(env, self.raiz)


class SelecaoDeArquivoTests(Base):
    def test_padrao_dev_carrega_env_dev(self):
        self.escrever(".env.dev", "DB_NAME=pcprice_Dev\nAPP_ENV=dev\n")
        self.escrever(".env.prod", "DB_NAME=prod_real\n")
        env = {}
        self.assertEqual(self.carregar(env), self.raiz / ".env.dev")
        self.assertEqual(env["DB_NAME"], "pcprice_Dev")

    def test_prod_carrega_so_env_prod_sem_vazar_dev(self):
        self.escrever(".env.dev", "DB_NAME=pcprice_Dev\nSO_DEV=1\n")
        self.escrever(".env", "SO_LEGADO=1\n")
        self.escrever(".env.prod", "DB_NAME=prod_real\nAPP_ENV=prod\n")
        env = {"APP_ENV": "prod"}
        self.assertEqual(self.carregar(env), self.raiz / ".env.prod")
        self.assertEqual(env["DB_NAME"], "prod_real")
        self.assertNotIn("SO_DEV", env)
        self.assertNotIn("SO_LEGADO", env)

    def test_prod_sem_env_prod_nao_carrega_nada(self):
        self.escrever(".env.dev", "DB_NAME=pcprice_Dev\n")
        self.escrever(".env", "DB_NAME=legado\n")
        env = {"APP_ENV": "prod"}
        self.assertIsNone(self.carregar(env))
        self.assertEqual(env, {"APP_ENV": "prod"})

    def test_sem_nenhum_arquivo_devolve_none(self):
        env = {}
        self.assertIsNone(self.carregar(env))
        self.assertEqual(env, {})

    def test_fallback_env_legado_com_aviso(self):
        self.escrever(".env", "DB_NAME=pcprice_Dev\n")
        env = {}
        with self.assertLogs("config.arquivo_env", level="WARNING") as cap:
            self.assertEqual(self.carregar(env), self.raiz / ".env")
        self.assertEqual(env["DB_NAME"], "pcprice_Dev")
        self.assertIn(".env.dev", "\n".join(cap.output))

    def test_env_dev_ganha_do_legado_e_avisa(self):
        self.escrever(".env", "DB_NAME=legado\nSO_LEGADO=1\n")
        self.escrever(".env.dev", "DB_NAME=novo\n")
        env = {}
        with self.assertLogs("config.arquivo_env", level="WARNING") as cap:
            self.assertEqual(self.carregar(env), self.raiz / ".env.dev")
        self.assertEqual(env["DB_NAME"], "novo")
        self.assertNotIn("SO_LEGADO", env)
        self.assertIn("ignorado", "\n".join(cap.output))

    def test_docker_nao_carrega_nenhum_arquivo(self):
        for nome in (".env.dev", ".env.prod", ".env"):
            self.escrever(nome, "DB_NAME=vazou\n")
        for prod in ("dev", "prod"):
            env = {"APP_CONTEXTO": "docker", "APP_ENV": prod}
            self.assertIsNone(self.carregar(env))
            self.assertNotIn("DB_NAME", env)

    def test_docker_ignora_ate_env_file_inexistente(self):
        env = {"APP_CONTEXTO": " Docker ", "ENV_FILE": "nao_existe.env"}
        self.assertIsNone(self.carregar(env))

    def test_docker_com_app_env_invalido_nao_levanta(self):
        # No container quem manda e o compose; o carregador nem olha o APP_ENV.
        self.assertIsNone(self.carregar({"APP_CONTEXTO": "docker", "APP_ENV": "xyz"}))


class ContaminacaoTests(Base):
    def test_env_dev_declarando_prod_em_prod_nao_contamina(self):
        # prod selecionado, mas ENV_FILE aponta para arquivo de dev
        self.escrever(".env.dev", "APP_ENV=dev\nDB_NAME=pcprice_Dev\n")
        env = {"APP_ENV": "prod", "ENV_FILE": ".env.dev"}
        with self.assertRaises(AmbienteInvalido) as ctx:
            self.carregar(env)
        self.assertIn("APP_ENV=dev", str(ctx.exception))
        self.assertNotIn("DB_NAME", env)

    def test_env_dev_declarando_prod_em_dev(self):
        self.escrever(".env.dev", "APP_ENV=prod\nDB_NAME=prod_real\n")
        env = {}
        with self.assertRaises(AmbienteInvalido):
            self.carregar(env)
        self.assertNotIn("DB_NAME", env)

    def test_env_legado_com_prod_lido_como_dev(self):
        self.escrever(".env", "APP_ENV=prod\nDB_NAME=prod_real\n")
        env = {}
        with self.assertLogs("config.arquivo_env", level="WARNING"), self.assertRaises(AmbienteInvalido):
            self.carregar(env)
        self.assertNotIn("DB_NAME", env)

    def test_env_file_prod_sem_app_env_prod_no_processo(self):
        self.escrever(".env.prod", "APP_ENV=prod\nDB_NAME=prod_real\n")
        env = {"ENV_FILE": ".env.prod"}
        with self.assertRaises(AmbienteInvalido):
            self.carregar(env)
        self.assertNotIn("DB_NAME", env)

    def test_env_prod_declarando_dev(self):
        self.escrever(".env.prod", "APP_ENV=dev\nDB_NAME=pcprice_Dev\n")
        with self.assertRaises(AmbienteInvalido):
            self.carregar({"APP_ENV": "prod"})

    def test_declaracao_com_espacos_e_maiusculas_tambem_e_detectada(self):
        self.escrever(".env.dev", "APP_ENV=  PROD  \nDB_NAME=x\n")
        with self.assertRaises(AmbienteInvalido):
            self.carregar({})

    def test_declaracao_coerente_com_caixa_diferente_passa(self):
        self.escrever(".env.prod", "APP_ENV=PROD\nDB_NAME=x\n")
        env = {"APP_ENV": "prod"}
        self.assertEqual(self.carregar(env), self.raiz / ".env.prod")

    def test_arquivo_sem_app_env_nao_e_contaminacao(self):
        self.escrever(".env.dev", "DB_NAME=pcprice_Dev\n")
        self.assertEqual(self.carregar({}), self.raiz / ".env.dev")

    def test_app_env_vazio_no_arquivo_nao_e_contaminacao(self):
        self.escrever(".env.dev", "APP_ENV=\nDB_NAME=pcprice_Dev\n")
        self.assertEqual(self.carregar({}), self.raiz / ".env.dev")


class PrecedenciaTests(Base):
    def test_variavel_do_processo_nao_e_sobrescrita(self):
        self.escrever(".env.dev", "DB_NAME=do_arquivo\nOUTRA=a\n")
        env = {"DB_NAME": "do_processo"}
        self.carregar(env)
        self.assertEqual(env["DB_NAME"], "do_processo")
        self.assertEqual(env["OUTRA"], "a")

    def test_variavel_do_processo_vazia_tambem_vence(self):
        self.escrever(".env.dev", "DB_NAME=do_arquivo\n")
        env = {"DB_NAME": ""}
        self.carregar(env)
        self.assertEqual(env["DB_NAME"], "")

    def test_chave_sem_valor_no_arquivo_e_ignorada(self):
        self.escrever(".env.dev", "SEM_VALOR\nOK=1\n")
        env = {}
        self.carregar(env)
        self.assertNotIn("SEM_VALOR", env)
        self.assertEqual(env["OK"], "1")

    def test_arquivo_vazio_carrega_sem_erro(self):
        self.escrever(".env.dev", "")
        env = {}
        self.assertEqual(self.carregar(env), self.raiz / ".env.dev")
        self.assertEqual(env, {})

    def test_env_file_ganha_de_app_env_na_escolha_do_arquivo(self):
        self.escrever(".env.dev", "DB_NAME=padrao\n")
        self.escrever("outro.env", "DB_NAME=outro\n")
        env = {"ENV_FILE": "outro.env"}
        self.assertEqual(self.carregar(env), self.raiz / "outro.env")
        self.assertEqual(env["DB_NAME"], "outro")

    def test_env_file_ganha_em_prod_tambem(self):
        self.escrever(".env.prod", "DB_NAME=padrao\n")
        self.escrever("prod_alt.env", "DB_NAME=alt\nAPP_ENV=prod\n")
        env = {"APP_ENV": "prod", "ENV_FILE": "prod_alt.env"}
        self.assertEqual(self.carregar(env), self.raiz / "prod_alt.env")
        self.assertEqual(env["DB_NAME"], "alt")

    def test_app_env_so_dentro_do_arquivo_nao_muda_a_selecao(self):
        # Sem APP_ENV no processo, o padrao e dev: .env.prod nunca e escolhido por declarar APP_ENV=prod.
        self.escrever(".env.prod", "APP_ENV=prod\nDB_NAME=prod_real\n")
        env = {}
        self.assertIsNone(self.carregar(env))
        self.assertNotIn("DB_NAME", env)

    def test_app_env_do_arquivo_e_carregado_quando_coerente(self):
        self.escrever(".env.dev", "APP_ENV=dev\n")
        env = {}
        self.carregar(env)
        self.assertEqual(env["APP_ENV"], "dev")


class EnvFileTests(Base):
    def test_relativo_a_raiz(self):
        (self.raiz / "sub").mkdir()
        self.escrever("sub/x.env", "A=1\n")
        env = {"ENV_FILE": "sub/x.env"}
        self.assertEqual(self.carregar(env), self.raiz / "sub" / "x.env")
        self.assertEqual(env["A"], "1")

    def test_absoluto(self):
        caminho = self.escrever("abs.env", "A=2\n")
        env = {"ENV_FILE": str(caminho)}
        self.assertEqual(self.carregar(env), caminho)
        self.assertEqual(env["A"], "2")

    def test_absoluto_fora_da_raiz(self):
        with tempfile.TemporaryDirectory() as outro:
            caminho = Path(outro) / "fora.env"
            caminho.write_text("A=3\n", encoding="utf-8")
            env = {"ENV_FILE": str(caminho)}
            self.assertEqual(self.carregar(env), caminho)

    def test_inexistente_e_erro(self):
        with self.assertRaises(AmbienteInvalido) as ctx:
            self.carregar({"ENV_FILE": "nao_existe.env"})
        self.assertIn("inexistente", str(ctx.exception))

    def test_inexistente_e_erro_mesmo_com_env_dev_presente(self):
        self.escrever(".env.dev", "A=1\n")
        with self.assertRaises(AmbienteInvalido):
            self.carregar({"ENV_FILE": "nao_existe.env"})

    def test_diretorio_nao_e_arquivo(self):
        (self.raiz / "pasta").mkdir()
        with self.assertRaises(AmbienteInvalido):
            self.carregar({"ENV_FILE": "pasta"})

    def test_vazio_ou_so_espacos_equivale_a_ausente(self):
        self.escrever(".env.dev", "A=1\n")
        for valor in ("", "   "):
            env = {"ENV_FILE": valor}
            self.assertEqual(self.carregar(env), self.raiz / ".env.dev")

    def test_caminho_com_espacos_nas_pontas_e_aparado(self):
        self.escrever("x.env", "A=1\n")
        self.assertEqual(self.carregar({"ENV_FILE": "  x.env  "}), self.raiz / "x.env")

    def test_env_file_prod_exige_app_env_prod(self):
        self.escrever(".env.prod", "APP_ENV=prod\n")
        with self.assertRaises(AmbienteInvalido):
            self.carregar({"ENV_FILE": ".env.prod"})
        self.assertEqual(self.carregar({"ENV_FILE": ".env.prod", "APP_ENV": "prod"}), self.raiz / ".env.prod")


class AppEnvTests(Base):
    def test_invalido_e_erro(self):
        for valor in ("staging", "production", "devs", "1"):
            with self.subTest(valor=valor):
                with self.assertRaises(AmbienteInvalido):
                    self.carregar({"APP_ENV": valor})

    def test_espacos_e_maiusculas_sao_normalizados(self):
        self.escrever(".env.prod", "DB_NAME=p\n")
        self.escrever(".env.dev", "DB_NAME=d\n")
        env = {"APP_ENV": "  PrOd "}
        self.assertEqual(self.carregar(env), self.raiz / ".env.prod")
        env = {"APP_ENV": " DEV\t"}
        self.assertEqual(self.carregar(env), self.raiz / ".env.dev")

    def test_vazio_vira_dev(self):
        self.escrever(".env.dev", "DB_NAME=d\n")
        self.assertEqual(self.carregar({"APP_ENV": "  "}), self.raiz / ".env.dev")

    def test_app_env_invalido_nao_carrega_nada(self):
        self.escrever(".env.dev", "DB_NAME=d\n")
        env = {"APP_ENV": "xyz"}
        with self.assertRaises(AmbienteInvalido):
            self.carregar(env)
        self.assertEqual(env, {"APP_ENV": "xyz"})


class IdempotenciaTests(Base):
    def test_aviso_do_legado_so_uma_vez(self):
        self.escrever(".env", "A=1\n")
        with self.assertLogs("config.arquivo_env", level="WARNING") as cap:
            self.carregar({})
            self.carregar({})
            self.carregar({})
        self.assertEqual(len(cap.records), 1)

    def test_aviso_de_ignorado_so_uma_vez(self):
        self.escrever(".env", "A=1\n")
        self.escrever(".env.dev", "A=2\n")
        with self.assertLogs("config.arquivo_env", level="WARNING") as cap:
            for _ in range(3):
                self.carregar({})
        self.assertEqual(len(cap.records), 1)

    def test_aviso_e_por_raiz(self):
        self.escrever(".env", "A=1\n")
        with tempfile.TemporaryDirectory() as outra:
            (Path(outra) / ".env").write_text("A=1\n", encoding="utf-8")
            with self.assertLogs("config.arquivo_env", level="WARNING") as cap:
                carregar_ambiente({}, self.raiz)
                carregar_ambiente({}, Path(outra))
        self.assertEqual(len(cap.records), 2)

    def test_recarregar_nao_muda_o_resultado(self):
        self.escrever(".env.dev", "A=1\n")
        env = {}
        primeiro = self.carregar(env)
        segundo = self.carregar(env)
        self.assertEqual(primeiro, segundo)
        self.assertEqual(env, {"A": "1"})

    def test_sem_aviso_quando_so_env_dev(self):
        self.escrever(".env.dev", "A=1\n")
        with self.assertNoLogs("config.arquivo_env", level="WARNING"):
            self.carregar({})

    def test_prod_nunca_avisa_sobre_legado(self):
        self.escrever(".env", "A=1\n")
        with self.assertNoLogs("config.arquivo_env", level="WARNING"):
            self.carregar({"APP_ENV": "prod"})


class ProcessoRealTests(unittest.TestCase):
    """Usa os.environ real apenas em subprocesso, com raiz temporaria; nunca o .env real."""

    def rodar(self, raiz, extra, codigo):
        env = {k: v for k, v in os.environ.items()
               if k not in ("APP_ENV", "ENV_FILE", "APP_CONTEXTO", "DB_NAME", "SO_ARQUIVO")}
        env.update(extra)
        env["PYTHONPATH"] = str(RAIZ)
        return subprocess.run([sys.executable, "-c", codigo], capture_output=True, text=True,
                              env=env, timeout=60, cwd=raiz)

    def test_os_environ_usa_load_dotenv_sem_sobrescrever(self):
        with tempfile.TemporaryDirectory() as d:
            raiz = Path(d)
            (raiz / ".env.dev").write_text("DB_NAME=do_arquivo\nSO_ARQUIVO=1\n", encoding="utf-8")
            codigo = (
                "import os\nfrom pathlib import Path\nfrom config.arquivo_env import carregar_ambiente\n"
                f"r = carregar_ambiente(os.environ, Path(r'{raiz}'))\n"
                "print(r.name, os.environ['DB_NAME'], os.environ['SO_ARQUIVO'])\n"
            )
            res = self.rodar(d, {"DB_NAME": "do_processo"}, codigo)
            self.assertEqual(res.returncode, 0, res.stderr)
            self.assertEqual(res.stdout.split(), [".env.dev", "do_processo", "1"])

    def test_importar_settings_nao_levanta_com_env_legado_do_repositorio_ausente(self):
        # Importa fora da raiz real: cwd temporario, sem ENV_FILE; o carregador usa ROOT do pacote.
        # O objetivo e so garantir que o import sem Docker e sem APP_ENV nao quebra.
        with tempfile.TemporaryDirectory() as d:
            res = self.rodar(d, {}, "import config.settings")
            self.assertEqual(res.returncode, 0, res.stderr)

    def test_import_com_env_file_invalido_falha_cedo(self):
        with tempfile.TemporaryDirectory() as d:
            res = self.rodar(d, {"ENV_FILE": "nao_existe.env"}, "import config.settings")
            self.assertNotEqual(res.returncode, 0)
            self.assertIn("AmbienteInvalido", res.stderr)

    def test_import_com_app_env_invalido_falha_em_connection_e_settings(self):
        for modulo in ("config.settings", "database.connection"):
            with self.subTest(modulo=modulo), tempfile.TemporaryDirectory() as d:
                res = self.rodar(d, {"APP_ENV": "xyz"}, f"import {modulo}")
                self.assertNotEqual(res.returncode, 0)
                self.assertIn("APP_ENV invalido", res.stderr)

    def test_docker_nao_falha_mesmo_com_env_file_invalido(self):
        with tempfile.TemporaryDirectory() as d:
            res = self.rodar(d, {"APP_CONTEXTO": "docker", "ENV_FILE": "nao_existe.env"}, "import config.settings")
            self.assertEqual(res.returncode, 0, res.stderr)


class EstaticosTests(unittest.TestCase):
    def linhas(self, nome):
        texto = (RAIZ / nome).read_text(encoding="utf-8")
        return [l.strip() for l in texto.splitlines() if l.strip() and not l.lstrip().startswith("#")]

    def test_modelo_dev(self):
        linhas = self.linhas(".env.dev.example")
        self.assertIn("APP_ENV=dev", linhas)
        self.assertIn("DB_NAME=pcprice_Dev", linhas)
        self.assertFalse((RAIZ / ".env.example").exists())

    def test_modelo_prod(self):
        self.assertIn("APP_ENV=prod", self.linhas(".env.prod.example"))

    def test_compose_le_so_env_prod(self):
        texto = (RAIZ / "docker-compose.yml").read_text(encoding="utf-8")
        usos = [l.strip() for l in texto.splitlines() if l.strip().startswith("env_file")]
        self.assertTrue(usos)
        for uso in usos:
            self.assertEqual(uso.replace(" ", ""), "env_file:")
        arquivos = re.findall(r"path:\s*(\S+)", texto)
        self.assertTrue(arquivos)
        self.assertEqual(set(arquivos), {".env.prod", "stack.env"})
        sem_comentarios = "\n".join(l for l in texto.splitlines() if not l.lstrip().startswith("#"))
        self.assertNotIn(".env.dev", sem_comentarios)

    def test_dockerignore_e_gitignore_protegem_arquivos_reais(self):
        for nome in (".dockerignore", ".gitignore"):
            with self.subTest(nome=nome):
                linhas = [l.strip() for l in (RAIZ / nome).read_text(encoding="utf-8").splitlines()]
                self.assertIn(".env", linhas)
                self.assertIn(".env.*", linhas)
                self.assertIn("!.env.dev.example", linhas)
                self.assertIn("!.env.prod.example", linhas)
                # as excecoes devem vir depois do padrao, senao nao valem
                self.assertLess(linhas.index(".env.*"), linhas.index("!.env.dev.example"))

    def test_git_ignora_env_dev_e_env_prod_reais(self):
        for nome in (".env", ".env.dev", ".env.prod", ".env.dev.outro"):
            with self.subTest(nome=nome):
                res = subprocess.run(["git", "check-ignore", "-q", nome], cwd=RAIZ, timeout=30)
                self.assertEqual(res.returncode, 0, f"{nome} deveria estar ignorado")
        for nome in (".env.dev.example", ".env.prod.example"):
            with self.subTest(nome=nome):
                res = subprocess.run(["git", "check-ignore", "-q", nome], cwd=RAIZ, timeout=30)
                self.assertEqual(res.returncode, 1, f"{nome} nao pode estar ignorado")

    def test_stack_env_do_portainer_e_ignorado(self):
        for nome in (".dockerignore", ".gitignore"):
            with self.subTest(nome=nome):
                linhas = [l.strip() for l in (RAIZ / nome).read_text(encoding="utf-8").splitlines()]
                self.assertIn("stack.env", linhas)
        res = subprocess.run(["git", "check-ignore", "-q", "stack.env"], cwd=RAIZ, timeout=30)
        self.assertEqual(res.returncode, 0, "stack.env deveria estar ignorado pelo git")

    def test_env_dev_e_env_prod_nao_versionados(self):
        rastreados = subprocess.run(["git", "ls-files", ".env", ".env.dev", ".env.prod", ".env.*"],
                                    cwd=RAIZ, capture_output=True, text=True, timeout=30).stdout.split()
        proibidos = [r for r in rastreados if r not in (".env.dev.example", ".env.prod.example")]
        self.assertEqual(proibidos, [])

    def test_nenhum_py_cita_nomes_antigos(self):
        antigos = ("_dev_guard", "inserir_sites_dev", "inserir_tipos_produto_dev",
                   "migrar_historico_precos_dev", "migrar_tipos_produto_categoria_dev")
        achados = []
        for caminho in RAIZ.rglob("*.py"):
            partes = caminho.relative_to(RAIZ).parts
            if partes[0] in (".venv", "venv", "scrapers", "__pycache__") or ".venv" in partes:
                continue
            if caminho.name == "test_arquivo_env.py":
                continue
            texto = caminho.read_text(encoding="utf-8", errors="replace")
            achados += [f"{'/'.join(partes)}: {a}" for a in antigos if a in texto]
        self.assertEqual(achados, [])

    def test_scripts_renomeados_existem_e_antigos_nao(self):
        for nome in ("guarda_ambiente", "inserir_sites", "inserir_tipos_produto",
                     "migrar_historico_precos", "migrar_tipos_produto_categoria"):
            self.assertTrue((RAIZ / "tools" / f"{nome}.py").is_file(), nome)
        for nome in ("_dev_guard", "inserir_sites_dev", "inserir_tipos_produto_dev",
                     "migrar_historico_precos_dev", "migrar_tipos_produto_categoria_dev"):
            self.assertFalse((RAIZ / "tools" / f"{nome}.py").exists(), nome)

    def test_ordem_de_import_carregador_antes_de_ler_variaveis(self):
        # carregar_ambiente() deve ser chamado antes de qualquer os.getenv/os.environ em nivel de modulo.
        for rel in ("config/settings.py", "database/connection.py", "api/main.py"):
            with self.subTest(arquivo=rel):
                arvore = ast.parse((RAIZ / rel).read_text(encoding="utf-8"))
                chamada = None
                for no in arvore.body:
                    if (isinstance(no, ast.Expr) and isinstance(no.value, ast.Call)
                            and getattr(no.value.func, "id", "") == "carregar_ambiente"):
                        chamada = no.lineno
                        break
                self.assertIsNotNone(chamada, "chamada de carregar_ambiente() ausente")
                for no in arvore.body:
                    if no.lineno >= chamada:
                        break
                    trecho = ast.get_source_segment((RAIZ / rel).read_text(encoding="utf-8"), no) or ""
                    self.assertNotIn("os.getenv", trecho)
                    self.assertNotIn("os.environ", trecho)


if __name__ == "__main__":
    logging.disable(logging.NOTSET)
    unittest.main()
