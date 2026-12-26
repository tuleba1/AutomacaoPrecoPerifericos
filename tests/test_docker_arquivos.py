"""Checagem estatica dos arquivos de deploy (Docker/compose/env) e da API em modo PROD. Sem Docker, rede ou banco."""

import os
import re
import unittest
from pathlib import Path
from unittest.mock import patch

RAIZ = Path(__file__).resolve().parents[1]


def ler(nome: str) -> str:
    return (RAIZ / nome).read_text(encoding="utf-8")


def sem_comentarios(texto: str) -> str:
    return "\n".join(l for l in texto.splitlines() if not l.lstrip().startswith("#"))


class ArquivosExistemTests(unittest.TestCase):
    def test_existem(self):
        for nome in ("Dockerfile", "docker-compose.yml", ".dockerignore", ".env.prod.example", ".env.dev.example",
                     "Requirements.lock", "database/schema/baseline.sql", "coletor/__main__.py"):
            self.assertTrue((RAIZ / nome).is_file(), nome)


class DockerignoreTests(unittest.TestCase):
    def test_exclui_segredos_e_lixo(self):
        linhas = {l.strip() for l in ler(".dockerignore").splitlines() if l.strip() and not l.startswith("#")}
        for item in (".env", ".env.*", ".venv", ".cache_cookies", "tests/evidencias", "Pagina*.html", "_patch.diff", "app.conf", ".git"):
            self.assertIn(item, linhas)
        self.assertIn("!.env.dev.example", linhas)
        self.assertIn("!.env.prod.example", linhas)


class DockerfileTests(unittest.TestCase):
    docker = sem_comentarios(ler("Dockerfile"))

    def test_nao_copia_segredos(self):
        copias = [l for l in self.docker.splitlines() if l.strip().upper().startswith(("COPY", "ADD"))]
        for linha in copias:
            self.assertNotRegex(linha, r"\.env|app\.conf|\.cache_cookies|COPY\s+\.\s")

    def estagio(self, nome: str) -> str:
        m = re.search(rf"(?ms)^FROM [^\n]+ AS {re.escape(nome)}\n(.*?)(?=^FROM |\Z)", self.docker)
        self.assertIsNotNone(m, nome)
        return m.group(1)

    def test_targets_e_bases(self):
        self.assertRegex(self.docker, r"(?m)^FROM python:3\.12-slim AS base-leve")
        self.assertRegex(self.docker, r"(?m)^FROM base-leve AS api")
        self.assertRegex(self.docker, r"(?m)^FROM base-leve AS coletor-leve")
        self.assertRegex(self.docker, r"(?m)^FROM mcr\.microsoft\.com/playwright/python:v\$\{PLAYWRIGHT_VERSION\}-noble AS coletor-navegador")
        self.assertRegex(self.docker, r"(?m)^FROM coletor-leve AS coletor-kabum")
        self.assertRegex(self.docker, r"(?m)^FROM coletor-leve AS coletor-pichau")
        self.assertRegex(self.docker, r"(?m)^FROM coletor-navegador AS coletor-terabyte")
        self.assertNotRegex(self.docker, r"(?m)^FROM \S+ AS coletor$")

    def test_site_por_target(self):
        for loja, base in (("kabum", "coletor-leve"), ("pichau", "coletor-leve"), ("terabyte", "coletor-navegador")):
            with self.subTest(loja):
                self.assertEqual(self.estagio(f"coletor-{loja}").strip(), f"ENV SITE={loja}")
                self.assertIn(f"FROM {base} AS coletor-{loja}", self.docker)

    def test_usuario_nao_root_e_entrypoint(self):
        self.assertNotRegex(self.docker, r"(?m)^USER\s+root")
        for nome in ("api", "coletor-leve", "coletor-navegador"):
            with self.subTest(nome):
                self.assertRegex(self.estagio(nome), r"(?m)^USER app$")
        for nome in ("coletor-leve", "coletor-navegador"):
            self.assertIn('ENTRYPOINT ["python", "-m", "coletor"]', self.estagio(nome))
        self.assertNotIn("USER app", self.estagio("base-leve"))

    def test_navegador_so_na_imagem_da_terabyte(self):
        self.assertIn("COLETOR_COM_NAVEGADOR=false", self.estagio("coletor-leve"))
        self.assertIn("COLETOR_COM_NAVEGADOR=true", self.estagio("coletor-navegador"))
        self.assertEqual(self.docker.count("playwright/python"), 1)
        self.assertRegex(self.docker, r"(?m)^FROM mcr\.microsoft\.com/playwright/python\S* AS coletor-navegador$")

    def test_sem_reload_e_so_a_api_tem_healthcheck(self):
        self.assertNotIn("--reload", self.docker)
        self.assertEqual(self.docker.count("HEALTHCHECK"), 1)
        api = self.estagio("api")
        self.assertIn("HEALTHCHECK", api)
        self.assertIn("/api/saude", api)
        self.assertIn("--proxy-headers", api)
        self.assertNotIn("playwright install", self.docker)

    def test_variaveis_de_ambiente_do_contexto(self):
        self.assertEqual(self.docker.count("APP_CONTEXTO=docker"), 2)
        self.assertIn("SCRAPER_HEADLESS=true", self.docker)

    def test_tag_do_playwright_igual_ao_lock(self):
        arg = re.search(r"(?m)^ARG PLAYWRIGHT_VERSION=([\d.]+)$", ler("Dockerfile"))
        lock = re.search(r"(?mi)^playwright==([\d.]+)$", ler("Requirements.lock"))
        self.assertTrue(arg and lock)
        self.assertEqual(arg.group(1), lock.group(1))

    def test_lock_fixa_versoes(self):
        for linha in sem_comentarios(ler("Requirements.lock")).splitlines():
            if linha.strip():
                self.assertRegex(linha, r"^[A-Za-z0-9_.\-]+(\[[a-z]+\])?==[\w.]+$", linha)
        self.assertNotRegex(ler("Requirements.lock"), r"(?mi)^pyside6")
        self.assertRegex(ler("Requirements.lock"), r"(?mi)^httpx==")


