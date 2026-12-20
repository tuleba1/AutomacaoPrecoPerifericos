"""Ranking dos mais caros: API (/api/maiores-precos), servico e front."""

import unittest
from datetime import datetime
from pathlib import Path
from unittest.mock import Mock, patch

from api.services import consultas

WEB = Path(__file__).resolve().parents[1] / "web"


def linha(site, nome, preco, tipo="mouse", **kw):
    base = {"id_site": site, "nome_site": f"L{site}", "tipo_produto": tipo, "nome_produto": nome, "marca": "M",
            "preco": preco, "preco_original": None, "disponivel": True, "url_produto": f"https://x/{site}",
            "data_pesquisa": datetime.now()}
    base.update(kw)
    return base


class RankingTests(unittest.TestCase):
    def _rodar(self, fn, linhas, **kw):
        with patch.object(consultas, "buscar_precos_atuais", return_value=linhas):
            return fn(Mock(), categoria=None, limite=kw.pop("limite", 5), **kw)

    def test_desc_limite_e_menores_inalterado(self):
        linhas = [linha(i, f"Mouse Modelo {i}", 10 * i) for i in range(1, 8)]
        caros = self._rodar(consultas.maiores_precos, linhas, limite=3)
        self.assertEqual([i["preco"] for i in caros[0]["itens"]], [70, 60, 50])
        baratos = self._rodar(consultas.menores_precos, linhas, limite=3)
        self.assertEqual([i["preco"] for i in baratos[0]["itens"]], [10, 20, 30])

    def test_preco_do_produto_e_o_menor_entre_lojas(self):
        linhas = [linha(1, "Mouse Gamer X", 500), linha(2, "Mouse Gamer X", 300), linha(3, "Mouse Y", 400)]
        caros = self._rodar(consultas.maiores_precos, linhas)
        itens = caros[0]["itens"]
        self.assertEqual([(i["nome"], i["preco"], i["loja"]) for i in itens], [("Mouse Y", 400, "L3"), ("Mouse Gamer X", 300, "L2")])

    def test_relevancia_validade_e_disponibilidade(self):
        linhas = [linha(1, "Mouse Pad Gamer", 999), linha(2, "Mouse A", 50),
                  linha(3, "Mouse B", 900, disponivel=False), linha(4, "Mouse C", 800, data_pesquisa=datetime(2020, 1, 1))]
        caros = self._rodar(consultas.maiores_precos, linhas)
        self.assertEqual([i["nome"] for i in caros[0]["itens"]], ["Mouse A"])

    def test_ordem_de_categorias_e_grupo_iguais_aos_menores(self):
        linhas = [linha(1, "SSD X", 100, "ssd"), linha(2, "Mouse X", 100), linha(3, "Monitor X", 100, "monitores-gamer")]
        a = [c["categoria"] for c in self._rodar(consultas.maiores_precos, linhas)]
        b = [c["categoria"] for c in self._rodar(consultas.menores_precos, linhas)]
        self.assertEqual(a, b)


class ApiMaioresPrecosTests(unittest.TestCase):
    def setUp(self):
        from fastapi.testclient import TestClient
        from api.main import app

        self.client = TestClient(app)

    def test_validacoes(self):
        for q in ("limite=0", "limite=51", "grupo=games", "categoria=a%00b"):
            self.assertEqual(self.client.get(f"/api/maiores-precos?{q}").status_code, 422, q)

    def test_resposta_ordenada_desc(self):
        r = self.client.get("/api/maiores-precos", params={"limite": 3})
        if r.status_code != 200:
            self.skipTest("banco indisponivel")
        for cat in r.json():
            precos = [i["preco"] for i in cat["itens"]]
            self.assertEqual(precos, sorted(precos, reverse=True))
            self.assertLessEqual(len(precos), 3)


class FrontTests(unittest.TestCase):
    def test_front_tem_filtro_ranking(self):
        html = (WEB / "index.html").read_text(encoding="utf-8")
        js = (WEB / "app.js").read_text(encoding="utf-8")
        self.assertIn('id="filtro-ranking"', html)
        self.assertIn('data-ordem="baratos"', html)
        self.assertIn('data-ordem="caros"', html)
        self.assertIn("/api/maiores-precos", js)
        self.assertIn("reqRanking", js)
        self.assertNotIn("innerHTML", js)

    def test_aria_pressed_inicial_e_alternancia(self):
        import re

        html = (WEB / "index.html").read_text(encoding="utf-8")
        js = (WEB / "app.js").read_text(encoding="utf-8")
        for bloco in ("filtro-grupo", "filtro-ranking"):
            trecho = html[html.index(f'id="{bloco}"'):]
            botoes = re.findall(r"<button[^>]*class=\"aba[^>]*>", trecho.split("</div>")[0])
            self.assertTrue(botoes)
            for b in botoes:
                esperado = "true" if "aba ativo" in b else "false"
                self.assertIn(f'aria-pressed="{esperado}"', b)
        self.assertIn('setAttribute("aria-pressed"', js)

    def test_ranking_titulo_depois_da_resposta_e_erro_tratado(self):
        js = (WEB / "app.js").read_text(encoding="utf-8")
        corpo = js[js.index("async function carregarRanking"):]
        corpo = corpo[:corpo.index("\n}\n")]
        self.assertLess(corpo.index("reqRanking) return"), corpo.index('$("t-ranking").textContent'))
        self.assertIn("catch (e)", corpo)
        self.assertIn("Não foi possível carregar o ranking.", corpo)

    def test_css_flex_wrap_depois_de_display(self):
        css = (WEB / "styles.css").read_text(encoding="utf-8")
        linha = next(l for l in css.splitlines() if l.startswith(".panel-head {"))
        self.assertLess(linha.index("display: flex"), linha.index("flex-wrap"))


if __name__ == "__main__":
    unittest.main()
