"""QA independente: URL final em outras categorias, fallback, relevancia realista e validador (offline).

Sem rede, sem banco e sem navegador. Complementa tests/test_validar_caminho_categoria.py.
"""

import ast
import json
import re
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

import validar_caminho_categoria as vcc  # noqa: E402

from app.scrapers.base.fallback_caminhos import (  # noqa: E402
    CaminhoSemResultado,
    pesquisar_com_fallback,
    verificar_url_final,
)
from app.scrapers.kabum.templates.notebooks import KabumNotebooksTemplate  # noqa: E402
from app.scrapers.kabum.templates.perifericos import (  # noqa: E402
    KabumPerifericosTemplate,
    extrair_catalogo,
    extrair_next_data,
    produto_de_item,
)
from app.scrapers.pichau.templates.notebooks import PichauNotebooksTemplate  # noqa: E402
from app.scrapers.pichau.templates.perifericos import PichauPerifericosTemplate  # noqa: E402
from app.scrapers.relevancia import nome_pertence_a_categoria  # noqa: E402
from app.scrapers.terabyte.templates.notebooks import TerabyteNotebooksTemplate  # noqa: E402
from app.scrapers.terabyte.templates.perifericos import (  # noqa: E402
    TerabytePerifericosTemplate,
    extrair_cards,
)
from app.scrapers.validacao import validar_produtos  # noqa: E402

BASES = {
    "kabum": "https://www.kabum.com.br",
    "pichau": "https://www.pichau.com.br",
    "terabyte": "https://www.terabyteshop.com.br",
}
# categorias existentes (sem alternativa) por loja
MOUSE = {"kabum": "/perifericos/-mouse-gamer", "pichau": "/perifericos/mouse", "terabyte": "/perifericos/mouse"}
MONITOR = {"kabum": "/computadores/monitores", "pichau": "/monitores", "terabyte": "/monitores"}
NOTEBOOK = {"kabum": "/computadores/notebooks", "pichau": "/notebooks", "terabyte": "/notebooks"}


def _ler(nome):
    return (FIXTURES / nome).read_text(encoding="utf-8")


HTML = {
    "kabum": _ler("kabum_notebooks_next_data.html"),
    "pichau": _ler("pichau_notebooks_cards.html"),
    "terabyte": _ler("terabyte_notebooks_cards.html"),
}


def _resposta(url, texto="", status=200):
    r = requests.Response()
    r.status_code = status
    r._content = texto.encode("utf-8")
    r.encoding = "utf-8"
    r.url = url
    return r


def _kabum(respostas, classe=KabumNotebooksTemplate, max_paginas=1):
    t = classe()
    t.max_paginas = max_paginas
    t.pausa_segundos = 0
    t.session = MagicMock()
    t.session.get.side_effect = lambda url, **kw: respostas(url)
    return t


def _pichau(respostas, classe=PichauNotebooksTemplate, max_paginas=1):
    with patch.object(classe, "_carregar_cache"):
        t = classe()
    t.max_paginas = max_paginas
    t._cookies_obtidos_em = time.time()
    t._pagina_inicial = _resposta(BASES["pichau"] + "/", "<html></html>")
    t.session = MagicMock()
    t.session.get.side_effect = lambda url, **kw: respostas(url)
    return t


class Navegador:
    """Pagina Playwright falsa. `por_path` mapeia path pedido -> (url_final, html, status)."""

    def __init__(self, por_path=None, padrao=None):
        self.por_path = por_path or {}
        self.padrao = padrao
        self.url = ""
        self.visitadas = []
        self._html = ""

    def goto(self, url, **_):
        self.visitadas.append(url)
        path = url.split(".com.br", 1)[1].split("?")[0]
        final, html, status = self.por_path.get(path, self.padrao or (url, "<html></html>", 404))
        self.url, self._html = final, html
        return SimpleNamespace(status=status)

    def title(self):
        return "Terabyte Shop"

    def wait_for_timeout(self, _):
        pass

    def content(self):
        return self._html

    def evaluate(self, _):
        return 0


def _terabyte(pagina, classe=TerabyteNotebooksTemplate):
    t = classe()
    t.max_paginas = 1
    t._page = pagina
    return t


def _executar(loja, categoria_path, final, categoria="mouse"):
    """Roda pesquisar_produto da categoria existente com a URL final dada; devolve o template."""
    if loja == "kabum":
        t = _kabum(lambda url: _resposta(final, HTML["kabum"]), KabumPerifericosTemplate)
    elif loja == "pichau":
        t = _pichau(lambda url: _resposta(final, HTML["pichau"]), PichauPerifericosTemplate)
    else:
        t = _terabyte(
            Navegador({categoria_path.split("?")[0]: (final, HTML["terabyte"], 200)}),
            TerabytePerifericosTemplate,
        )
    t.pesquisar_produto(categoria)
    return t


