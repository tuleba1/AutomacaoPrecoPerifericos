"""Validador de caminho de categoria, checagem de URL final, alternativas de busca e fallback (offline).

Sem rede, sem banco e sem navegador: respostas HTTP e a pagina do Playwright sao falsas.
As fixtures notebooks foram recortadas de paginas reais (22/12/2026).
"""

import ast
import importlib
import sys
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import requests

RAIZ = Path(__file__).resolve().parents[1]
FIXTURES = Path(__file__).resolve().parent / "fixtures"
sys.path.insert(0, str(RAIZ / "tools"))

import validar_caminho_categoria as vcc  # noqa: E402  (ajusta sys.path como a site_factory)

from app.scrapers.base.fallback_caminhos import (  # noqa: E402
    CaminhoSemResultado,
    eh_busca,
    filtrar_se_alternativa,
    path_normalizado,
    pesquisar_com_fallback,
    verificar_url_final,
)
from app.scrapers.base.produto_utils import ProdutoColetado  # noqa: E402
from app.scrapers.kabum.templates.notebooks import KabumNotebooksTemplate  # noqa: E402
from app.scrapers.kabum.templates.perifericos import (  # noqa: E402
    extrair_catalogo,
    extrair_next_data,
    produto_de_item,
)
from app.scrapers.pichau.templates.notebooks import PichauNotebooksTemplate  # noqa: E402
from app.scrapers.relevancia import CATEGORIAS_COM_FILTRO_SCRAPER, nome_pertence_a_categoria  # noqa: E402
from app.scrapers.terabyte.templates.notebooks import TerabyteNotebooksTemplate  # noqa: E402
from app.scrapers.terabyte.templates.perifericos import extrair_cards  # noqa: E402

LOJAS = ("kabum", "pichau", "terabyte")
BASES = {
    "kabum": "https://www.kabum.com.br",
    "pichau": "https://www.pichau.com.br",
    "terabyte": "https://www.terabyteshop.com.br",
}
PRINCIPAL = {"kabum": "/computadores/notebooks", "pichau": "/notebooks", "terabyte": "/notebooks"}
BUSCA = {"kabum": "/busca/notebook", "pichau": "/search?q=notebook", "terabyte": "/busca?str=notebook"}

NOTEBOOKS = [
    "Notebook Acer Aspire 5 Intel Core i5", "Notebook Lenovo IdeaPad Slim 3", "Notebook Gamer Dell G15",
    "Notebook ASUS Vivobook Go 15", "MacBook Air M2 13", "Notebook Samsung Book Core i3",
    "Notebook HP 256 G9", "Notebook Positivo Vision", "Notebook Avell Storm", "Notebook Multilaser Legacy",
]
ACESSORIOS = [
    "Fonte Para Hp 19.5 3.33 Envy", "Bateria Para Notebook Dell Latitude", "Base Para Notebook Zinnia",
    "Carregador Portatil Geonav", "Mochila para Notebook 15", "Memoria Para Notebook Adata 8GB",
    "Tablet TCL Tab11", "Monitor Portatil SuperFrame", "Suporte Para Notebook Fortrek", "Capa para Notebook",
]


def _ler(nome: str) -> str:
    return (FIXTURES / nome).read_text(encoding="utf-8")


def _resposta(url: str, texto: str = "", status: int = 200) -> requests.Response:
    r = requests.Response()
    r.status_code = status
    r._content = texto.encode("utf-8")
    r.encoding = "utf-8"
    r.url = url
    return r


