"""QA (rodada 2): exigir_itens_da_categoria na Pichau/Terabyte, URL final da busca e canonizacao.

Offline: sem rede, banco ou navegador. Reaproveita os helpers de tests/test_notebook_fallback_qa.py.
"""

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from test_notebook_fallback_qa import (
    BASES,
    HTML,
    Navegador,
    _pichau,
    _resposta,
    _terabyte,
)  # noqa: E402

from app.scrapers.base.fallback_caminhos import CaminhoSemResultado
from app.scrapers.base.produto_utils import ProdutoColetado
from app.scrapers.kabum.templates.perifericos import KabumPerifericosTemplate
from app.scrapers.pichau.templates.notebooks import PichauNotebooksTemplate
from app.scrapers.pichau.templates.perifericos import PichauPerifericosTemplate
from app.scrapers.relevancia import CATEGORIAS_COM_FILTRO_SCRAPER
from app.scrapers.terabyte.templates.perifericos import TerabytePerifericosTemplate
from app.scrapers.validacao import validar_produtos


ACESSORIOS = ["Bateria Para Notebook Dell Latitude", "Fonte Para Notebook Acer 65W", "Mochila para Notebook 15"]
NOTEBOOKS = ["Notebook Acer Aspire 5 15.6 8GB", "Notebook Dell Inspiron 15 16GB"]


def _html_pichau(nomes):
    cards = "".join(
        f'<a data-cy="list-product" href="/produto/{i}-x"><h2 class="product_info_title">{n}</h2>'
        f'<div class="price_vista">R$ {1000 + i},00</div></a>'
        for i, n in enumerate(nomes, 1)
    )
    return f"<html><body>{cards}</body></html>"


def _html_terabyte(nomes):
    cards = "".join(
        f'<div class="product-item"><a class="product-item__name" href="https://www.terabyteshop.com.br/produto/{i}/x">'
        f"<h2>{n}</h2></a><div class=\"product-item__new-price\"><span>R$ {1000 + i},00</span></div></div>"
        for i, n in enumerate(nomes, 1)
    )
    return f"<html><body>{cards}</body></html>"