# ---------------------------------------------------------------------------------------------
class UrlFinalOutrasCategoriasTests(unittest.TestCase):
    """Regressao: a checagem de URL final agora vale para TODAS as categorias."""

    def _variantes(self, loja, caminho):
        base = BASES[loja] + caminho
        return {
            "query": base + "?page=2&utm=x",
            "barra_final": base + "/",
            "caixa": BASES[loja] + caminho.upper(),
            "query_e_barra": base + "/?a=1",
            "fragmento": base + "#topo",
        }

    def test_variantes_equivalentes_passam_em_mouse_e_monitor(self):
        for loja in BASES:
            for categoria, tabela in (("mouse", MOUSE), ("monitores-gamer", MONITOR)):
                for nome, final in self._variantes(loja, tabela[loja]).items():
                    with self.subTest(loja=loja, categoria=categoria, variante=nome):
                        t = _executar(loja, tabela[loja], final, categoria)
                        self.assertEqual(t.caminho_usado, tabela[loja])
                        self.assertFalse(t.usou_alternativa)

    def _falha(self, loja, categoria, tabela, final):
        with self.assertRaises(ValueError) as ctx:
            _executar(loja, tabela[loja], final, categoria)
        self.assertIn("Nenhum caminho funcionou", str(ctx.exception))
        self.assertIn("Redirecionado", str(ctx.exception))

    def test_redirecionamento_para_home_falha(self):
        for loja in BASES:
            for categoria, tabela in (("mouse", MOUSE), ("monitores-gamer", MONITOR)):
                with self.subTest(loja=loja, categoria=categoria):
                    self._falha(loja, categoria, tabela, BASES[loja] + "/")
                    self._falha(loja, categoria, tabela, BASES[loja])

    def test_redirecionamento_para_outra_categoria_falha(self):
        for loja in BASES:
            with self.subTest(loja=loja):
                self._falha(loja, "mouse", MOUSE, BASES[loja] + MONITOR[loja])
                self._falha(loja, "monitores-gamer", MONITOR, BASES[loja] + MOUSE[loja])

    def test_prefixo_igual_mas_mais_longo_falha(self):
        for loja in BASES:
            # notebook fica de fora: tem busca como alternativa (ver teste especifico abaixo)
            for categoria, tabela in (("mouse", MOUSE), ("monitores-gamer", MONITOR)):
                for sufixo in ("-acessorios", "/acessorios", "s", "2"):
                    with self.subTest(loja=loja, categoria=categoria, sufixo=sufixo):
                        final = BASES[loja] + tabela[loja] + sufixo
                        with self.assertRaises(ValueError):
                            _executar(loja, tabela[loja], final, categoria)

    def test_notebook_prefixo_mais_longo_na_principal_cai_na_busca_e_registra_alternativa(self):
        # principal -> /notebooks-acessorios (diverge) => busca; a Kabum nao checa URL na busca
        def respostas(url):
            if "/busca/" in url:
                return _resposta(BASES["kabum"] + "/computadores/notebooks?search-term=notebook", HTML["kabum"])
            return _resposta(BASES["kabum"] + "/computadores/notebooks-acessorios", HTML["kabum"])

        t = _kabum(respostas)
        t.pesquisar_produto("notebook")
        self.assertTrue(t.usou_alternativa)
        self.assertEqual(t.caminho_usado, "/busca/notebook")
        # sem alternativa utilizavel (busca tambem 404) o erro menciona o redirecionamento
        t2 = _kabum(lambda u: _resposta(BASES["kabum"] + "/computadores/notebooks-acessorios", HTML["kabum"])
                    if "/busca/" not in u else _resposta(u, "", 404))
        with self.assertRaises(ValueError) as ctx:
            t2.pesquisar_produto("notebook")
        self.assertIn("Redirecionado", str(ctx.exception))

    def test_kabum_busca_redirecionada_para_home_ou_outra_categoria_falha(self):
        for destino in ("/", "/hardware/ssd-2-5", "/computadores/notebooks-acessorios"):
            with self.subTest(destino=destino):
                t = _kabum(lambda u, d=destino: _resposta(BASES["kabum"] + d, HTML["kabum"])
                           if "/busca/" in u else _resposta(u, "", 404))
                with self.assertRaises(ValueError) as ctx:
                    t.pesquisar_produto("notebook")
                self.assertIn("/busca/notebook", str(ctx.exception))
                self.assertIsNone(t.caminho_usado)

    def test_kabum_busca_aceita_busca_ou_categoria_principal(self):
        for destino in ("/computadores/notebooks?search-term=notebook", "/busca/notebook"):
            with self.subTest(destino=destino):
                t = _kabum(lambda u, d=destino: _resposta(BASES["kabum"] + d, HTML["kabum"])
                           if "/busca/" in u else _resposta(u, "", 404))
                t.pesquisar_produto("notebook")
                self.assertEqual(t.caminho_usado, "/busca/notebook")

    def test_path_normalizado_decodifica_percent_encoding(self):
        from app.scrapers.base.fallback_caminhos import path_normalizado
        self.assertEqual(path_normalizado("https://x/Informática/Notebooks%C3%A7/"), "/informática/notebooksç")
        self.assertEqual(path_normalizado("https://x/inform%C3%A1tica/notebooks%C3%A7"), "/informática/notebooksç")
        verificar_url_final("https://x/inform%C3%A1tica/notebooks", "https://x/informática/notebooks")

    def test_funcao_pura_prefixo_e_caixa(self):
        verificar_url_final("https://x/notebooks", "https://x/NOTEBOOKS/?a=1#f")
        for final in ("https://x/notebooks-acessorios", "https://x/notebook", "https://x/", "https://x/notebooks/x"):
            with self.subTest(final=final):
                with self.assertRaises(CaminhoSemResultado):
                    verificar_url_final("https://x/notebooks", final)

    def test_funcao_pura_bordas_degeneradas(self):
        # url final vazia ou None conta como "/" e diverge de qualquer categoria
        for final in ("", None):
            with self.subTest(final=final):
                with self.assertRaises(CaminhoSemResultado):
                    verificar_url_final("https://x/notebooks", final)
        # host diferente com mesmo path e aceito (so o path e comparado): comportamento documentado
        verificar_url_final("https://x/notebooks", "https://outro-dominio.com/notebooks")