class ComposeTests(unittest.TestCase):
    compose = sem_comentarios(ler("docker-compose.yml"))
    dados = __import__("yaml").safe_load(ler("docker-compose.yml"))
    COLETORES = ("coletor-kabum", "coletor-pichau", "coletor-terabyte")

    def servico(self, nome: str) -> dict:
        self.assertIn(nome, self.dados["services"])
        return self.dados["services"][nome]

    def test_servicos(self):
        self.assertEqual(set(self.dados["services"]), {*self.COLETORES, "api"})

    def test_sem_postgres(self):
        self.assertNotRegex(self.compose.lower(), r"image:\s*postgres|\n  (postgres|db|database):")

    def test_restart_em_todos(self):
        for nome in (*self.COLETORES, "api"):
            self.assertEqual(self.servico(nome)["restart"], "unless-stopped")

    def test_api_somente_loopback_e_endurecida(self):
        api = self.servico("api")
        self.assertEqual(api["ports"], ["127.0.0.1:8000:8000"])
        self.assertEqual(api["environment"]["API_DOCS"], "false")
        self.assertTrue(api["read_only"])
        self.assertEqual(api["cap_drop"], ["ALL"])
        self.assertIn("no-new-privileges:true", api["security_opt"])
        self.assertIn("/tmp", api["tmpfs"])
        self.assertIn("healthcheck", api)

    def test_so_a_api_publica_portas(self):
        for nome in self.COLETORES:
            self.assertNotIn("ports", self.servico(nome))
            self.assertNotIn("ipc", self.servico(nome))

    def test_site_bate_com_servico_e_target(self):
        for nome in self.COLETORES:
            loja = nome.split("-", 1)[1]
            s = self.servico(nome)
            self.assertEqual(s["environment"]["SITE"], loja)
            self.assertEqual(s["build"]["target"], nome)
            self.assertEqual(s["image"], f"precos-{nome}:prod")

    def test_hora_e_string_parseavel(self):
        from coletor.agenda import carregar_agenda

        for nome in self.COLETORES:
            hora = self.servico(nome)["environment"]["HORA"]
            self.assertIsInstance(hora, str, nome)
            agenda = carregar_agenda({"HORA": hora})
            self.assertGreaterEqual(len(agenda.horarios), 1)
            self.assertEqual(agenda.dias, ())  # DIAS comentado = todos os dias

    def test_env_file_opcional_com_stack_env_depois(self):
        for nome in (*self.COLETORES, "api"):
            env_file = self.servico(nome)["env_file"]
            self.assertEqual([e["path"] for e in env_file], [".env.prod", "stack.env"], nome)
            self.assertTrue(all(e["required"] is False for e in env_file), nome)

    def test_app_env_prod_em_todos(self):
        for nome in (*self.COLETORES, "api"):
            self.assertEqual(self.servico(nome)["environment"]["APP_ENV"], "prod")

    def test_imagens_distintas(self):
        imagens = [self.servico(n)["image"] for n in (*self.COLETORES, "api")]
        self.assertEqual(len(set(imagens)), 4)

    def test_so_a_terabyte_tem_shm_e_seccomp_comentado(self):
        for nome in self.COLETORES:
            s = self.servico(nome)
            self.assertEqual("shm_size" in s, nome == "coletor-terabyte", nome)
        self.assertEqual(self.servico("coletor-terabyte")["shm_size"], "1gb")
        self.assertEqual(self.servico("coletor-terabyte")["mem_limit"], "2g")
        self.assertEqual(self.servico("coletor-kabum")["mem_limit"], "1g")

    def test_coletores_com_volumes_e_parada(self):
        for nome in self.COLETORES:
            s = self.servico(nome)
            self.assertEqual(
                s["volumes"], ["coletor_cookies:/app/.cache_cookies", "coletor_dados:/app/data"], nome
            )
            self.assertIs(s["init"], True)
            self.assertEqual(s["stop_grace_period"], "300s")
            self.assertEqual(s["environment"]["COLETA_RELATORIO_DIR"], "/app/data/relatorios")
            self.assertNotIn("depends_on", s)

    def test_sem_credenciais_no_compose(self):
        self.assertNotRegex(self.compose, r"(?i)password|DB_USER|DB_HOST|PROD_DB_NAME")