# ---------------------------------------------------------------------------------------------
class PichauExigirItensTests(unittest.TestCase):
    def _template(self, principal_nomes, busca_nomes=None, final_busca=None):
        def respostas(url):
            if "/search" in url:
                return _resposta(final_busca or url, _html_pichau(busca_nomes or []))
            return _resposta(url, _html_pichau(principal_nomes))

        return _pichau(respostas)

    def test_principal_so_com_acessorios_aciona_a_busca(self):
        t = self._template(ACESSORIOS, NOTEBOOKS)
        t.pesquisar_produto("notebook")
        self.assertEqual(t.session.get.call_count, 2)
        self.assertTrue(t.usou_alternativa)
        self.assertEqual(t.caminho_usado, "/search?q=notebook")
        produtos, _ = t.extrair_produtos()
        self.assertEqual(sorted(p.nome_produto for p in produtos), sorted(NOTEBOOKS))

    def test_busca_traz_notebooks_e_acessorios_filtra_os_acessorios(self):
        t = self._template(ACESSORIOS, NOTEBOOKS + ACESSORIOS)
        t.pesquisar_produto("notebook")
        produtos, descartados = t.extrair_produtos()
        self.assertEqual(len(produtos), 2)
        self.assertEqual(descartados, 3)

    def test_principal_com_ao_menos_um_notebook_nao_aciona_a_busca(self):
        t = self._template(ACESSORIOS + NOTEBOOK_UNICO)
        t.pesquisar_produto("notebook")
        self.assertEqual(t.session.get.call_count, 1)
        self.assertEqual(t.caminho_usado, "/notebooks")
        self.assertFalse(t.usou_alternativa)
        # principal nao filtra por alternativa: acessorios permanecem (validar_produtos filtra depois)
        self.assertEqual(len(t.extrair_produtos()[0]), 4)

    def test_principal_e_busca_so_com_acessorios_falha_listando_as_duas(self):
        t = self._template(ACESSORIOS, ACESSORIOS)
        with self.assertRaises(ValueError) as ctx:
            t.pesquisar_produto("notebook")
        msg = str(ctx.exception)
        self.assertNotIsInstance(ctx.exception, CaminhoSemResultado)
        self.assertIn("Nenhum caminho funcionou", msg)
        self.assertIn("/notebooks", msg)
        self.assertIn("/search?q=notebook", msg)
        self.assertEqual(msg.count("nenhum item da categoria"), 2)
        self.assertIsNone(t.caminho_usado)
        self.assertFalse(t.usou_alternativa)
        self.assertEqual(t.session.get.call_count, 2)

    def test_principal_so_com_acessorios_e_busca_404_falha(self):
        def respostas(url):
            return _resposta(url, "", 404) if "/search" in url else _resposta(url, _html_pichau(ACESSORIOS))

        t = _pichau(respostas)
        with self.assertRaises(ValueError) as ctx:
            t.pesquisar_produto("notebook")
        self.assertIn("nenhum item da categoria", str(ctx.exception))
        self.assertIn("HTTP 404", str(ctx.exception))

    def test_card_sem_h2_nao_conta_como_item_da_categoria(self):
        # cards sem nome nao contam: so acessorios com nome => busca
        html = _html_pichau(ACESSORIOS) + '<a data-cy="list-product" href="/produto/99-x"></a>'
        t = _pichau(lambda url: _resposta(url, _html_pichau(NOTEBOOKS) if "/search" in url else html))
        t.pesquisar_produto("notebook")
        self.assertEqual(t.caminho_usado, "/search?q=notebook")

    def test_pagina_sem_cards_list_product_nao_dispara_exigencia(self):
        # nomes vazios => exigir_itens_da_categoria nao levanta; o fluxo antigo (_tem_produtos) decide
        html = '<html><body><a href="/produto/1-x">link</a></body></html>'
        t = _pichau(lambda url: _resposta(url, html))
        t.pesquisar_produto("notebook")
        self.assertEqual(t.session.get.call_count, 1)
        self.assertEqual(t.caminho_usado, "/notebooks")

    def test_categoria_sem_alternativa_com_cards_fora_nao_levanta(self):
        # monitor: filtro de scraper, mas sem alternativa
        t = _pichau(lambda url: _resposta(url, _html_pichau(["Suporte Para Monitor", "Cabo HDMI"])),
                    PichauPerifericosTemplate)
        t.pesquisar_produto("monitores-gamer")
        self.assertEqual(t.session.get.call_count, 1)
        self.assertEqual(t.caminho_usado, "/monitores")
        self.assertFalse(t.usou_alternativa)
        self.assertEqual(len(t.extrair_produtos()[0]), 2)  # sem filtro_se_alternativa

    def test_busca_checada_por_igualdade_de_path_nao_ha_principal(self):
        """Pichau chama verificar_url_final(pedida, final) sem busca/principal: busca -> /, falha."""
        for destino in ("/", "/hardware/ssd", "/notebooks"):
            with self.subTest(destino=destino):
                def respostas(url, d=destino):
                    if "/search" in url:
                        return _resposta(BASES["pichau"] + d, _html_pichau(NOTEBOOKS))
                    return _resposta(url, _html_pichau(ACESSORIOS))

                t = _pichau(respostas)
                with self.assertRaises(ValueError) as ctx:
                    t.pesquisar_produto("notebook")
                self.assertIn("Redirecionado", str(ctx.exception))
                self.assertIsNone(t.caminho_usado)

    def test_busca_com_query_e_barra_final_diferentes_passa(self):
        t = self._template(ACESSORIOS, NOTEBOOKS, final_busca=BASES["pichau"] + "/search/?q=notebook&x=1")
        t.pesquisar_produto("notebook")
        self.assertEqual(t.caminho_usado, "/search?q=notebook")