# ---------------------------------------------------------------------------------------------
class FallbackBordasTests(unittest.TestCase):
    @staticmethod
    def _html_kabum(nomes):
        itens = [{"name": n, "code": i, "price": 100, "available": True} for i, n in enumerate(nomes, 1)]
        nd = {"props": {"pageProps": {"data": {"catalogServer": {"data": itens, "pagination": {"total": 1}}}}}}
        return f'<script id="__NEXT_DATA__" type="application/json">{json.dumps(nd)}</script>'

    def test_principal_com_cards_todos_fora_da_categoria_aciona_a_busca(self):
        """Principal com cards, mas nenhum nome pertence a categoria: tenta a busca (e, sem sucesso, falha)."""
        lixo = self._html_kabum(["Fonte Para Hp 19.5", "Bateria Para Notebook Dell", "Base Para Notebook X"])
        t = _kabum(lambda url: _resposta(url, lixo))
        with self.assertRaises(ValueError) as ctx:
            t.pesquisar_produto("notebook")
        self.assertEqual(t.session.get.call_count, 2)  # principal + busca
        self.assertIn("nenhum item da categoria", str(ctx.exception))
        self.assertNotIsInstance(ctx.exception, CaminhoSemResultado)

        # busca devolve notebooks de verdade: usa a alternativa
        bom = self._html_kabum(["Notebook Acer Aspire 5", "Notebook Dell Inspiron 15"])

        def respostas(url):
            if "/busca/" in url:
                return _resposta(BASES["kabum"] + "/computadores/notebooks?search-term=notebook", bom)
            return _resposta(url, lixo)

        t2 = _kabum(respostas)
        t2.pesquisar_produto("notebook")
        self.assertTrue(t2.usou_alternativa)
        self.assertEqual(t2.caminho_usado, "/busca/notebook")

    def test_principal_com_ao_menos_um_item_da_categoria_nao_aciona_a_busca(self):
        html = self._html_kabum(["Fonte Para Hp 19.5", "Notebook Acer Aspire 5"])
        t = _kabum(lambda url: _resposta(url, html))
        t.pesquisar_produto("notebook")
        self.assertEqual(t.session.get.call_count, 1)
        self.assertEqual(t.caminho_usado, "/computadores/notebooks")
        self.assertFalse(t.usou_alternativa)

    def test_categoria_sem_alternativa_nao_aciona_busca_com_cards_fora_da_categoria(self):
        # mouse nao tem alternativas nem filtro: comportamento inalterado
        html = self._html_kabum(["Fonte Para Hp 19.5", "Base Para Notebook X"])
        t = _kabum(lambda url: _resposta(url, html), classe=KabumPerifericosTemplate)
        t.pesquisar_produto("mouse")
        self.assertEqual(t.session.get.call_count, 1)
        self.assertFalse(t.usou_alternativa)

    def test_funcao_exigir_itens_da_categoria(self):
        from app.scrapers.base.fallback_caminhos import exigir_itens_da_categoria
        exigir_itens_da_categoria("notebook", ["Notebook X"], True)
        exigir_itens_da_categoria("notebook", ["Bateria Para Notebook"], False)  # sem alternativas
        exigir_itens_da_categoria("notebook", [], True)  # sem cards: outro tratamento
        exigir_itens_da_categoria("mouse", ["Teclado X"], True)  # sem filtro
        exigir_itens_da_categoria(None, ["x"], True)
        with self.assertRaises(CaminhoSemResultado):
            exigir_itens_da_categoria("notebook", ["Bateria Para Notebook"], True)

    def test_excecao_generica_inesperada_propaga_sem_fallback(self):
        chamadas = []

        def executar(caminho):
            chamadas.append(caminho)
            raise KeyError("campo")

        t = SimpleNamespace()
        with self.assertRaises(KeyError):
            pesquisar_com_fallback(t, ["/a", "/busca/x"], "/a", executar)
        self.assertEqual(chamadas, ["/a"])
        self.assertIsNone(t.caminho_usado)
        self.assertFalse(t.usou_alternativa)

    def test_excecao_generica_em_template_real_propaga(self):
        nd_quebrado = '<script id="__NEXT_DATA__" type="application/json">{"props": {}}</script>'
        t = _kabum(lambda url: _resposta(url, nd_quebrado))
        with self.assertRaises(ValueError) as ctx:  # catalogServer ausente: ValueError, mas NAO CaminhoSemResultado
            t.pesquisar_produto("notebook")
        self.assertNotIsInstance(ctx.exception, CaminhoSemResultado)
        self.assertEqual(t.session.get.call_count, 1)

    def test_next_data_ausente_na_principal_nao_aciona_a_busca(self):
        t = _kabum(lambda url: _resposta(url, "<html>sem next data</html>"))
        with self.assertRaises(ValueError) as ctx:
            t.pesquisar_produto("notebook")
        self.assertNotIsInstance(ctx.exception, CaminhoSemResultado)
        self.assertEqual(t.session.get.call_count, 1)

    def test_categoria_sem_alternativa_principal_falhando_mantem_o_erro_antigo(self):
        # mouse: so o principal; 404 vira "Nenhum caminho funcionou" listando apenas ele
        for loja in BASES:
            with self.subTest(loja=loja):
                with self.assertRaises(ValueError) as ctx:
                    if loja == "kabum":
                        _kabum(lambda u: _resposta(u, "", 404), KabumPerifericosTemplate).pesquisar_produto("mouse")
                    elif loja == "pichau":
                        _pichau(lambda u: _resposta(u, "", 404), PichauPerifericosTemplate).pesquisar_produto("mouse")
                    else:
                        _terabyte(Navegador(padrao=(BASES[loja] + MOUSE[loja], "", 404)),
                                  TerabytePerifericosTemplate).pesquisar_produto("mouse")
                msg = str(ctx.exception)
                self.assertIn(MOUSE[loja], msg)
                self.assertNotIn("busca", msg)
                self.assertNotIn("search", msg)
                self.assertNotIn("; ", msg)  # uma unica tentativa listada
                self.assertTrue(msg.startswith("Nenhum caminho funcionou: " + MOUSE[loja]), msg)

    def test_categoria_sem_alternativa_bloqueio_continua_propagando(self):
        t = _kabum(lambda u: _resposta(u, "", 429), KabumPerifericosTemplate)
        with self.assertRaises(ValueError) as ctx:
            t.pesquisar_produto("mouse")
        self.assertIn("HTTP 429", str(ctx.exception))
        self.assertEqual(t.session.get.call_count, 1)

    def test_categoria_com_caminho_none_sem_alternativa_continua_pulada(self):
        # acessorios: None em Kabum e Terabyte; mousepad: None na Terabyte; hd: None na Terabyte
        casos = [
            (_kabum(lambda u: self.fail("nao deveria acessar"), KabumPerifericosTemplate), "acessorios"),
            (_terabyte(Navegador(), TerabytePerifericosTemplate), "acessorios"),
            (_terabyte(Navegador(), TerabytePerifericosTemplate), "mousepad"),
            (_terabyte(Navegador(), TerabytePerifericosTemplate), "hd"),
        ]
        for template, categoria in casos:
            with self.subTest(loja=template.loja, categoria=categoria):
                with self.assertRaises(ValueError) as ctx:
                    template.pesquisar_produto(categoria)
                self.assertIn("sem caminho confirmado", str(ctx.exception))
                self.assertIsNone(template.caminho_usado)

    def test_caminhos_candidatos_para_none_sem_alternativa_e_vazio(self):
        import importlib
        for loja, cats in (("kabum", ["acessorios"]), ("terabyte", ["acessorios", "mousepad", "hd"])):
            m = importlib.import_module(f"app.scrapers.{loja}.caminhos")
            for c in cats:
                with self.subTest(loja=loja, categoria=c):
                    self.assertEqual(m.caminhos_candidatos(c), [])

    def test_estado_nao_vaza_entre_execucoes_do_mesmo_template_kabum(self):
        def respostas(url):
            if "/busca/notebook" in url:
                return _resposta(BASES["kabum"] + "/computadores/notebooks?search-term=notebook", HTML["kabum"])
            return _resposta(url, "", 404)

        t = _kabum(respostas)
        t.pesquisar_produto("notebook")
        self.assertTrue(t.usou_alternativa)
        self.assertEqual(t.caminho_usado, "/busca/notebook")
        # 2a execucao: principal ok -> flags devem refletir a principal
        t.session.get.side_effect = lambda url, **kw: _resposta(url, HTML["kabum"])
        t.pesquisar_produto("notebook")
        self.assertFalse(t.usou_alternativa)
        self.assertEqual(t.caminho_usado, "/computadores/notebooks")
        produtos, descartados = t.extrair_produtos()
        self.assertEqual(len(produtos), 8)  # sem filtro: nao herdou o filtro da busca
        # 3a execucao: tudo falha -> flags zeradas, sem resquicio da anterior
        t.session.get.side_effect = lambda url, **kw: _resposta(url, "", 404)
        with self.assertRaises(ValueError):
            t.pesquisar_produto("notebook")
        self.assertIsNone(t.caminho_usado)
        self.assertFalse(t.usou_alternativa)

    def test_estado_nao_vaza_entre_execucoes_do_mesmo_template_pichau(self):
        def respostas(url):
            if "/search" in url:
                return _resposta(url, HTML["pichau"])
            return _resposta(BASES["pichau"] + "/", HTML["pichau"])

        t = _pichau(respostas)
        t.pesquisar_produto("notebook")
        self.assertTrue(t.usou_alternativa)
        self.assertEqual(t.caminho_usado, "/search?q=notebook")
        t.session.get.side_effect = lambda url, **kw: _resposta(url, HTML["pichau"])
        t.pesquisar_produto("notebook")
        self.assertFalse(t.usou_alternativa)
        self.assertEqual(t.caminho_usado, "/notebooks")
        self.assertEqual(len(t.extrair_produtos()[0]), 8)
        # outra categoria sem alternativa depois de uma alternativa: tipo e flags redefinidos
        t.pesquisar_produto("mouse")
        self.assertEqual(t._tipo_pesquisado, "mouse")
        self.assertFalse(t.usou_alternativa)

    def test_termo_livre_zera_flags_na_pichau(self):
        def respostas(url):
            if "/search" in url:
                return _resposta(url, HTML["pichau"])
            return _resposta(BASES["pichau"] + "/", HTML["pichau"])

        t = _pichau(respostas)
        t.pesquisar_produto("notebook")
        self.assertTrue(t.usou_alternativa)
        self.assertEqual(t.caminho_usado, "/search?q=notebook")
        t.session.get.side_effect = lambda url, **kw: _resposta(url, HTML["pichau"])
        t.pesquisar_produto("cooler")
        self.assertFalse(t.usou_alternativa)
        self.assertIsNone(t.caminho_usado)
        self.assertIsNone(t._tipo_pesquisado)

    def test_estado_nao_vaza_entre_execucoes_do_mesmo_template_terabyte(self):
        ok = (BASES["terabyte"] + "/notebooks", HTML["terabyte"], 200)
        redirecionada = (BASES["terabyte"] + "/", HTML["terabyte"], 200)
        busca = (BASES["terabyte"] + "/busca?str=notebook", HTML["terabyte"], 200)
        pagina = Navegador({"/notebooks": redirecionada, "/busca": busca})
        t = _terabyte(pagina)
        t.pesquisar_produto("notebook")
        self.assertTrue(t.usou_alternativa)
        self.assertEqual(t.caminho_usado, "/busca?str=notebook")
        pagina.por_path["/notebooks"] = ok
        t.pesquisar_produto("notebook")
        self.assertFalse(t.usou_alternativa)
        self.assertEqual(t.caminho_usado, "/notebooks")
        self.assertEqual(len(t.extrair_produtos()[0]), 6)  # fixture: 6 com preco, sem filtro da busca

    def test_bloqueio_cloudflare_na_terabyte_zera_flags_e_propaga(self):
        class Bloqueada(Navegador):
            def title(self):
                return "Just a moment..."

        t = _terabyte(Bloqueada({"/notebooks": (BASES["terabyte"] + "/notebooks", "", 403)}))
        t.espera_desafio_segundos = 0
        t.caminho_usado, t.usou_alternativa = "/antigo", True
        with self.assertRaises(ValueError) as ctx:
            t.pesquisar_produto("notebook")
        self.assertNotIsInstance(ctx.exception, CaminhoSemResultado)
        self.assertIsNone(t.caminho_usado)
        self.assertFalse(t.usou_alternativa)
        self.assertEqual(len(t._page.visitadas), 1)