class EnvProdExemploTests(unittest.TestCase):
    texto = ler(".env.prod.example")

    def valores(self):
        return dict(
            l.split("=", 1) for l in self.texto.splitlines() if l.strip() and not l.startswith("#") and "=" in l
        )

    def test_variaveis_obrigatorias(self):
        v = self.valores()
        for chave in ("APP_ENV", "PROD_DB_NAME", "PROD_DB_HOST", "DB_HOST", "DB_PORT", "DB_NAME", "DB_USER", "DB_PASSWORD",
                      "COLETA_TZ", "COLETA_TOLERANCIA_MIN",
                      "COLETA_CATEGORIAS", "COLETA_PAUSA", "COLETA_RELATORIO_DIR", "SCRAPER_HEADLESS",
                      "SCRAPER_NO_SANDBOX", "PRECO_VALIDADE_DIAS", "API_DOCS", "TZ"):
            self.assertIn(chave, v)
        self.assertEqual(v["APP_ENV"], "prod")
        self.assertEqual(v["SCRAPER_HEADLESS"], "true")
        self.assertEqual(v["SCRAPER_NO_SANDBOX"], "false")
        self.assertEqual(v["API_DOCS"], "false")

    def test_sem_segredos_reais(self):
        v = self.valores()
        for chave in ("PROD_DB_NAME", "PROD_DB_HOST", "DB_HOST", "DB_NAME", "DB_USER", "DB_PASSWORD"):
            self.assertEqual(v[chave], "CHANGE_ME", chave)
        self.assertNotIn("postgres", self.texto.lower().replace("postgresql", ""))

    def test_nao_define_max_paginas_vazio(self):
        # variavel vazia quebraria int() nos scrapers
        self.assertNotRegex(self.texto, r"(?m)^[A-Z]+_MAX_PAGINAS=\s*$")

    def test_agenda_do_exemplo_e_valida(self):
        from coletor.agenda import carregar_agenda

        v = self.valores()
        carregar_agenda({"HORA": "13:00|18:00", **{k: v[k] for k in ("COLETA_TZ", "COLETA_TOLERANCIA_MIN")}})

    def test_agenda_fica_no_compose_e_nao_ativa_no_exemplo(self):
        v = self.valores()
        for chave in ("COLETA_DIAS", "COLETA_HORARIOS", "COLETA_LOJAS", "SITE", "HORA", "DIAS"):
            self.assertNotIn(chave, v)
            self.assertRegex(self.texto, rf"(?m)^# {chave}=")

    def test_env_example_dev(self):
        self.assertRegex(ler(".env.dev.example"), r"(?m)^APP_ENV=dev$")

    def test_gitignore_protege_env_prod(self):
        gi = ler(".gitignore")
        self.assertIn(".env.prod", gi)
        self.assertIn("!.env.prod.example", gi)
        self.assertIn("data/", gi)


