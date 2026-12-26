"""Categoria notebook (grupo notebooks) nos scrapers, relevancia, tools, API e front (offline)."""

import importlib
import sys
import unittest
from decimal import Decimal
from pathlib import Path
from unittest.mock import MagicMock, patch

try:
    from fastapi.testclient import TestClient
except Exception:
    TestClient = None

from app.scrapers.site_factory import SiteFactory  # ajusta sys.path antes dos patches 'scrapers.*'
from app.scrapers.base.produto_utils import ProdutoColetado, inferir_marca
from app.scrapers.categorias import (
    GRUPOS,
    LOJAS_SUPORTADAS,
    canonico,
    canonicos_do_grupo,
    grupo_de,
    suporta,
)
from app.scrapers.relevancia import (
    CATEGORIAS_COM_FILTRO_LISTAGEM,
    CATEGORIAS_COM_FILTRO_SCRAPER,
    nome_pertence_a_categoria,
)
from app.scrapers.validacao import validar_produtos

RAIZ = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RAIZ / "tools"))

import inserir_tipos_produto  # noqa: E402
import migrar_tipos_produto_categoria  # noqa: E402

BASES = {
    "pichau": "https://www.pichau.com.br",
    "kabum": "https://www.kabum.com.br",
    "terabyte": "https://www.terabyteshop.com.br",
}
CAMINHO_ESPERADO = {"pichau": "/notebooks", "kabum": "/computadores/notebooks", "terabyte": "/notebooks"}


class CategoriasNotebookTests(unittest.TestCase):
    def test_normalizacao_para_notebook(self):
        for entrada in ("notebook", "Notebook", "Notebooks", "NOTEBOOKS", "laptop", "Laptops", "  laptops  "):
            with self.subTest(entrada=entrada):
                self.assertEqual(canonico(entrada), "notebook")

    def test_nao_confunde_com_outras_categorias(self):
        for entrada in ("notebook-gamer", "note", "computador"):
            self.assertIsNone(canonico(entrada), entrada)

    def test_grupo(self):
        self.assertIn("notebooks", GRUPOS)
        self.assertEqual(grupo_de("notebook"), "notebooks")
        self.assertEqual(grupo_de("laptop"), "notebooks")
        self.assertEqual(canonicos_do_grupo("notebooks"), ["notebook"])
        self.assertEqual(canonicos_do_grupo("Notebooks"), ["notebook"])

    def test_suporta_nas_tres_lojas(self):
        for loja in LOJAS_SUPORTADAS:
            for entrada in ("notebook", "notebooks", "laptop"):
                with self.subTest(loja=loja, entrada=entrada):
                    self.assertTrue(suporta(loja, entrada))

    def test_caminhos(self):
        for loja, caminho in CAMINHO_ESPERADO.items():
            modulo = importlib.import_module(f"app.scrapers.{loja}.caminhos")
            self.assertEqual(modulo.caminho_categoria("notebook"), caminho)


def _templates():
    with patch("scrapers.pichau.pichau_scraper.PichauScraper._carregar_cache"):
        return {loja: SiteFactory.criar_template_categoria(loja, "notebooks") for loja in LOJAS_SUPORTADAS}


class FactoryEUrlTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.templates = _templates()

    def _url(self, loja, termo):
        t = self.templates[loja]
        return t._montar_url_produto(termo) if loja == "pichau" else t._montar_url_categoria(termo)

    def test_factory_devolve_classe_certa_e_subclasse_de_perifericos(self):
        # a factory importa por "scrapers.*" (sys.path), nao "app.scrapers.*"
        from scrapers.kabum.templates.notebooks import KabumNotebooksTemplate
        from scrapers.kabum.templates.perifericos import KabumPerifericosTemplate
        from scrapers.pichau.templates.notebooks import PichauNotebooksTemplate
        from scrapers.pichau.templates.perifericos import PichauPerifericosTemplate
        from scrapers.terabyte.templates.notebooks import TerabyteNotebooksTemplate
        from scrapers.terabyte.templates.perifericos import TerabytePerifericosTemplate

        esperado = {
            "pichau": (PichauNotebooksTemplate, PichauPerifericosTemplate),
            "kabum": (KabumNotebooksTemplate, KabumPerifericosTemplate),
            "terabyte": (TerabyteNotebooksTemplate, TerabytePerifericosTemplate),
        }
        for loja, (classe, base) in esperado.items():
            with self.subTest(loja=loja):
                self.assertIs(type(self.templates[loja]), classe)
                self.assertIsInstance(self.templates[loja], base)

    def test_factory_grupo_notebooks_loja_invalida(self):
        self.assertIsNone(SiteFactory.criar_template_categoria("outraloja", "notebooks"))

    def test_alias_e_canonico_geram_mesma_url_esperada(self):
        for loja in LOJAS_SUPORTADAS:
            esperado = BASES[loja] + CAMINHO_ESPERADO[loja]
            for termo in ("notebook", "notebooks", "laptop", "laptops", "Notebooks", " Laptop "):
                with self.subTest(loja=loja, termo=termo):
                    self.assertEqual(self._url(loja, termo), esperado)

    def test_pichau_preserva_prefixo_do_path_com_paginacao(self):
        t = self.templates["pichau"]
        url = t._montar_url_produto("laptop")
        self.assertEqual(url, "https://www.pichau.com.br/notebooks")
        paginada = t._url_com_pagina(url, 2, t.tamanho_pagina)
        self.assertTrue(paginada.startswith("https://www.pichau.com.br/notebooks?"), paginada)
        self.assertIn("page=2", paginada)
        self.assertIn(f"pageSize={t.tamanho_pagina}", paginada)

    def test_pichau_prefixo_nao_vira_perifericos(self):
        url = self.templates["pichau"]._montar_url_produto("notebook")
        self.assertNotIn("/perifericos", url)
        self.assertNotIn("/hardware", url)


class RelevanciaNotebookTests(unittest.TestCase):
    ACEITA = [
        "Notebook Gamer Acer Nitro V15", "Notebook Lenovo IdeaPad Slim 3", "MacBook Air M2",
        "Acer Aspire 5 Notebook 15.6", "Notebook Dell Inspiron teclado retroiluminado",
        "Laptop ASUS Vivobook", "Chromebook Samsung",
    ]
    REJEITA = [
        "Mochila para Notebook", "Capa para Notebook 15", "Suporte para Notebook", "Notebook Cooler Base",
        "Carregador Notebook Dell", "Bateria para Notebook", "Mouse para Notebook", "Mouse Sem Fio Notebook",
        "Headset Notebook", "Smart TV 55",
    ]

    def test_aceita(self):
        for nome in self.ACEITA:
            for cat in ("notebook", "notebooks", "laptop"):
                with self.subTest(nome=nome, cat=cat):
                    self.assertTrue(nome_pertence_a_categoria(cat, nome))

    def test_rejeita(self):
        for nome in self.REJEITA:
            with self.subTest(nome=nome):
                self.assertFalse(nome_pertence_a_categoria("notebook", nome))

    def test_rejeita_outros_perifericos_no_nome(self):
        for nome in ("Webcam para Notebook", "Monitor Notebook Portatil", "Fone para Notebook"):
            with self.subTest(nome=nome):
                self.assertFalse(nome_pertence_a_categoria("notebook", nome))

    def test_nome_vazio_ou_estranho(self):
        for nome in ("", "   ", "Abacaxi"):
            with self.subTest(nome=nome):
                self.assertFalse(nome_pertence_a_categoria("notebook", nome))

    def test_acentos_e_caixa(self):
        self.assertTrue(nome_pertence_a_categoria("notebook", "NOTEBOOK GAMER ACER"))
        self.assertFalse(nome_pertence_a_categoria("notebook", "MOCHILA PARA NOTEBOOK"))

    def test_regressao_outras_categorias_mantem_comportamento(self):
        # "notebook" continua palavra de acessorio fora da propria categoria
        casos = [
            ("mouse", "Suporte para notebook", False),
            ("mouse", "Mouse para notebook", True),  # comeca pelo tipo: regra primaria
            ("monitores-gamer", "Suporte para notebook", False),
            ("mousepad", "Suporte para notebook", False),
            ("mouse", "Mouse Gamer Logitech G203", True),
            ("monitores-gamer", "Monitor Gamer AOC 24", True),
            ("mousepad", "Mousepad Gamer Pichau", True),
        ]
        for cat, nome, esperado in casos:
            with self.subTest(cat=cat, nome=nome):
                self.assertEqual(nome_pertence_a_categoria(cat, nome), esperado)

    def test_notebook_nos_filtros_de_scraper_e_listagem(self):
        self.assertIn("notebook", CATEGORIAS_COM_FILTRO_SCRAPER)
        self.assertIn("notebook", CATEGORIAS_COM_FILTRO_LISTAGEM)

    def test_categoria_none_ou_sem_regra_aceita(self):
        self.assertTrue(nome_pertence_a_categoria(None, "Mochila para Notebook"))