# ---------------------------------------------------------------------------------------------
class PaginacaoNaBuscaTests(unittest.TestCase):
    def test_pichau_pagina_2_preserva_q_e_nao_duplica_interrogacao(self):
        url = PichauNotebooksTemplate._url_com_pagina(BASES["pichau"] + "/search?q=notebook", 2, 200)
        self.assertEqual(url.count("?"), 1)
        self.assertEqual(url.count("q=notebook"), 1)
        self.assertIn("page=2", url)
        self.assertIn("pageSize=200", url)
        self.assertTrue(url.startswith(BASES["pichau"] + "/search?"))
        pagina1 = PichauNotebooksTemplate._url_com_pagina(BASES["pichau"] + "/search?q=notebook", 1, 200)
        self.assertNotIn("page=", pagina1.replace("pageSize=", ""))
        self.assertIn("q=notebook", pagina1)

    def test_pichau_pagina_2_com_termo_acentuado_ou_espaco(self):
        url = PichauNotebooksTemplate._url_com_pagina(BASES["pichau"] + "/search?q=note%20book", 2, 50)
        self.assertEqual(url.count("?"), 1)
        self.assertIn("q=note+book", url)

    def test_pichau_fluxo_completo_busca_com_duas_paginas(self):
        pagina_com_proxima = HTML["pichau"] + '<a href="/search?q=notebook&page=2">2</a>'
        pedidas = []

        def respostas(url):
            pedidas.append(url)
            if "/search" in url:
                return _resposta(url, pagina_com_proxima if "page=2" not in url else HTML["pichau"])
            return _resposta(BASES["pichau"] + "/", HTML["pichau"])  # principal redirecionada

        t = _pichau(respostas, max_paginas=2)
        t.pesquisar_produto("notebook")
        buscas = [u for u in pedidas if "/search" in u]
        self.assertEqual(len(buscas), 2)
        self.assertIn("page=2", buscas[1])
        for u in buscas:
            self.assertEqual(u.count("?"), 1)
            self.assertIn("q=notebook", u)
        self.assertTrue(t.usou_alternativa)
        self.assertEqual(t.caminho_usado, "/search?q=notebook")

    def test_kabum_pagina_2_da_busca_monta_a_url_correta(self):
        pedidas = []
        html_p1 = HTML["kabum"]  # pagination.total = 167

        def respostas(url):
            pedidas.append(url)
            return _resposta(BASES["kabum"] + "/computadores/notebooks?search-term=notebook", html_p1)

        t = _kabum(lambda u: respostas(u), max_paginas=2)
        # a URL base nao leva query; os parametros de pagina vao em `params=`
        t.session.get.side_effect = None
        chamadas = []

        def get(url, **kw):
            chamadas.append((url, kw.get("params")))
            if url.endswith("/computadores/notebooks"):
                return _resposta(BASES["kabum"] + "/", "", 200)  # principal redireciona p/ home
            return _resposta(BASES["kabum"] + "/computadores/notebooks?search-term=notebook", html_p1)

        t.session.get.side_effect = get
        t.pesquisar_produto("notebook")
        busca = [c for c in chamadas if c[0].endswith("/busca/notebook")]
        self.assertEqual(len(busca), 2)
        self.assertEqual(busca[1][1], {"page_number": 2, "page_size": 100})
        preparada = requests.Request("GET", busca[1][0], params=busca[1][1]).prepare()
        self.assertEqual(preparada.url.count("?"), 1)
        self.assertEqual(preparada.url, BASES["kabum"] + "/busca/notebook?page_number=2&page_size=100")

    def test_terabyte_navega_para_a_busca_com_str_preservado(self):
        busca = (BASES["terabyte"] + "/busca?str=notebook", HTML["terabyte"], 200)
        pagina = Navegador({"/notebooks": (BASES["terabyte"] + "/", HTML["terabyte"], 200), "/busca": busca})
        t = _terabyte(pagina)
        t.pesquisar_produto("notebook")
        self.assertEqual(pagina.visitadas, [
            BASES["terabyte"] + "/notebooks", BASES["terabyte"] + "/busca?str=notebook"])
        self.assertEqual(pagina.visitadas[1].count("?"), 1)

    def test_pichau_url_do_caminho_com_prefixo_de_path_e_query(self):
        t = _pichau(lambda u: None)
        t.url = "https://www.pichau.com.br/loja/perifericos"
        self.assertEqual(t._url_do_caminho("/search?q=notebook"), "https://www.pichau.com.br/loja/search?q=notebook")


