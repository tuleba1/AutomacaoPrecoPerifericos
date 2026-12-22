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

    def test_dois_targets_e_usuario_nao_root(self):
        self.assertRegex(self.docker, r"(?m)^FROM python:3\.12-slim AS api")
        self.assertRegex(self.docker, r"(?m)^FROM mcr\.microsoft\.com/playwright/python:v\$\{PLAYWRIGHT_VERSION\}-noble AS coletor")
        self.assertEqual(len(re.findall(r"(?m)^USER app$", self.docker)), 2)
        self.assertNotRegex(self.docker, r"(?m)^USER\s+root")

    def test_sem_reload_e_com_healthcheck_na_api(self):
        self.assertNotIn("--reload", self.docker)
        api = self.docker.split("AS coletor")[0]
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

    def servico(self, nome: str) -> str:
        m = re.search(rf"(?ms)^  {nome}:\n(.*?)(?=^  \w[\w-]*:\n|^\w+:|\Z)", self.compose)
        self.assertIsNotNone(m, nome)
        return m.group(1)

    def test_sem_postgres(self):
        self.assertNotRegex(self.compose.lower(), r"image:\s*postgres|\n  (postgres|db|database):")

    def test_restart_nos_dois_servicos(self):
        for nome in ("coletor", "api"):
            self.assertIn("restart: unless-stopped", self.servico(nome))

    def test_api_somente_loopback_e_endurecida(self):
        api = self.servico("api")
        self.assertIn('"127.0.0.1:8000:8000"', api)
        self.assertNotRegex(api, r'"8000:8000"|0\.0\.0\.0:8000')
        self.assertIn('API_DOCS: "false"', api)
        for trecho in ("read_only: true", "cap_drop", "no-new-privileges:true", "/tmp", "healthcheck"):
            self.assertIn(trecho, api)

    def test_coletor_sem_portas_e_com_volumes(self):
        coletor = self.servico("coletor")
        self.assertNotIn("ports:", coletor)
        self.assertNotRegex(coletor, r"ipc:\s*host")
        self.assertIn('SCRAPER_HEADLESS: "true"', coletor)
        self.assertIn("APP_ENV: prod", coletor)
        for trecho in ("coletor_cookies:/app/.cache_cookies", "coletor_dados:/app/data", "init: true", "shm_size: 1gb",
                       "stop_grace_period: 300s", "mem_limit: 2g", "target: coletor"):
            self.assertIn(trecho, coletor)

    def test_env_file_prod_e_app_env_prod(self):
        for nome in ("coletor", "api"):
            s = self.servico(nome)
            self.assertIn("env_file: .env.prod", s)
            self.assertIn("APP_ENV: prod", s)


class EnvProdExemploTests(unittest.TestCase):
    texto = ler(".env.prod.example")

    def valores(self):
        return dict(
            l.split("=", 1) for l in self.texto.splitlines() if l.strip() and not l.startswith("#") and "=" in l
        )

    def test_variaveis_obrigatorias(self):
        v = self.valores()
        for chave in ("APP_ENV", "PROD_DB_NAME", "PROD_DB_HOST", "DB_HOST", "DB_PORT", "DB_NAME", "DB_USER", "DB_PASSWORD",
                      "COLETA_DIAS", "COLETA_HORARIOS", "COLETA_TZ", "COLETA_TOLERANCIA_MIN", "COLETA_LOJAS",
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
        carregar_agenda({k: v[k] for k in ("COLETA_DIAS", "COLETA_HORARIOS", "COLETA_TZ", "COLETA_TOLERANCIA_MIN")})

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