class AvaliarTests(unittest.TestCase):
    URL = "https://www.kabum.com.br/computadores/notebooks"

    def test_aprovado(self):
        r = vcc.avaliar("kabum", self.URL, self.URL + "?page_number=1", NOTEBOOKS)
        self.assertTrue(r["aprovado"])
        self.assertEqual((r["total"], r["percentual"], r["motivos"]), (10, 1.0, []))
        self.assertTrue(r["path_ok"])

    def test_aceita_produtos_coletados_e_barra_final(self):
        produtos = [ProdutoColetado(nome_produto=n, marca=None, preco=1) for n in NOTEBOOKS]
        self.assertTrue(vcc.avaliar("kabum", self.URL, self.URL + "/?x=1", produtos)["aprovado"])

    def test_url_generica_reprova(self):
        r = vcc.avaliar("terabyte", BASES["terabyte"] + "/notebooks", BASES["terabyte"] + "/", NOTEBOOKS)
        self.assertFalse(r["aprovado"])
        self.assertFalse(r["path_ok"])
        self.assertTrue(any("URL final diferente" in m for m in r["motivos"]))

    def test_lista_vazia_reprova(self):
        r = vcc.avaliar("kabum", self.URL, self.URL, [])
        self.assertFalse(r["aprovado"])
        self.assertEqual(r["total"], 0)
        self.assertEqual(r["percentual"], 0.0)

    def test_menos_de_cinco_produtos_reprova(self):
        r = vcc.avaliar("kabum", self.URL, self.URL, NOTEBOOKS[:4])
        self.assertFalse(r["aprovado"])
        self.assertTrue(any("minimo 5" in m for m in r["motivos"]))
        self.assertTrue(vcc.avaliar("kabum", self.URL, self.URL, NOTEBOOKS[:5])["aprovado"])

    def test_cem_por_cento_acessorios_reprova(self):
        r = vcc.avaliar("kabum", self.URL, self.URL, ACESSORIOS)
        self.assertFalse(r["aprovado"])
        self.assertEqual(r["percentual"], 0.0)
        self.assertEqual(r["amostra_aprovados"], [])
        self.assertTrue(r["amostra_reprovados"])

    def test_limiar_exato_aprova_e_logo_abaixo_reprova(self):
        exato = NOTEBOOKS[:7] + ACESSORIOS[:3]  # 70%
        abaixo = NOTEBOOKS[:6] + ACESSORIOS[:4]  # 60%
        self.assertTrue(vcc.avaliar("kabum", self.URL, self.URL, exato)["aprovado"])
        self.assertEqual(vcc.avaliar("kabum", self.URL, self.URL, exato)["percentual"], 0.7)
        r = vcc.avaliar("kabum", self.URL, self.URL, abaixo)
        self.assertFalse(r["aprovado"])
        self.assertTrue(any("limiar" in m for m in r["motivos"]))
        # limiar configuravel
        self.assertTrue(vcc.avaliar("kabum", self.URL, self.URL, abaixo, limiar=0.6)["aprovado"])

    def test_ignorar_path_so_quando_pedido(self):
        final = "https://www.kabum.com.br/computadores/notebooks?search-term=notebook"
        pedida = "https://www.kabum.com.br/busca/notebook"
        self.assertFalse(vcc.avaliar("kabum", pedida, final, NOTEBOOKS)["aprovado"])
        self.assertTrue(vcc.avaliar("kabum", pedida, final, NOTEBOOKS, ignorar_path=True)["aprovado"])

    def test_amostras_limitadas(self):
        r = vcc.avaliar("kabum", self.URL, self.URL, NOTEBOOKS + ACESSORIOS, limiar=0.1)
        self.assertLessEqual(len(r["amostra_aprovados"]), vcc.AMOSTRAS)
        self.assertLessEqual(len(r["amostra_reprovados"]), vcc.AMOSTRAS)


class CaminhosEAlternativasTests(unittest.TestCase):
    def modulo(self, loja):
        return importlib.import_module(f"app.scrapers.{loja}.caminhos")

    def test_caminhos_principais_intactos(self):
        for loja in LOJAS:
            with self.subTest(loja=loja):
                self.assertEqual(self.modulo(loja).CAMINHOS["notebook"], PRINCIPAL[loja])
                self.assertEqual(self.modulo(loja).caminho_categoria("notebook"), PRINCIPAL[loja])

    def test_alternativas_de_notebook_sao_buscas(self):
        for loja in LOJAS:
            with self.subTest(loja=loja):
                self.assertEqual(self.modulo(loja).ALTERNATIVAS["notebook"], (BUSCA[loja],))
                self.assertTrue(eh_busca(BUSCA[loja]))

    def test_caminhos_candidatos(self):
        for loja in LOJAS:
            with self.subTest(loja=loja):
                self.assertEqual(
                    self.modulo(loja).caminhos_candidatos("notebook"), [PRINCIPAL[loja], BUSCA[loja]]
                )

    def test_categoria_sem_alternativa_devolve_so_o_principal(self):
        self.assertEqual(self.modulo("kabum").caminhos_candidatos("mouse"), ["/perifericos/-mouse-gamer"])

    def test_categoria_sem_caminho_ou_desconhecida_devolve_lista_vazia(self):
        self.assertEqual(self.modulo("terabyte").caminhos_candidatos("mousepad"), [])  # None
        self.assertEqual(self.modulo("kabum").caminhos_candidatos("inexistente"), [])

    def test_sem_none_e_sem_duplicatas(self):
        modulo = self.modulo("kabum")
        extras = {"mouse": ("/perifericos/-mouse-gamer", "/busca/mouse", "/busca/mouse"), "acessorios": ("/busca/x",)}
        with patch.dict(modulo.ALTERNATIVAS, extras):
            self.assertEqual(modulo.caminhos_candidatos("mouse"), ["/perifericos/-mouse-gamer", "/busca/mouse"])
            self.assertEqual(modulo.caminhos_candidatos("acessorios"), ["/busca/x"])  # principal None
        for loja in LOJAS:
            for tipo in modulo_tipos(self.modulo(loja)):
                with self.subTest(loja=loja, tipo=tipo):
                    cands = self.modulo(loja).caminhos_candidatos(tipo)
                    self.assertNotIn(None, cands)
                    self.assertEqual(len(cands), len(set(cands)))

    def test_eh_busca_e_path_normalizado(self):
        self.assertTrue(eh_busca("/busca?str=x"))
        self.assertTrue(eh_busca("/search?q=x"))
        self.assertFalse(eh_busca("/notebooks"))
        self.assertEqual(path_normalizado("https://x.com/Notebooks/?a=1#f"), "/notebooks")
        self.assertEqual(path_normalizado("https://x.com"), "")