# ---------------------------------------------------------------------------------------------
def _nomes_reais():
    itens = extrair_catalogo(extrair_next_data(HTML["kabum"]))["data"]
    kabum = [p.nome_produto for p in (produto_de_item(i) for i in itens) if p]
    terabyte = [p.nome_produto for p in extrair_cards(HTML["terabyte"])[0]]
    t = _pichau(lambda u: None)
    t._html_paginas_pesquisa = [HTML["pichau"]]
    pichau = [p.nome_produto for p in t.extrair_produtos()[0]]
    return {"kabum": kabum, "pichau": pichau, "terabyte": terabyte}


ACESSORIO_NO_INICIO = re.compile(
    r"^(bateria|fonte|carregador|base|suporte|mochila|memoria|mem[oó]ria|tablet|capa|monitor|cooler)\b", re.I
)


class RelevanciaFixturesReaisTests(unittest.TestCase):
    NOMES = _nomes_reais()

    def test_fixtures_trazem_nomes(self):
        for loja, nomes in self.NOMES.items():
            with self.subTest(loja=loja):
                self.assertGreaterEqual(len(nomes), 5)

    def test_nome_que_comeca_com_notebook_nunca_e_rejeitado(self):
        for loja, nomes in self.NOMES.items():
            for n in nomes:
                if n.casefold().startswith("notebook"):
                    with self.subTest(loja=loja, nome=n):
                        self.assertTrue(nome_pertence_a_categoria("notebook", n))

    def test_acessorio_evidente_nunca_e_aceito(self):
        achados = 0
        for loja, nomes in self.NOMES.items():
            for n in nomes:
                if ACESSORIO_NO_INICIO.match(n) or re.search(r"\bpara notebook\b", n, re.I) and not n.casefold().startswith("notebook"):
                    achados += 1
                    with self.subTest(loja=loja, nome=n):
                        self.assertFalse(nome_pertence_a_categoria("notebook", n))
        self.assertGreater(achados, 0, "as fixtures deveriam conter ao menos um acessorio")

    def test_toda_a_amostra_real_classificada_sem_excecao(self):
        for loja, nomes in self.NOMES.items():
            for n in nomes:
                self.assertIsInstance(nome_pertence_a_categoria("notebook", n), bool)


