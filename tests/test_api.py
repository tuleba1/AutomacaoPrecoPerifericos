"""Testes da API (leitura) contra o banco DEV. Pulados se httpx/banco indisponiveis."""

import unittest

try:
    from fastapi.testclient import TestClient
except Exception:  # httpx ausente
    TestClient = None

from api.services.consultas import agrupar, categoria_canonica, chave_produto, normalizar
from datetime import datetime


class ConsultasPuras(unittest.TestCase):
    def test_normalizar_e_chave(self):
        self.assertEqual(normalizar("Mouse  Gamer, Botões!"), "mouse gamer botoes")
        self.assertEqual(chave_produto("Logitech", "Mouse G203"), chave_produto("logitech", "mouse  g203"))

    def test_categoria_canonica(self):
        self.assertEqual(categoria_canonica("mouses"), "mouse")
        self.assertEqual(categoria_canonica("fone-de-ouvido"), "headset")

    def test_agrupar_marca_menor_preco_e_ignora_antigo_e_indisponivel(self):
        agora = datetime(2026, 12, 19, 12)

        def linha(site, loja, preco, data=agora, disp=True):
            return {"id_site": site, "nome_site": loja, "tipo_produto": "mouse", "nome_produto": "Mouse G203",
                    "marca": "Logitech", "preco": preco, "preco_original": None, "disponivel": disp,
                    "url_produto": None, "data_pesquisa": data}

        grupos = agrupar([
            linha(1, "Kabum", 100), linha(2, "Pichau", 90), linha(3, "Terabyte", 50, disp=False),
            linha(4, "Outra", 10, data=datetime(2026, 11, 1)),
        ], agora)
        self.assertEqual(len(grupos), 1)
        g = grupos[0]
        self.assertEqual((g["menor_preco"], g["loja_menor_preco"], g["comparavel"]), (90, "Pichau", True))
        self.assertEqual([o["loja"] for o in g["lojas"] if o["menor_preco"]], ["Pichau"])


@unittest.skipIf(TestClient is None, "httpx nao instalado")
class ApiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from api.main import app

        cls.client = TestClient(app)
        try:
            cls.client.get("/api/kpis").raise_for_status()
        except Exception as erro:  # banco indisponivel
            raise unittest.SkipTest(f"API/banco indisponivel: {type(erro).__name__}")

    def test_kpis_lojas_categorias_execucoes(self):
        k = self.client.get("/api/kpis").json()
        self.assertGreater(k["total_produtos"], 0)
        self.assertIn("maior_queda_7d", k)
        self.assertTrue(self.client.get("/api/lojas").json())
        self.assertTrue(self.client.get("/api/categorias").json())
        self.assertEqual(self.client.get("/api/execucoes?limite=3").status_code, 200)

    def test_produtos_busca_ordem_e_paginacao(self):
        r = self.client.get("/api/produtos", params={"q": "mouse", "por_pagina": 5, "ordem": "menor_preco"}).json()
        self.assertLessEqual(len(r["itens"]), 5)
        precos = [p["menor_preco"] for p in r["itens"]]
        self.assertEqual(precos, sorted(precos))
        self.assertEqual(self.client.get("/api/produtos", params={"ordem": "invalida"}).status_code, 422)
        self.assertEqual(self.client.get("/api/produtos", params={"page": 0}).status_code, 422)

    def test_busca_com_sql_malicioso_e_inofensiva(self):
        r = self.client.get("/api/produtos", params={"q": "'; DROP TABLE sites; --"})
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.json()["total"], 0)
        self.assertEqual(self.client.get("/api/lojas").status_code, 200)

    def test_historico_por_id(self):
        item = self.client.get("/api/produtos", params={"por_pagina": 1}).json()["itens"][0]
        h = self.client.get("/api/produtos/historico", params={"id": item["id"]}).json()
        self.assertTrue(h["series"])
        self.assertTrue(h["series"][0]["pontos"])
        self.assertEqual(self.client.get("/api/produtos/historico", params={"id": "naoexiste99"}).status_code, 404)
        self.assertEqual(self.client.get("/api/produtos/historico").status_code, 422)

    def test_menores_precos_e_dashboard_estatico(self):
        r = self.client.get("/api/menores-precos", params={"limite": 3}).json()
        self.assertTrue(all(len(c["itens"]) <= 3 for c in r))
        pagina = self.client.get("/")
        self.assertEqual(pagina.status_code, 200)
        self.assertIn("Preços de Periféricos", pagina.text)


if __name__ == "__main__":
    unittest.main()