def modulo_tipos(modulo):
    return list(modulo.CAMINHOS)


class VerificarUrlFinalTests(unittest.TestCase):
    def test_ignora_query_barra_final_e_caixa(self):
        for final in (
            "https://x.com/notebooks", "https://x.com/notebooks/", "https://x.com/notebooks?page=2",
            "https://x.com/Notebooks",
        ):
            with self.subTest(final=final):
                verificar_url_final("https://x.com/notebooks?pageSize=200", final)

    def test_redirecionamento_levanta_valueerror_claro(self):
        with self.assertRaises(ValueError) as ctx:
            verificar_url_final("https://x.com/notebooks", "https://x.com/")
        self.assertIsInstance(ctx.exception, CaminhoSemResultado)
        self.assertIn("https://x.com/notebooks", str(ctx.exception))
        self.assertIn("https://x.com/", str(ctx.exception))

    def test_busca_aceita_busca_ou_categoria_principal(self):
        pedida = "https://x.com/busca/notebook"
        for final in (
            "https://x.com/computadores/notebooks?search-term=notebook",
            "https://x.com/computadores/notebooks",
            "https://x.com/busca/notebook",
            "https://x.com/busca/notebook?page=2",
        ):
            with self.subTest(final=final):
                verificar_url_final(pedida, final, busca=True, principal="/computadores/notebooks")

    def test_busca_redirecionada_para_home_ou_outra_categoria_falha(self):
        pedida = "https://x.com/busca/notebook"
        for final in ("https://x.com/", "https://x.com/hardware/ssd", "https://x.com/computadores/notebooks-acessorios"):
            with self.subTest(final=final):
                with self.assertRaises(CaminhoSemResultado):
                    verificar_url_final(pedida, final, busca=True, principal="/computadores/notebooks")
        # sem principal informado, so o path de busca vale
        with self.assertRaises(CaminhoSemResultado):
            verificar_url_final(pedida, "https://x.com/computadores/notebooks", busca=True)


class FalsoNavegador:
    """Pagina Playwright falsa: `redirecionamentos` mapeia path pedido -> URL final."""

    def __init__(self, html_por_path, redirecionamentos=None, status=200):
        self.html_por_path = html_por_path
        self.redirecionamentos = redirecionamentos or {}
        self.status = status
        self.url = ""
        self.visitadas = []

    def goto(self, url, **_):
        self.visitadas.append(url)
        path = url.split(".com.br", 1)[1].split("?")[0]
        self.url = self.redirecionamentos.get(path, url)
        final_path = self.url.split(".com.br", 1)[1].split("?")[0]
        self._html = self.html_por_path.get(final_path, "<html></html>")
        return SimpleNamespace(status=self.status)

    def title(self):
        return "Terabyte Shop"

    def wait_for_timeout(self, _):
        pass

    def content(self):
        return self._html

    def evaluate(self, _):
        return 0


def _terabyte(pagina):
    t = TerabyteNotebooksTemplate()
    t.max_paginas = 1
    t._page = pagina
    return t


