"""QA complementar do ranking dos mais caros (sem rede, sem gravar no banco)."""

import re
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


def rodar(fn, linhas, limite=5, categoria=None):
    with patch.object(consultas, "buscar_precos_atuais", return_value=linhas):
        return fn(Mock(), categoria=categoria, limite=limite)


def nomes(r, i=0):
    return [x["nome"] for x in r[i]["itens"]]


class RankingQATests(unittest.TestCase):
    def test_empates_ordem_estavel(self):
        linhas = [linha(1, "Mouse A", 100), linha(2, "Mouse B", 100), linha(3, "Mouse C", 100), linha(4, "Mouse D", 50)]
        self.assertEqual(nomes(rodar(consultas.menores_precos, linhas)), ["Mouse D", "Mouse A", "Mouse B", "Mouse C"])
        caros = nomes(rodar(consultas.maiores_precos, linhas))
        self.assertEqual(caros, ["Mouse A", "Mouse B", "Mouse C", "Mouse D"])
        self.assertEqual(caros, nomes(rodar(consultas.maiores_precos, linhas)))

    def test_menores_identico_ao_anterior(self):
        linhas = [linha(i, f"Mouse {i}", p) for i, p in enumerate([30, 10, 20, 10, 40], 1)]
        antigo = sorted(
            (i for i in rodar(consultas.menores_precos, linhas)[0]["itens"]), key=lambda i: i["preco"]
        )
        self.assertEqual(rodar(consultas.menores_precos, linhas)[0]["itens"], antigo)
        self.assertEqual(rodar(consultas.menores_precos, linhas, 2)[0]["itens"], antigo[:2])

    def test_limite_maior_que_total(self):
        linhas = [linha(1, "Mouse A", 10), linha(2, "Mouse B", 20)]
        self.assertEqual(len(rodar(consultas.maiores_precos, linhas, limite=50)[0]["itens"]), 2)

    def test_categoria_sem_produtos_validos_nao_aparece(self):
        linhas = [linha(1, "Mouse Pad", 10), linha(2, "Mouse X", 5, disponivel=False),
                  linha(3, "Mouse Y", 5, data_pesquisa=datetime(2020, 1, 1)), linha(4, "Teclado Z", 70, "teclado")]
        r = rodar(consultas.maiores_precos, linhas)
        self.assertEqual([c["categoria"] for c in r], ["teclado"])
        self.assertEqual(rodar(consultas.maiores_precos, []), [])

    def test_loja_indisponivel_cara_e_outra_barata(self):
        linhas = [linha(1, "Mouse X", 900, disponivel=False), linha(2, "Mouse X", 100), linha(3, "Mouse Y", 300)]
        itens = rodar(consultas.maiores_precos, linhas)[0]["itens"]
        self.assertEqual([(i["nome"], i["preco"], i["loja"]) for i in itens], [("Mouse Y", 300, "L3"), ("Mouse X", 100, "L2")])

    def test_kit_e_smart_tv_caros_excluidos(self):
        linhas = [linha(1, "Kit Teclado e Mouse", 999), linha(2, "Mouse A", 10),
                  linha(3, "Smart TV 55", 5000, "monitores-gamer"), linha(4, "Combo Gabinete + Fonte", 3000, "gabinete"),
                  linha(5, "Monitor Gamer", 800, "monitores-gamer")]
        r = {c["categoria"]: [i["nome"] for i in c["itens"]] for c in rodar(consultas.maiores_precos, linhas)}
        self.assertEqual(r, {"mouse": ["Mouse A"], "monitores-gamer": ["Monitor Gamer"]})

    def test_acessorios_sem_regra_aparece(self):
        linhas = [linha(1, "Suporte Qualquer", 77, "acessorios"), linha(2, "Kit Xpto", 99, "acessorios")]
        r = rodar(consultas.maiores_precos, linhas)
        self.assertEqual(r[0]["categoria"], "acessorios")
        self.assertEqual(nomes(r), ["Kit Xpto", "Suporte Qualquer"])

    def test_contrato_campos(self):
        r = rodar(consultas.maiores_precos, [linha(1, "Mouse A", 10, preco_original=20)])
        self.assertEqual(set(r[0]), {"categoria", "grupo", "itens"})
        self.assertEqual(r[0]["grupo"], "perifericos")
        self.assertEqual(set(r[0]["itens"][0]), {"id", "nome", "loja", "preco", "preco_original", "url"})