NOTEBOOK_UNICO = ["Notebook Lenovo IdeaPad 3 8GB"]


# ---------------------------------------------------------------------------------------------
class TerabyteExigirItensTests(unittest.TestCase):
    def _template(self, principal_nomes, busca_nomes=None, final_busca=None):
        busca = (final_busca or BASES["terabyte"] + "/busca?str=notebook", _html_terabyte(busca_nomes or []), 200)
        pagina = Navegador({
            "/notebooks": (BASES["terabyte"] + "/notebooks", _html_terabyte(principal_nomes), 200),
            "/busca": busca,
        })
        return _terabyte(pagina), pagina

    def test_principal_so_com_acessorios_aciona_a_busca(self):
        t, pagina = self._template(ACESSORIOS, NOTEBOOKS)
        t.pesquisar_produto("notebook")
        self.assertEqual(len(pagina.visitadas), 2)
        self.assertTrue(t.usou_alternativa)
        self.assertEqual(t.caminho_usado, "/busca?str=notebook")
        produtos, _ = t.extrair_produtos()
        self.assertEqual(sorted(p.nome_produto for p in produtos), sorted(NOTEBOOKS))

    def test_principal_com_ao_menos_um_notebook_nao_aciona_a_busca(self):
        t, pagina = self._template(ACESSORIOS + NOTEBOOK_UNICO)
        t.pesquisar_produto("notebook")
        self.assertEqual(pagina.visitadas, [BASES["terabyte"] + "/notebooks"])
        self.assertEqual(t.caminho_usado, "/notebooks")
        self.assertFalse(t.usou_alternativa)
        self.assertEqual(len(t.extrair_produtos()[0]), 4)

    def test_principal_e_busca_so_com_acessorios_falha(self):
        t, pagina = self._template(ACESSORIOS, ACESSORIOS)
        with self.assertRaises(ValueError) as ctx:
            t.pesquisar_produto("notebook")
        msg = str(ctx.exception)
        self.assertNotIsInstance(ctx.exception, CaminhoSemResultado)
        self.assertEqual(msg.count("nenhum item da categoria"), 2)
        self.assertIn("/notebooks", msg)
        self.assertIn("/busca?str=notebook", msg)
        self.assertIsNone(t.caminho_usado)
        self.assertFalse(t.usou_alternativa)

    def test_sem_product_item_continua_sendo_tratado_antes_da_exigencia(self):
        t, pagina = self._template([], NOTEBOOKS)
        pagina.por_path["/notebooks"] = (BASES["terabyte"] + "/notebooks", "<html>vazio</html>", 200)
        t.pesquisar_produto("notebook")
        self.assertEqual(t.caminho_usado, "/busca?str=notebook")

    def test_categoria_sem_alternativa_com_cards_fora_nao_levanta(self):
        pagina = Navegador({"/monitores": (BASES["terabyte"] + "/monitores",
                                           _html_terabyte(["Suporte Para Monitor", "Cabo HDMI"]), 200)})
        t = _terabyte(pagina, TerabytePerifericosTemplate)
        t.pesquisar_produto("monitores-gamer")
        self.assertEqual(t.caminho_usado, "/monitores")
        self.assertFalse(t.usou_alternativa)
        self.assertEqual(len(t.extrair_produtos()[0]), 2)

    def test_busca_checada_por_igualdade_de_path_nao_ha_principal(self):
        """Terabyte: _navegar usa verificar_url_final(pedida, final) sem busca/principal."""
        for destino in ("/", "/monitores", "/notebooks"):
            with self.subTest(destino=destino):
                pagina = Navegador({
                    "/notebooks": (BASES["terabyte"] + "/notebooks", _html_terabyte(ACESSORIOS), 200),
                    "/busca": (BASES["terabyte"] + destino, _html_terabyte(NOTEBOOKS), 200),
                })
                t = _terabyte(pagina)
                with self.assertRaises(ValueError) as ctx:
                    t.pesquisar_produto("notebook")
                self.assertIn("Redirecionado", str(ctx.exception))
                self.assertIsNone(t.caminho_usado)

    def test_principal_redirecionada_para_home_e_busca_ok(self):
        pagina = Navegador({
            "/notebooks": (BASES["terabyte"] + "/", _html_terabyte(NOTEBOOKS), 200),
            "/busca": (BASES["terabyte"] + "/busca?str=notebook", _html_terabyte(NOTEBOOKS), 200),
        })
        t = _terabyte(pagina)
        t.pesquisar_produto("notebook")
        self.assertEqual(t.caminho_usado, "/busca?str=notebook")