class TerabyteUrlFinalTests(unittest.TestCase):
    HTML = _ler("terabyte_notebooks_cards.html")

    def test_url_final_igual_passa(self):
        t = _terabyte(FalsoNavegador({"/notebooks": self.HTML}))
        r = t._navegar("https://www.terabyteshop.com.br/notebooks")
        self.assertEqual(r.url, "https://www.terabyteshop.com.br/notebooks")

    def test_redirecionamento_para_pagina_generica_levanta(self):
        t = _terabyte(FalsoNavegador({"/": self.HTML}, {"/notebooks": "https://www.terabyteshop.com.br/"}))
        with self.assertRaises(ValueError) as ctx:
            t._navegar("https://www.terabyteshop.com.br/notebooks")
        self.assertIn("Redirecionado", str(ctx.exception))

    def test_barra_final_e_query_nao_contam(self):
        t = _terabyte(FalsoNavegador(
            {"/notebooks/": self.HTML}, {"/notebooks": "https://www.terabyteshop.com.br/notebooks/?x=1"}
        ))
        t._navegar("https://www.terabyteshop.com.br/notebooks")

    def test_404_vira_caminho_sem_resultado_e_outros_4xx_continuam_erro(self):
        with self.assertRaises(CaminhoSemResultado):
            _terabyte(FalsoNavegador({}, status=404))._navegar("https://www.terabyteshop.com.br/x")
        with self.assertRaises(ValueError) as ctx:
            _terabyte(FalsoNavegador({}, status=500))._navegar("https://www.terabyteshop.com.br/x")
        self.assertNotIsInstance(ctx.exception, CaminhoSemResultado)


class KabumTests(unittest.TestCase):
    HTML = _ler("kabum_notebooks_next_data.html")

    def _template(self, respostas):
        t = KabumNotebooksTemplate()
        t.max_paginas = 1
        t.pausa_segundos = 0
        t.session = MagicMock()
        t.session.get.side_effect = lambda url, **kw: respostas(url)
        return t

    def test_extracao_do_next_data_real(self):
        items = extrair_catalogo(extrair_next_data(self.HTML))["data"]
        produtos = [produto_de_item(i) for i in items]
        self.assertEqual(len(produtos), 8)
        self.assertTrue(all(p.preco > 0 for p in produtos))
        aprovados = [p.nome_produto for p in produtos if nome_pertence_a_categoria("notebook", p.nome_produto)]
        self.assertEqual(len(aprovados), 6)  # 5 "Notebook ..." + MacBook; fora: Fonte e Bateria

    def test_url_final_diferente_levanta(self):
        t = self._template(lambda url: _resposta("https://www.kabum.com.br/", self.HTML))
        with self.assertRaises(ValueError) as ctx:
            t._pesquisar_caminho("notebook", "/computadores/notebooks")
        self.assertIn("Redirecionado", str(ctx.exception))

    def test_principal_ok_nao_chama_a_busca_e_nao_filtra(self):
        t = self._template(lambda url: _resposta(url, self.HTML))
        t.pesquisar_produto("notebooks")
        self.assertEqual(t.session.get.call_count, 1)
        self.assertEqual(t.caminho_usado, "/computadores/notebooks")
        self.assertFalse(t.usou_alternativa)
        produtos, descartados = t.extrair_produtos()
        self.assertEqual(len(produtos), 8)  # sem filtro: o filtro fica a cargo da validacao

    def test_principal_404_usa_a_busca_e_filtra_acessorios(self):
        def respostas(url):
            if "/busca/notebook" in url:
                return _resposta("https://www.kabum.com.br/computadores/notebooks?search-term=notebook", self.HTML)
            return _resposta(url, "", 404)

        t = self._template(respostas)
        t.pesquisar_produto("notebook")
        self.assertEqual(t.caminho_usado, "/busca/notebook")
        self.assertTrue(t.usou_alternativa)
        produtos, descartados = t.extrair_produtos()
        nomes = [p.nome_produto for p in produtos]
        self.assertEqual(len(nomes), 6)
        self.assertEqual(descartados, 2)
        self.assertFalse(any(n.startswith(("Fonte", "Bateria")) for n in nomes))

    def test_bloqueio_403_nao_aciona_o_fallback(self):
        t = self._template(lambda url: _resposta(url, "", 403))
        with self.assertRaises(ValueError) as ctx:
            t.pesquisar_produto("notebook")
        self.assertNotIsInstance(ctx.exception, CaminhoSemResultado)
        self.assertIn("Bloqueio", str(ctx.exception))
        self.assertEqual(t.session.get.call_count, 1)

    def test_todos_falham_lista_as_tentativas(self):
        t = self._template(lambda url: _resposta(url, "", 404))
        with self.assertRaises(ValueError) as ctx:
            t.pesquisar_produto("notebook")
        msg = str(ctx.exception)
        self.assertIn("/computadores/notebooks", msg)
        self.assertIn("/busca/notebook", msg)
        self.assertEqual(t.session.get.call_count, 2)
        self.assertIsNone(t.caminho_usado)

    def test_categoria_sem_caminho_continua_com_erro_antigo(self):
        t = self._template(lambda url: _resposta(url, self.HTML))
        with self.assertRaises(ValueError) as ctx:
            t.pesquisar_produto("acessorios")
        self.assertIn("sem caminho confirmado", str(ctx.exception))
        t.session.get.assert_not_called()