class EndpointQATests(unittest.TestCase):
    def setUp(self):
        from fastapi.testclient import TestClient
        from api.deps import get_session
        from api.main import app

        app.dependency_overrides[get_session] = lambda: Mock()
        self.addCleanup(app.dependency_overrides.pop, get_session, None)
        self.client = TestClient(app)

    def test_alias_gpu_e_contrato_json(self):
        banco = [linha(1, "Placa de Vídeo A", 3000, "placa-de-video"), linha(2, "Placa de Vídeo B", 5000, "gpu"),
                 linha(3, "Mouse A", 10)]

        def falso(session, *, categoria=None, grupo=None, **kw):
            tipos = consultas.tipos_da_categoria(categoria) if categoria else None
            return [r for r in banco if tipos is None or r["tipo_produto"] in tipos]

        with patch.object(consultas, "buscar_precos_atuais", side_effect=falso):
            r = self.client.get("/api/maiores-precos", params={"categoria": "gpu", "limite": 5})
            tudo = self.client.get("/api/maiores-precos")
        self.assertEqual(r.status_code, 200)
        dados = r.json()
        self.assertEqual([c["categoria"] for c in dados], ["placa-de-video"])
        self.assertEqual([i["preco"] for i in dados[0]["itens"]], [5000, 3000])
        self.assertEqual(set(dados[0]["itens"][0]), {"id", "nome", "loja", "preco", "preco_original", "url"})
        self.assertEqual({c["categoria"] for c in tudo.json()}, {"placa-de-video", "mouse"})

    def test_repassa_grupo(self):
        with patch.object(consultas, "buscar_precos_atuais", return_value=[]) as m:
            self.client.get("/api/maiores-precos?grupo=hardware&limite=2")
        self.assertEqual(m.call_args.kwargs["grupo"], "hardware")


class FrontQATests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.js = (WEB / "app.js").read_text(encoding="utf-8")
        cls.html = (WEB / "index.html").read_text(encoding="utf-8")
        m = re.search(r"async function carregarRanking\(\) \{(.*?)\n\}\n", cls.js, re.S)
        assert m, "carregarRanking nao encontrada"
        cls.corpo = m.group(1)

    def test_descarta_resposta_obsoleta(self):
        c = self.corpo
        self.assertRegex(c, r"const minhaReq = \+\+estado\.reqRanking")
        self.assertRegex(c, r"if \(minhaReq !== estado\.reqRanking\) return")
        self.assertLess(c.index("await api("), c.index("minhaReq !== estado.reqRanking"))
        # nada de DOM e atualizado antes da checagem alem do titulo
        self.assertLess(c.index("minhaReq !== estado.reqRanking"), c.index("replaceChildren"))

    def test_titulo_dinamico(self):
        self.assertIn("Maiores preços por categoria", self.corpo)
        self.assertIn("Menores preços por categoria", self.corpo)
        self.assertIn('<h2 id="t-ranking">Menores preços por categoria</h2>', self.html)

    def test_filtros_passam_para_os_dois_endpoints(self):
        self.assertIn('caros ? "/api/maiores-precos" : "/api/menores-precos"', self.corpo)
        self.assertRegex(self.corpo, r"categoria: estado\.categoria, grupo: estado\.grupo")

    def test_grupo_e_categoria_recarregam_ranking(self):
        sel = re.search(r"function selecionarGrupo\(.*?\n\}\n", self.js, re.S).group(0)
        self.assertIn("carregarRanking", sel)
        self.assertRegex(self.js, r'"filtro-categoria"\)\.addEventListener\("change".*carregarRanking\(\)')

    def test_abas_ligadas(self):
        self.assertIn('#filtro-ranking .aba', self.js)
        self.assertEqual(self.html.count('data-ordem="baratos"'), 1)
        self.assertEqual(self.html.count('data-ordem="caros"'), 1)

    def test_sem_html_dinamico(self):
        for arq in ("app.js", "index.html"):
            txt = (WEB / arq).read_text(encoding="utf-8")
            for proibido in ("innerHTML", "outerHTML", "insertAdjacentHTML"):
                self.assertNotIn(proibido, txt, (arq, proibido))


if __name__ == "__main__":
    unittest.main()