class RelevanciaBordasTests(unittest.TestCase):
    ACEITOS = [
        "Notebook Gamer Acer Nitro com Fonte 180W",
        "Notebook Dell com SSD 512GB e Memoria 16GB",
        "Samsung Galaxy Book4 Pro 360",
        "Samsung Galaxy Book3 360",
        "Macbook Pro M3",
        "MacBook Air M2 13",
        "Notebook",
        "NOTEBOOK ASUS VIVOBOOK",
        "Notebook Asus Vivobook Base 16GB",
        "Chromebook Acer 314",
        "Laptop Lenovo IdeaPad",
        "Ultrabook Dell XPS 13",
    ]
    REJEITADOS = [
        "SSD para Notebook",
        "Memória Notebook DDR4 8GB",
        "Memoria Para Notebook Adata 8GB",
        "Tablet Samsung Galaxy Tab",
        "Tablet Samsung Galaxy Tab S9",
        "Monitor Portátil para Notebook",
        "Bateria Para Notebook Dell Latitude",
        "Fonte Para Notebook Acer 65W",
        "Carregador Universal para Notebook",
        "Base Para Notebook Zinnia",
        "Suporte Para Notebook Fortrek",
        "Mochila para Notebook 15",
        "Cooler para Notebook Gamer",
        "Mouse Sem Fio Notebook",
        "Hub USB para Notebook",
        "",
        "   ",
    ]

    def test_aceitos(self):
        for n in self.ACEITOS:
            with self.subTest(nome=n):
                self.assertTrue(nome_pertence_a_categoria("notebook", n))

    def test_rejeitados(self):
        for n in self.REJEITADOS:
            with self.subTest(nome=n):
                self.assertFalse(nome_pertence_a_categoria("notebook", n))

    def test_none_como_nome_nao_quebra(self):
        self.assertFalse(nome_pertence_a_categoria("notebook", None))

    def test_limitacao_documentada_marca_antes_do_tipo_sem_palavra_notebook(self):
        # LIMITACAO: notebook real cujo nome nao contem "notebook/laptop/macbook/galaxy book" e rejeitado.
        # O teste fixa o comportamento atual; se a regra evoluir, atualize-o conscientemente.
        for n in ("Dell Inspiron 15 3520", "Lenovo IdeaPad Gaming 3i", "Acer Aspire 5 A515"):
            with self.subTest(nome=n):
                self.assertFalse(nome_pertence_a_categoria("notebook", n))

    def test_limitacao_documentada_suporte_a_como_especificacao(self):
        # QUESTIONAVEL: "Suporte a Thunderbolt" e especificacao legitima, mas "suporte" esta em
        # _ACESSORIOS_NOTEBOOK e conflita mesmo com nome iniciado por "Notebook" (falso negativo).
        self.assertFalse(nome_pertence_a_categoria("notebook", "Notebook Acer Aspire com Suporte a Thunderbolt 4"))

    def test_categoria_plural_ativa_o_filtro_do_scraper(self):
        # validar_produtos canoniza a categoria: plural/alias ("notebooks", "Notebooks", "laptop") filtram.
        from app.scrapers.base.produto_utils import ProdutoColetado
        p = ProdutoColetado(nome_produto="Bateria Para Notebook", preco=10, url="https://www.kabum.com.br/produto/1/x",
                            marca=None, disponivel=True)
        for categoria in ("notebook", "notebooks", "Notebooks", "laptop"):
            with self.subTest(categoria=categoria):
                r = validar_produtos([p], dominio_loja="www.kabum.com.br", categoria=categoria)
                self.assertEqual(len(r.validos), 0)
                self.assertEqual(r.motivos, {"fora_da_categoria": 1})

    def test_categoria_desconhecida_nao_filtra(self):
        from app.scrapers.base.produto_utils import ProdutoColetado
        p = ProdutoColetado(nome_produto="Bateria Para Notebook", preco=10, url="https://www.kabum.com.br/produto/1/x",
                            marca=None, disponivel=True)
        self.assertEqual(len(validar_produtos([p], dominio_loja="www.kabum.com.br", categoria="xpto").validos), 1)