class PichauTests(unittest.TestCase):
    HTML = _ler("pichau_notebooks_cards.html")

    def _template(self, respostas):
        with patch.object(PichauNotebooksTemplate, "_carregar_cache"):
            t = PichauNotebooksTemplate()
        t.max_paginas = 1
        t._cookies_obtidos_em = time.time()
        t._pagina_inicial = _resposta(BASES["pichau"] + "/", "<html></html>")
        t.session = MagicMock()
        t.session.get.side_effect = lambda url, **kw: respostas(url)
        return t

    def test_extracao_dos_cards_reais(self):
        t = self._template(lambda url: _resposta(url, self.HTML))
        t._html_paginas_pesquisa = [self.HTML]
        produtos, descartados = t.extrair_produtos()
        self.assertEqual(len(produtos), 8)
        self.assertEqual(descartados, 1)  # card esgotado, sem preco
        self.assertTrue(all(p.preco > 0 for p in produtos))
        self.assertEqual(t.motivos_extracao, {"esgotado_sem_preco": 1})

    def test_url_do_caminho_aceita_query(self):
        t = self._template(lambda url: None)
        self.assertEqual(t._url_do_caminho("/notebooks"), "https://www.pichau.com.br/notebooks")
        self.assertEqual(t._url_do_caminho("/search?q=notebook"), "https://www.pichau.com.br/search?q=notebook")

    def test_principal_ok_nao_chama_a_busca(self):
        t = self._template(lambda url: _resposta(url, self.HTML))
        t.pesquisar_produto("notebook")
        self.assertEqual(t.session.get.call_count, 1)
        self.assertEqual(t.caminho_usado, "/notebooks")
        self.assertFalse(t.usou_alternativa)
        self.assertIn("/notebooks?pageSize=", t.session.get.call_args.args[0])

    def test_url_final_diferente_levanta(self):
        t = self._template(lambda url: _resposta(BASES["pichau"] + "/", self.HTML))
        with self.assertRaises(ValueError) as ctx:
            t._coletar_paginas_resultado("notebook", BASES["pichau"] + "/notebooks")
        self.assertIn("Redirecionado", str(ctx.exception))

    def test_principal_redireciona_e_usa_a_busca_filtrando(self):
        def respostas(url):
            if "/search" in url:
                return _resposta(url, self.HTML)
            return _resposta(BASES["pichau"] + "/", self.HTML)  # redirecionado para a home

        t = self._template(respostas)
        t.pesquisar_produto("notebook")
        self.assertEqual(t.caminho_usado, "/search?q=notebook")
        self.assertTrue(t.usou_alternativa)
        self.assertIn("q=notebook", t.session.get.call_args.args[0])
        produtos, descartados = t.extrair_produtos()
        self.assertEqual(len(produtos), 7)  # a "Estacao de Trabalho" foi filtrada
        self.assertEqual(descartados, 2)
        self.assertTrue(all(p.nome_produto.startswith("Notebook") for p in produtos))

    def test_bloqueio_nao_aciona_o_fallback(self):
        for status in (403, 429, 503):
            with self.subTest(status=status):
                t = self._template(lambda url, s=status: _resposta(url, "", s))
                with self.assertRaises(ValueError) as ctx:
                    t.pesquisar_produto("notebook")
                self.assertNotIsInstance(ctx.exception, CaminhoSemResultado)
                self.assertEqual(t.session.get.call_count, 1)

    def test_404_nas_duas_lista_as_tentativas(self):
        t = self._template(lambda url: _resposta(url, "", 404))
        with self.assertRaises(ValueError) as ctx:
            t.pesquisar_produto("notebook")
        self.assertIn("/notebooks", str(ctx.exception))
        self.assertIn("/search?q=notebook", str(ctx.exception))

    def test_termo_livre_segue_o_fluxo_antigo_sem_fallback(self):
        t = self._template(lambda url: _resposta(url, self.HTML))
        t.pesquisar_produto("cooler")
        self.assertIn("/perifericos/cooler", t.session.get.call_args.args[0])
        self.assertIsNone(t.caminho_usado)