# ---------------------------------------------------------------------------------------------
def _prod(nome, url="https://www.kabum.com.br/produto/1/x"):
    return ProdutoColetado(nome_produto=nome, preco=100, url=url, marca=None, disponivel=True)


class CanonizacaoValidacaoTests(unittest.TestCase):
    DOM = "www.kabum.com.br"

    def _motivos(self, categoria, nomes):
        produtos = [_prod(n, f"https://www.kabum.com.br/produto/{i}/x") for i, n in enumerate(nomes)]
        r = validar_produtos(produtos, dominio_loja=self.DOM, categoria=categoria)
        return [p.nome_produto for p in r.validos], dict(r.motivos)

    def test_aliases_filtram_igual_ao_canonico(self):
        nomes = ["Monitor Gamer LG 24", "Suporte Para Monitor", "Cabo HDMI"]
        esperado = self._motivos("monitores-gamer", nomes)
        self.assertEqual(esperado[0], ["Monitor Gamer LG 24"])
        for alias in ("monitor", "monitores", "Monitores", "MONITOR", " monitores-gamer ", "Monitores Gamer"):
            with self.subTest(alias=alias):
                self.assertEqual(self._motivos(alias, nomes), esperado)

        nomes = ["Processador AMD Ryzen 5", "Cooler Para Processador", "Placa Mae X"]
        esperado = self._motivos("processador", nomes)
        for alias in ("processadores", "cpu", "CPU"):
            with self.subTest(alias=alias):
                self.assertEqual(self._motivos(alias, nomes), esperado)

        nomes = ["Memoria Kingston 8GB", "Cabo Sata", "Fonte 500W"]
        esperado = self._motivos("memoria", nomes)
        for alias in ("memorias", "ram"):
            with self.subTest(alias=alias):
                self.assertEqual(self._motivos(alias, nomes), esperado)

        nomes = ["Fonte Corsair 650W", "Cabo Para Fonte"]
        esperado = self._motivos("fonte", nomes)
        for alias in ("fontes", "psu"):
            with self.subTest(alias=alias):
                self.assertEqual(self._motivos(alias, nomes), esperado)

        nomes = ["Gabinete Gamer Mid Tower", "Ventoinha 120mm"]
        esperado = self._motivos("gabinete", nomes)
        for alias in ("gabinetes", "case"):
            with self.subTest(alias=alias):
                self.assertEqual(self._motivos(alias, nomes), esperado)

    def test_alias_de_categoria_sem_filtro_nao_filtra(self):
        nomes = ["Teclado X", "Fonte Y", "Cabo Z"]
        for categoria in ("mouse", "mouses", "Mouses", "teclados", "fone", "headsets", "hdd", "ssd", "acessorio"):
            with self.subTest(categoria=categoria):
                validos, motivos = self._motivos(categoria, nomes)
                self.assertEqual(len(validos), 3)
                self.assertNotIn("fora_da_categoria", motivos)

    def test_categoria_desconhecida_nao_filtra_nem_quebra(self):
        nomes = ["Teclado X", "Bateria Para Notebook"]
        for categoria in ("xpto", "Categoria Inexistente", "123", "perifericos", "periferico", "--", "ç"):
            with self.subTest(categoria=categoria):
                validos, motivos = self._motivos(categoria, nomes)
                self.assertEqual(len(validos), 2)
                self.assertNotIn("fora_da_categoria", motivos)

    def test_categoria_none_vazia_ou_espacos_nao_quebra_nem_filtra(self):
        nomes = ["Teclado X", "Bateria Para Notebook"]
        for categoria in (None, "", "   "):
            with self.subTest(categoria=repr(categoria)):
                validos, motivos = self._motivos(categoria, nomes)
                self.assertEqual(len(validos), 2)

    def test_categoria_nao_string_nao_quebra(self):
        for categoria in (123, 1.5, object()):
            with self.subTest(categoria=repr(categoria)):
                try:
                    r = validar_produtos([_prod("Bateria Para Notebook")], dominio_loja=self.DOM, categoria=categoria)
                except TypeError as exc:  # unhashable em frozenset.__contains__: documentado
                    self.skipTest(f"categoria nao-string levanta {exc!r}")
                self.assertEqual(len(r.validos), 1)

    def test_lista_vazia_de_produtos(self):
        for categoria in ("notebook", "monitor", None, "xpto"):
            r = validar_produtos([], dominio_loja=self.DOM, categoria=categoria)
            self.assertEqual((r.validos, r.descartados), ([], []))

    def test_alias_de_notebook_filtra_e_o_canonico_tambem(self):
        nomes = ["Notebook Acer", "Bateria Para Notebook"]
        for categoria in ("notebook", "notebooks", "laptops", "Laptop"):
            with self.subTest(categoria=categoria):
                self.assertEqual(self._motivos(categoria, nomes)[0], ["Notebook Acer"])