# ---------------------------------------------------------------------------------------------
class ValidadorBordasTests(unittest.TestCase):
    URL = "https://www.kabum.com.br/computadores/notebooks"

    def test_avaliar_produtos_sem_nome_ou_none(self):
        produtos = [
            None, "", "   ", SimpleNamespace(nome_produto=None), SimpleNamespace(nome_produto=""),
            SimpleNamespace(), "Notebook A", "Notebook B", "Notebook C", "Notebook D", "Notebook E",
        ]
        r = vcc.avaliar("kabum", self.URL, self.URL, produtos)
        self.assertEqual(r["total"], len(produtos))
        self.assertEqual(r["percentual"], round(5 / len(produtos), 4))
        self.assertFalse(r["aprovado"])  # 45% < 70%
        json.dumps(r)  # serializavel

    def test_avaliar_apenas_vazios_nao_divide_por_zero(self):
        r = vcc.avaliar("kabum", self.URL, self.URL, [None, "", SimpleNamespace(nome_produto=None)] * 2)
        self.assertEqual(r["percentual"], 0.0)
        self.assertFalse(r["aprovado"])

    def test_avaliar_url_final_none_ou_vazia(self):
        boas = [f"Notebook {i}" for i in range(6)]
        for final in (None, ""):
            with self.subTest(final=final):
                r = vcc.avaliar("kabum", self.URL, final, boas)
                self.assertFalse(r["path_ok"])
                self.assertFalse(r["aprovado"])
                self.assertTrue(any("URL final diferente" in m for m in r["motivos"]))
                json.dumps(r)

    def test_avaliar_url_pedida_vazia_e_final_vazia_coincidem(self):
        # degenerado: dois vazios "batem" (path ""), entao so a contagem/percentual decidem
        r = vcc.avaliar("kabum", "", "", [f"Notebook {i}" for i in range(6)])
        self.assertTrue(r["path_ok"])

    def test_avaliar_mensagem_de_motivo_com_url_final_none_nao_quebra(self):
        r = vcc.avaliar("pichau", "https://www.pichau.com.br/notebooks", None, [])
        self.assertIn("/", " ".join(r["motivos"]))

    def _args_falsos(self, aprovado):
        def validar(loja, categoria, max_paginas, limiar):
            cand = {"loja": loja, "url_pedida": "u", "url_final": "u", "path_ok": True, "total": 6,
                    "percentual": 1.0, "aprovado": bool(aprovado.get(loja)), "motivos": [],
                    "amostra_aprovados": ["Notebook A"], "amostra_reprovados": ["Fonte B"],
                    "caminho": "/notebooks", "tipo": "principal"}
            return {"loja": loja, "categoria": categoria, "principal": "/notebooks", "candidatos": [cand],
                    "aprovado": "/notebooks" if aprovado.get(loja) else None}
        return validar

    def test_main_json_valido_e_exit_code_zero_quando_todas_aprovam(self):
        saida = []
        with patch.object(vcc, "validar_loja", side_effect=self._args_falsos({"kabum": 1, "pichau": 1, "terabyte": 1})), \
                patch("builtins.print", side_effect=lambda *a, **k: saida.append(a[0] if a else "")):
            codigo = vcc.main(["--json"])
        self.assertEqual(codigo, 0)
        dados = json.loads("\n".join(saida))
        self.assertEqual([d["loja"] for d in dados], ["kabum", "pichau", "terabyte"])

    def test_main_exit_code_um_quando_uma_loja_sem_candidato_aprovado(self):
        for reprovada in ("kabum", "pichau", "terabyte"):
            aprovado = {"kabum": 1, "pichau": 1, "terabyte": 1}
            aprovado[reprovada] = 0
            with self.subTest(reprovada=reprovada):
                saida = []
                with patch.object(vcc, "validar_loja", side_effect=self._args_falsos(aprovado)), \
                        patch("builtins.print", side_effect=lambda *a, **k: saida.append(a[0] if a else "")):
                    self.assertEqual(vcc.main(["--json"]), 1)
                dados = json.loads("\n".join(saida))
                self.assertIsNone(next(d for d in dados if d["loja"] == reprovada)["aprovado"])
                with patch.object(vcc, "validar_loja", side_effect=self._args_falsos(aprovado)), patch("builtins.print"):
                    self.assertEqual(vcc.main([]), 1)  # modo texto tambem

    def test_main_json_com_template_falso_sem_rede(self):
        """validar_loja real + template mockado que sempre responde 404: JSON valido e exit 1."""
        class Falso(KabumNotebooksTemplate):
            def __init__(self):
                super().__init__()
                self.session = MagicMock()
                self.session.get.side_effect = lambda url, **kw: _resposta(url, "", 404)

            def acessar_pagina(self, url, _tentativa=0):
                return _resposta(url, "x")

        saida = []
        with patch.object(vcc, "_criar_template", side_effect=lambda loja, cat: Falso()), \
                patch("builtins.print", side_effect=lambda *a, **k: saida.append(a[0] if a else "")):
            codigo = vcc.main(["--lojas", "kabum", "--json"])
        self.assertEqual(codigo, 1)
        dados = json.loads(saida[0])
        self.assertIsNone(dados[0]["aprovado"])
        self.assertEqual(len(dados[0]["candidatos"]), 2)
        for c in dados[0]["candidatos"]:
            self.assertFalse(c["aprovado"])
            self.assertIsNone(c["url_final"])
            self.assertEqual(len(c["motivos"]), 1)
            self.assertTrue(c["motivos"][0].startswith("CaminhoSemResultado: HTTP 404 em "), c["motivos"][0])
            self.assertIn(c["caminho"], c["motivos"][0])

    def test_main_json_aprovado_com_template_falso_kabum(self):
        class Falso(KabumNotebooksTemplate):
            def __init__(self):
                super().__init__()
                self.session = MagicMock()
                self.session.get.side_effect = lambda url, **kw: _resposta(
                    BASES["kabum"] + "/computadores/notebooks" + ("?search-term=notebook" if "/busca/" in url else ""),
                    HTML["kabum"])

            def acessar_pagina(self, url, _tentativa=0):
                return _resposta(url, "x")

        saida = []
        with patch.object(vcc, "_criar_template", side_effect=lambda loja, cat: Falso()), \
                patch("builtins.print", side_effect=lambda *a, **k: saida.append(a[0] if a else "")):
            codigo = vcc.main(["--lojas", "kabum", "--json"])
        self.assertEqual(codigo, 0)
        self.assertEqual(json.loads(saida[0])[0]["aprovado"], "/computadores/notebooks")

    def test_acesso_a_pagina_base_falhando_vira_candidato_reprovado(self):
        class Falso(KabumNotebooksTemplate):
            def acessar_pagina(self, url, _tentativa=0):
                return None

        with patch.object(vcc, "_criar_template", side_effect=lambda loja, cat: Falso()):
            r = vcc.validar_loja("kabum", "notebook", 1, 0.7)
        self.assertIsNone(r["aprovado"])
        self.assertTrue(all("falha ao acessar" in c["motivos"][0] for c in r["candidatos"]))

    def test_limiar_invalido_ou_max_paginas_zero_nao_quebra(self):
        saida = []
        with patch.object(vcc, "validar_loja", side_effect=self._args_falsos({"kabum": 1})) as v, \
                patch("builtins.print", side_effect=lambda *a, **k: saida.append(a[0] if a else "")):
            vcc.main(["--lojas", "kabum", "--max-paginas", "0", "--json"])
        self.assertEqual(v.call_args.args[2], 1)  # max(1, 0)