class ScraperNoSandboxTests(unittest.TestCase):
    def test_flag(self):
        import importlib

        import config.settings as settings

        try:
            with patch.dict(os.environ, {"SCRAPER_NO_SANDBOX": "true"}):
                importlib.reload(settings)
                self.assertEqual(settings.SCRAPER_LAUNCH_ARGS, ["--no-sandbox"])
            with patch.dict(os.environ, {"SCRAPER_NO_SANDBOX": "false"}):
                importlib.reload(settings)
                self.assertEqual(settings.SCRAPER_LAUNCH_ARGS, [])
        finally:
            importlib.reload(settings)


class ApiProdTests(unittest.TestCase):
    def cliente(self, docs):
        from fastapi.testclient import TestClient

        from api.main import criar_app

        return TestClient(criar_app(docs))

    def test_docs_desligado_retorna_404(self):
        try:
            c = self.cliente(False)
        except Exception as erro:  # httpx ausente
            self.skipTest(str(erro))
        for rota in ("/docs", "/redoc", "/openapi.json"):
            with self.subTest(rota):
                self.assertEqual(c.get(rota).status_code, 404)

    def test_docs_ligado_por_padrao(self):
        try:
            c = self.cliente(True)
        except Exception as erro:
            self.skipTest(str(erro))
        self.assertEqual(c.get("/openapi.json").status_code, 200)
        self.assertEqual(c.get("/docs").status_code, 200)

    def test_saude_sem_banco(self):
        try:
            c = self.cliente(False)
        except Exception as erro:
            self.skipTest(str(erro))
        with patch("database.connection.SessionLocal") as sessao:
            r = c.get("/api/saude")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.json(), {"status": "ok"})
        sessao.assert_not_called()

    def test_titulo(self):
        from api.main import TITULO, criar_app

        self.assertEqual(criar_app(True).title, TITULO)
        self.assertEqual(TITULO, "Preços de Periféricos e Hardware")

    def test_docs_habilitado(self):
        from api.main import docs_habilitado

        for v in ("false", "FALSE", "0", " no ", "off"):
            self.assertFalse(docs_habilitado(v), v)
        for v in (None, "", "true", "1"):
            self.assertTrue(docs_habilitado(v), v)


if __name__ == "__main__":
    unittest.main()