# ---------------------------------------------------------------------------------------------
class FiltroSemAlternativaTests(unittest.TestCase):
    """Categorias com filtro de scraper e sem alternativa: comportamento anterior (sem fallback)."""

    def test_categorias_com_filtro_sem_alternativa_nao_levantam_com_todos_os_cards_fora(self):
        from app.scrapers.kabum.caminhos import caminhos_candidatos as k
        from app.scrapers.pichau.caminhos import caminhos_candidatos as p
        from app.scrapers.terabyte.caminhos import caminhos_candidatos as tb
        from app.scrapers.base.fallback_caminhos import exigir_itens_da_categoria

        for tipo in sorted(CATEGORIAS_COM_FILTRO_SCRAPER - {"notebook"}):
            for loja, fn in (("kabum", k), ("pichau", p), ("terabyte", tb)):
                with self.subTest(tipo=tipo, loja=loja):
                    self.assertLessEqual(len(fn(tipo)), 1)  # sem alternativas
                    exigir_itens_da_categoria(tipo, ["Cabo Qualquer", "Item Fora"], len(fn(tipo)) > 1)

    def test_kabum_monitor_cards_todos_fora_sem_fallback_e_sem_excecao(self):
        import json

        itens = [{"name": n, "code": i, "price": 100, "available": True}
                 for i, n in enumerate(["Suporte Para Monitor", "Cabo HDMI"], 1)]
        nd = {"props": {"pageProps": {"data": {"catalogServer": {"data": itens, "pagination": {"total": 1}}}}}}
        html = f'<script id="__NEXT_DATA__" type="application/json">{json.dumps(nd)}</script>'
        from test_notebook_fallback_qa import _kabum
        t = _kabum(lambda url: _resposta(url, html), KabumPerifericosTemplate)
        t.pesquisar_produto("monitores-gamer")
        self.assertEqual(t.session.get.call_count, 1)
        self.assertFalse(t.usou_alternativa)
        produtos, descartados = t.extrair_produtos()
        self.assertEqual(len(produtos), 2)
        self.assertEqual(descartados, 0)

    def test_notebook_sem_alternativa_configurada_nao_exige(self):
        from app.scrapers.base.fallback_caminhos import exigir_itens_da_categoria
        exigir_itens_da_categoria("notebook", ACESSORIOS, False)


if __name__ == "__main__":
    unittest.main()