# ---------------------------------------------------------------------------------------------
class ContratosEstruturaisTests(unittest.TestCase):
    def test_kabum_e_pichau_nao_usam_browser(self):
        self.assertFalse(_kabum(lambda u: None).usar_browser)
        self.assertFalse(_kabum(lambda u: None, KabumPerifericosTemplate).usar_browser)
        self.assertFalse(_pichau(lambda u: None).usar_browser)
        self.assertFalse(_pichau(lambda u: None, PichauPerifericosTemplate).usar_browser)

    def test_terabyte_continua_com_browser(self):
        self.assertTrue(TerabyteNotebooksTemplate().usar_browser)

    def test_fallback_caminhos_nao_importa_playwright(self):
        arq = RAIZ / "app" / "scrapers" / "base" / "fallback_caminhos.py"
        arvore = ast.parse(arq.read_text(encoding="utf-8"))
        modulos = set()
        for no in ast.walk(arvore):
            if isinstance(no, ast.Import):
                modulos.update(a.name for a in no.names)
            elif isinstance(no, ast.ImportFrom):
                modulos.add(no.module or "")
        self.assertFalse([m for m in modulos if "playwright" in m], modulos)

    def test_importar_fallback_caminhos_e_templates_kabum_pichau_nao_carrega_playwright(self):
        codigo = (
            "import sys; sys.path.insert(0, 'app'); sys.path.insert(0, '.');"
            "import app.scrapers.base.fallback_caminhos;"
            "import app.scrapers.kabum.templates.notebooks;"
            "import app.scrapers.pichau.templates.notebooks;"
            "print('playwright' in sys.modules)"
        )
        import subprocess
        r = subprocess.run([sys.executable, "-I", "-c", codigo], cwd=str(RAIZ), capture_output=True, text=True, timeout=120)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(r.stdout.strip().splitlines()[-1], "False")


if __name__ == "__main__":
    unittest.main()