class MarcaEPrecoNotebookTests(unittest.TestCase):
    def test_inferir_marca(self):
        self.assertEqual(inferir_marca("Notebook Gamer Acer Nitro V15"), "Acer")
        self.assertEqual(inferir_marca("Laptop Lenovo IdeaPad 3"), "Lenovo")
        self.assertEqual(inferir_marca("Notebook Dell Inspiron 15"), "Dell")
        self.assertEqual(inferir_marca("Notebooks Samsung Book"), "Samsung")

    def test_preco_alto_de_notebook_nao_e_rejeitado(self):
        for preco in ("15000", "15000.00", "39999.99"):
            p = ProdutoColetado(nome_produto="Notebook Gamer Acer Nitro V15", marca="Acer", preco=Decimal(preco))
            with self.subTest(preco=preco):
                r = validar_produtos([p])
                self.assertEqual(len(r.validos), 1)
                self.assertEqual(r.motivos, {})

    def test_limite_de_preco_continua_valendo(self):
        p = ProdutoColetado(nome_produto="Notebook Gamer X", marca="X", preco=Decimal("100000"))
        self.assertEqual(validar_produtos([p]).motivos, {"preco_muito_alto": 1})


class ToolsNotebookTests(unittest.TestCase):
    def test_tipos_para_inserir_inclui_notebook(self):
        pares = dict(inserir_tipos_produto._tipos_para_inserir())
        for tipo in ("notebook", "notebooks", "laptop"):
            with self.subTest(tipo=tipo):
                self.assertEqual(pares.get(tipo), "notebooks")

    def test_pares_unicos_sem_duplicar(self):
        pares = inserir_tipos_produto._pares_unicos()
        self.assertEqual(len(pares), len(set(pares)))
        self.assertIn(("notebook", "notebooks"), pares)

    def test_aplicar_insere_tipos_notebook_via_mock(self):
        sessao = MagicMock()
        sessao.execute.return_value.rowcount = 1
        sessao.execute.return_value.scalar.return_value = None
        sessao.execute.return_value.first.return_value = None
        inserir_tipos_produto.aplicar(sessao)
        inserts = [c for c in sessao.execute.call_args_list if "INSERT" in str(c.args[0]).upper()]
        self.assertEqual(len(inserts), len(inserir_tipos_produto._pares_unicos()))
        por_tipo = {c.args[1]["tipo_produto"]: c.args[1] for c in inserts}
        for tipo in ("notebook", "notebooks", "laptop"):
            with self.subTest(tipo=tipo):
                self.assertIn(tipo, por_tipo)
                self.assertEqual(por_tipo[tipo]["categoria_template"], "notebooks")

    def test_migracao_mapeia_notebook_para_notebooks(self):
        sessao = MagicMock()
        sessao.execute.return_value.rowcount = 1
        migrar_tipos_produto_categoria._atualizar_categorias(sessao)
        por_categoria = {}
        for chamada in sessao.execute.call_args_list:
            params = chamada.args[1]
            por_categoria[params["categoria"]] = params["tipos"]
        self.assertIn("notebooks", por_categoria)
        self.assertEqual(set(por_categoria["notebooks"]), {"notebook", "notebooks", "laptop"})
        for categoria, tipos in por_categoria.items():
            if categoria != "notebooks":
                self.assertFalse({"notebook", "notebooks", "laptop"} & set(tipos), categoria)