class TerabyteFallbackTests(unittest.TestCase):
    HTML = _ler("terabyte_notebooks_cards.html")

    def test_extracao_dos_cards_reais(self):
        produtos, descartados = extrair_cards(self.HTML)
        self.assertEqual((len(produtos), descartados), (6, 1))
        self.assertTrue(all(p.preco > 0 for p in produtos))

    def test_principal_ok_nao_visita_a_busca(self):
        pagina = FalsoNavegador({"/notebooks": self.HTML})
        t = _terabyte(pagina)
        t.pesquisar_produto("notebook")
        self.assertEqual(len(pagina.visitadas), 1)
        self.assertEqual(t.caminho_usado, "/notebooks")
        produtos, _ = t.extrair_produtos()
        self.assertEqual(len(produtos), 6)  # sem filtro na principal

    def test_principal_redirecionada_usa_a_busca_e_filtra(self):
        pagina = FalsoNavegador(
            {"/busca": self.HTML}, {"/notebooks": "https://www.terabyteshop.com.br/"}
        )
        t = _terabyte(pagina)
        t.pesquisar_produto("notebook")
        self.assertEqual(t.caminho_usado, "/busca?str=notebook")
        self.assertTrue(t.usou_alternativa)
        self.assertEqual(len(pagina.visitadas), 2)
        produtos, descartados = t.extrair_produtos()
        self.assertEqual(len(produtos), 5)  # o Tablet foi filtrado
        self.assertEqual(descartados, 2)  # 1 esgotado + 1 tablet
        self.assertFalse(any(p.nome_produto.startswith("Tablet") for p in produtos))

    def test_todos_falham_lista_as_tentativas(self):
        pagina = FalsoNavegador({}, {"/notebooks": BASES["terabyte"] + "/", "/busca": BASES["terabyte"] + "/"})
        t = _terabyte(pagina)
        with self.assertRaises(ValueError) as ctx:
            t.pesquisar_produto("notebook")
        self.assertIn("/notebooks", str(ctx.exception))
        self.assertIn("/busca?str=notebook", str(ctx.exception))

    def test_bloqueio_cloudflare_nao_aciona_o_fallback(self):
        pagina = FalsoNavegador({}, status=403)
        pagina.title = lambda: "Just a moment..."
        t = _terabyte(pagina)
        t.espera_desafio_segundos = -1
        with self.assertRaises(ValueError) as ctx:
            t.pesquisar_produto("notebook")
        self.assertNotIsInstance(ctx.exception, CaminhoSemResultado)
        self.assertIn("Cloudflare", str(ctx.exception))
        self.assertEqual(len(pagina.visitadas), 1)


