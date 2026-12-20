"""Testes extras de QA (sem rede). Casos criticos encontrados na validacao independente."""

import re
import unittest
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace

from app.scrapers.validacao import validar_produtos

RAIZ = Path(__file__).resolve().parents[1]


def prod(**kw):
    base = dict(nome_produto="Mouse X", preco=Decimal("10.00"), url="https://www.kabum.com.br/produto/1/x", preco_original=None)
    base.update(kw)
    return SimpleNamespace(**base)


class ValidacaoUrlPreco(unittest.TestCase):
    def _motivos(self, p):
        return validar_produtos([p], dominio_loja="www.kabum.com.br")

    def test_urls_hostis_sao_descartadas(self):
        for url in (
            "javascript:alert(1)",
            "//www.kabum.com.br/produto/1",
            "/produto/1",
            "https://kabum.com.br.evil.com/x",
            "https://evilkabum.com.br/x",
            "ftp://www.kabum.com.br/x",
        ):
            with self.subTest(url=url):
                r = self._motivos(prod(url=url))
                self.assertEqual(len(r.validos), 0, url)

    def test_subdominio_legitimo_aceito(self):
        self.assertEqual(len(self._motivos(prod(url="https://www.kabum.com.br/produto/1")).validos), 1)

    def test_precos_limite(self):
        for preco in (Decimal("0"), Decimal("-1"), Decimal("NaN"), Decimal("Infinity"), None, "abc", Decimal("100000"), Decimal("1.999")):
            with self.subTest(preco=preco):
                self.assertEqual(len(self._motivos(prod(preco=preco)).validos), 0)
        self.assertEqual(len(self._motivos(prod(preco=Decimal("0.01"))).validos), 1)
        self.assertEqual(len(self._motivos(prod(preco=Decimal("99999.99"))).validos), 1)

    def test_nome_vazio_ou_so_espacos(self):
        for nome in ("", "   ", None):
            self.assertEqual(len(self._motivos(prod(nome_produto=nome)).validos), 0)


class FrontEstatico(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.js = (RAIZ / "web" / "app.js").read_text(encoding="utf-8")

    def test_sem_sinks_de_xss(self):
        for sink in ("innerHTML", "outerHTML", "insertAdjacentHTML", "document.write", "eval("):
            self.assertNotIn(sink, self.js, f"uso de {sink} em app.js")

    def test_endpoints_chamados_existem_na_api(self):
        from api.main import app

        rotas = set(app.openapi()["paths"])
        chamados = set(re.findall(r'api\("(/api/[^"]+)"', self.js))
        self.assertTrue(chamados)
        self.assertLessEqual(chamados, rotas)


class ApiEntradasHostis(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        try:
            from fastapi.testclient import TestClient
            from api.main import app

            cls.client = TestClient(app, raise_server_exceptions=False)
            cls.client.get("/api/kpis").raise_for_status()
        except Exception as erro:
            raise unittest.SkipTest(f"API/banco indisponivel: {erro}")

    def test_parametros_invalidos_422(self):
        for url in (
            "/api/produtos?page=-1", "/api/produtos?page=0", "/api/produtos?por_pagina=101",
            "/api/produtos?ordem=x", "/api/menores-precos?limite=0", "/api/maiores-precos?limite=0", "/api/maiores-precos?limite=51",
            "/api/execucoes?limite=101",
            "/api/produtos/historico",
        ):
            with self.subTest(url=url):
                self.assertEqual(self.client.get(url).status_code, 422)

    def test_injecao_e_curingas_nao_quebram(self):
        total = self.client.get("/api/produtos").json()["total"]
        for q in ("'; DROP TABLE sites;--", '"aspas"', "<script>alert(1)</script>", "%%%"):
            with self.subTest(q=q):
                r = self.client.get("/api/produtos", params={"q": q})
                self.assertEqual(r.status_code, 200)
                self.assertEqual(r.json()["total"], 0)
        for q in ("%", "_", "\\"):  # curingas LIKE sao escapados: nao devem casar tudo
            with self.subTest(q=q):
                r = self.client.get("/api/produtos", params={"q": q})
                self.assertEqual(r.status_code, 200)
                self.assertLess(r.json()["total"], total)

    def test_pagina_alem_do_fim_retorna_lista_vazia(self):
        r = self.client.get("/api/produtos?page=99999&por_pagina=100").json()
        self.assertEqual(r["itens"], [])

    def test_byte_nul_rejeitado_com_422(self):
        for campo in ("q", "loja", "categoria"):
            with self.subTest(campo=campo):
                self.assertEqual(self.client.get("/api/produtos", params={campo: "a\x00b"}).status_code, 422)
        self.assertEqual(self.client.get("/api/menores-precos", params={"categoria": "a\x00b"}).status_code, 422)
        self.assertEqual(self.client.get("/api/maiores-precos", params={"categoria": "a\x00b"}).status_code, 422)
        self.assertEqual(self.client.get("/api/produtos/historico", params={"nome": "a\x00b"}).status_code, 422)

    def test_historico_inexistente_404(self):
        self.assertEqual(self.client.get("/api/produtos/historico?id=zzzzzz").status_code, 404)

    def test_raiz_e_estaticos(self):
        for caminho, tipo in (("/", "text/html"), ("/app.js", "javascript"), ("/styles.css", "text/css")):
            r = self.client.get(caminho)
            self.assertEqual(r.status_code, 200, caminho)
            self.assertIn(tipo, r.headers["content-type"])
        self.assertEqual(self.client.get("/%2e%2e/.env").status_code, 404)


class IntegracaoNaoDeixaLixoNoDev(unittest.TestCase):
    def test_integracao_pichau_usa_transacao_com_rollback(self):
        fonte = (RAIZ / "tests" / "test_pichau_perifericos_flow.py").read_text(encoding="utf-8")
        self.assertIn("def tearDown", fonte)
        self.assertRegex(fonte, r"tearDown[\s\S]{0,400}\.rollback\(\)")
        self.assertIn("create_savepoint", fonte)
        self.assertNotIn("SessionLocal", fonte)  # nada de sessoes que confirmam no banco real


if __name__ == "__main__":
    unittest.main()