class _Sessao:
    def __init__(self):
        self.chamadas = []

    def execute(self, sql, params=None):
        self.chamadas.append((str(sql), params or {}))
        r = MagicMock()
        r.all.return_value = []
        r.mappings.return_value.all.return_value = []
        return r


@unittest.skipIf(TestClient is None, "httpx nao instalado")
class ApiNotebookTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from api.deps import get_session
        from api.main import app

        cls.app = app
        cls.sessao = _Sessao()
        app.dependency_overrides[get_session] = lambda: cls.sessao
        cls.client = TestClient(app)

    @classmethod
    def tearDownClass(cls):
        cls.app.dependency_overrides.clear()

    def setUp(self):
        self.sessao.chamadas.clear()

    def test_grupo_notebooks_aceito_nas_rotas(self):
        for rota in ("/api/produtos", "/api/menores-precos", "/api/maiores-precos"):
            with self.subTest(rota=rota):
                self.assertEqual(self.client.get(rota, params={"grupo": "notebooks"}).status_code, 200)

    def test_grupo_notebooks_filtra_tipos_do_grupo(self):
        self.client.get("/api/produtos", params={"grupo": "notebooks"})
        tipos = set(self.sessao.chamadas[0][1]["tipos_grupo"])
        self.assertTrue({"notebook", "notebooks", "laptop", "laptops"} <= tipos)
        self.assertFalse({"mouse", "processador", "monitores-gamer"} & tipos)

    def test_grupo_invalido_continua_422(self):
        for g in ("xyz", "Notebooks", "notebook", "notebooks "):
            for rota in ("/api/produtos", "/api/menores-precos", "/api/maiores-precos"):
                with self.subTest(rota=rota, grupo=g):
                    self.assertEqual(self.client.get(rota, params={"grupo": g}).status_code, 422)

    def test_categorias_lista_notebooks(self):
        self.sessao.execute = lambda sql, params=None: MagicMock(all=lambda: [("notebook", 4), ("laptop", 1)])
        try:
            r = self.client.get("/api/categorias")
        finally:
            del self.sessao.execute
        self.assertEqual(r.status_code, 200)
        dados = {d["categoria"]: d for d in r.json()}
        self.assertEqual(dados["notebook"], {"categoria": "notebook", "grupo": "notebooks", "produtos": 5})

    def test_categoria_notebook_alias_igual_canonico(self):
        self.client.get("/api/produtos", params={"categoria": "laptop"})
        self.client.get("/api/produtos", params={"categoria": "notebook"})
        self.assertEqual(self.sessao.chamadas[0][1]["tipos"], self.sessao.chamadas[1][1]["tipos"])


class FrontNotebookTests(unittest.TestCase):
    def test_botao_do_grupo_no_html(self):
        html = (RAIZ / "web" / "index.html").read_text(encoding="utf-8")
        self.assertIn('data-grupo="notebooks"', html)
        self.assertIn(">Notebooks<", html)

    def test_rotulo_no_app_js(self):
        js = (RAIZ / "web" / "app.js").read_text(encoding="utf-8")
        self.assertRegex(js, r"ROTULO_GRUPO\s*=\s*\{[^}]*notebooks:\s*\"Notebooks\"")


if __name__ == "__main__":
    unittest.main()