class LacoDeFallbackTests(unittest.TestCase):
    """O laco generico com templates falsos."""

    def test_principal_ok_nao_chama_a_busca(self):
        chamadas = []
        t = SimpleNamespace()
        r = pesquisar_com_fallback(t, ["/a", "/busca"], "/a", lambda c: chamadas.append(c) or "ok")
        self.assertEqual((r, chamadas), ("ok", ["/a"]))
        self.assertEqual((t.caminho_usado, t.usou_alternativa), ("/a", False))

    def test_principal_falha_e_usa_a_busca(self):
        def executar(caminho):
            if caminho == "/a":
                raise CaminhoSemResultado("sem cards")
            return "da-busca"

        t = SimpleNamespace()
        self.assertEqual(pesquisar_com_fallback(t, ["/a", "/busca"], "/a", executar), "da-busca")
        self.assertEqual((t.caminho_usado, t.usou_alternativa), ("/busca", True))

    def test_principal_none_usa_a_alternativa(self):
        t = SimpleNamespace()
        pesquisar_com_fallback(t, ["/busca"], None, lambda c: "x")
        self.assertTrue(t.usou_alternativa)

    def test_todos_falham_lista_as_tentativas(self):
        def executar(caminho):
            raise CaminhoSemResultado(f"falhou {caminho}")

        t = SimpleNamespace()
        with self.assertRaises(ValueError) as ctx:
            pesquisar_com_fallback(t, ["/a", "/busca"], "/a", executar)
        msg = str(ctx.exception)
        self.assertIn("/a (falhou /a)", msg)
        self.assertIn("/busca (falhou /busca)", msg)
        self.assertIsNone(t.caminho_usado)

    def test_bloqueio_propaga_sem_tentar_a_busca(self):
        chamadas = []

        def executar(caminho):
            chamadas.append(caminho)
            raise ValueError("Bloqueio detectado (HTTP 403)")

        with self.assertRaises(ValueError) as ctx:
            pesquisar_com_fallback(SimpleNamespace(), ["/a", "/busca"], "/a", executar)
        self.assertNotIsInstance(ctx.exception, CaminhoSemResultado)
        self.assertEqual(chamadas, ["/a"])

    def test_busca_aplica_filtro_mesmo_fora_do_filtro_do_scraper(self):
        produtos = [ProdutoColetado(nome_produto=n, marca=None, preco=1) for n in ("Notebook Acer X", "Mochila para Notebook")]
        alternativo = SimpleNamespace(usou_alternativa=True)
        principal = SimpleNamespace(usou_alternativa=False)
        validos, descartados = filtrar_se_alternativa(alternativo, produtos, 3, "notebook")
        self.assertEqual([p.nome_produto for p in validos], ["Notebook Acer X"])
        self.assertEqual(descartados, 4)
        self.assertEqual(filtrar_se_alternativa(principal, produtos, 3, "notebook"), (produtos, 3))

    def test_filtro_da_busca_vale_para_categoria_fora_do_filtro_do_scraper(self):
        self.assertNotIn("mouse", CATEGORIAS_COM_FILTRO_SCRAPER)
        produtos = [ProdutoColetado(nome_produto=n, marca=None, preco=1) for n in ("Mouse Gamer Logitech", "Suporte para mouse")]
        validos, _ = filtrar_se_alternativa(SimpleNamespace(usou_alternativa=True), produtos, 0, "mouse")
        self.assertEqual([p.nome_produto for p in validos], ["Mouse Gamer Logitech"])


class RelevanciaNotebookPendenciasTests(unittest.TestCase):
    def test_base_e_fonte_como_especificacao_de_notebook_real_passam(self):
        for nome in (
            "Notebook Dell Vostro Core i5 Fonte 65W 16GB",
            "Notebook Gamer Acer Nitro Fontes Dual 230W",
            "Notebook Lenovo ThinkPad Base 8GB SSD 256GB",
        ):
            with self.subTest(nome=nome):
                self.assertTrue(nome_pertence_a_categoria("notebook", nome))

    def test_base_e_fonte_acessorios_continuam_rejeitados(self):
        for nome in (
            "Base para Notebook Cooler", "Fonte para Notebook Dell 65W", "Base Para Notebook Zinnia Aria",
            "Carregador Notebook Dell 65W",
        ):
            with self.subTest(nome=nome):
                self.assertFalse(nome_pertence_a_categoria("notebook", nome))

    def test_galaxy_book(self):
        for nome in ("Samsung Galaxy Book4 Intel Core i5", "Samsung Galaxy Book3 Pro 360", "Samsung Galaxy Book Go"):
            with self.subTest(nome=nome):
                self.assertTrue(nome_pertence_a_categoria("notebook", nome))
        for nome in ("Capa para Galaxy Book4", "Samsung Galaxy Buds", "Samsung Galaxy S24", "Pelicula Galaxy Book4"):
            with self.subTest(nome=nome):
                self.assertFalse(nome_pertence_a_categoria("notebook", nome))

    def test_outro_tipo_no_inicio_do_nome(self):
        for nome in (
            "Memoria Notebook Hiksemi, 4GB (1x4GB), DDR3", "Tablet TCL Tab11, 11 Pol", "Monitor Portatil 15.6 Notebook",
            "SSD Notebook Kingston 480GB",
        ):
            with self.subTest(nome=nome):
                self.assertFalse(nome_pertence_a_categoria("notebook", nome))
        # especificacao no meio do nome nao reprova notebook que nao comeca pelo tipo
        self.assertTrue(nome_pertence_a_categoria("notebook", "Acer Aspire 5 Notebook 16GB SSD 512GB"))

    def test_notebook_entra_no_filtro_do_scraper(self):
        self.assertIn("notebook", CATEGORIAS_COM_FILTRO_SCRAPER)

    def test_nomes_reais_das_fixtures_sem_falso_negativo(self):
        nomes = [p.nome_produto for p in extrair_cards(_ler("terabyte_notebooks_cards.html"))[0]]
        nomes += [produto_de_item(i).nome_produto for i in extrair_catalogo(extrair_next_data(_ler("kabum_notebooks_next_data.html")))["data"]]
        rejeitados = [n for n in nomes if not nome_pertence_a_categoria("notebook", n)]
        self.assertEqual(
            sorted(n.split()[0] for n in rejeitados), ["Bateria", "Fonte", "Tablet"], rejeitados
        )


class FerramentaTests(unittest.TestCase):
    ARQUIVO = RAIZ / "tools" / "validar_caminho_categoria.py"

    def test_nao_importa_guarda_ambiente_nem_banco(self):
        arvore = ast.parse(self.ARQUIVO.read_text(encoding="utf-8"))
        importados = set()
        for no in ast.walk(arvore):
            if isinstance(no, ast.Import):
                importados.update(a.name for a in no.names)
            elif isinstance(no, ast.ImportFrom):
                importados.add(no.module or "")
                importados.update(a.name for a in no.names)
        texto = " ".join(importados)
        for proibido in ("guarda_ambiente", "database", "SiteFactory", "site_factory", "ExecucaoPesquisa", "sqlalchemy"):
            with self.subTest(proibido=proibido):
                self.assertNotIn(proibido, texto)

    def test_codigo_de_saida(self):
        aprovada = {"loja": "kabum", "categoria": "notebook", "principal": "/x", "candidatos": [], "aprovado": "/x"}
        reprovada = dict(aprovada, loja="pichau", aprovado=None)
        with patch.object(vcc, "validar_loja", side_effect=[aprovada, aprovada]), \
                patch("builtins.print"):
            self.assertEqual(vcc.main(["--lojas", "kabum", "terabyte"]), 0)
        with patch.object(vcc, "validar_loja", side_effect=[aprovada, reprovada]), \
                patch("builtins.print"):
            self.assertEqual(vcc.main(["--lojas", "kabum", "pichau"]), 1)

    def test_categoria_desconhecida_e_erro_de_uso(self):
        with patch("sys.stderr"):
            self.assertEqual(vcc.main(["--categorias", "xyz"]), 2)

    def test_json(self):
        reprovada = {"loja": "pichau", "categoria": "notebook", "principal": "/x", "candidatos": [], "aprovado": None}
        saida = []
        with patch.object(vcc, "validar_loja", return_value=reprovada), \
                patch("builtins.print", side_effect=lambda *a, **k: saida.append(a[0] if a else "")):
            codigo = vcc.main(["--lojas", "pichau", "--json"])
        self.assertEqual(codigo, 1)
        self.assertEqual(__import__("json").loads(saida[0])[0]["loja"], "pichau")

    def test_validar_loja_avalia_principal_e_alternativas_com_template_falso(self):
        html = _ler("kabum_notebooks_next_data.html")

        class Falso(KabumNotebooksTemplate):
            def __init__(self):
                super().__init__()
                self.session = MagicMock()
                self.session.get.side_effect = lambda url, **kw: _resposta(
                    "https://www.kabum.com.br/computadores/notebooks"
                    + ("?search-term=notebook" if "/busca/" in url else ""),
                    html,
                )

            def acessar_pagina(self, url, _tentativa=0):
                return _resposta(url, "x")

        with patch.object(vcc, "_criar_template", side_effect=lambda loja, cat: Falso()):
            r = vcc.validar_loja("kabum", "notebook", 1, 0.7)
        self.assertEqual([c["tipo"] for c in r["candidatos"]], ["principal", "alternativa"])
        self.assertEqual(r["aprovado"], "/computadores/notebooks")
        # principal com 8 itens (6 de notebook = 75%) aprovada; a busca sai filtrada (100%)
        self.assertEqual(r["candidatos"][0]["total"], 8)
        self.assertEqual(r["candidatos"][1]["total"], 6)
        self.assertEqual(r["candidatos"][1]["percentual"], 1.0)


if __name__ == "__main__":
    unittest.main()
