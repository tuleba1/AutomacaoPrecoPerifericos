import os
import unittest
from unittest.mock import Mock, patch

import requests

from config.settings import csv_env
from app.scrapers.base.BaseScraper import BaseScraper
from app.scrapers.run_scraper import run
from app.scrapers.site_factory import SiteFactory
from scrapers.pichau.pichau_scraper import PichauScraper


def resultado(produto: str, status: str = "OK") -> dict:
    return {
        "status": status,
        "produto": produto,
        "preco": 129.9 if status == "OK" else None,
        "etapas": {
            "acessar_pagina": {"status": "OK"},
            "pesquisar_produto": {"status": "OK"},
            "extrair_preco": {"status": status},
        },
        **({"erro": "falha de extração"} if status == "ERROR" else {}),
    }


class CategoryRoutingTests(unittest.TestCase):
    def test_executa_templates_configurados_em_sequencia(self):
        scraper_base = Mock(loja="pichau")
        mouse = Mock()
        teclado = Mock()
        mouse.executar_extracao.return_value = resultado("mouse")
        teclado.executar_extracao.return_value = resultado("mouse")

        with (
            patch(
                "app.scrapers.run_scraper.PRODUCTS_SEARCH",
                ["perifericos", "hardware"],
            ),
            patch("app.scrapers.run_scraper.PRODUCT_NAME", "mouse"),
            patch(
                "app.scrapers.run_scraper.SiteFactory.criar_sites_habilitados",
                return_value=[scraper_base],
            ),
            patch.object(
                SiteFactory,
                "criar_template_categoria",
                side_effect=[mouse, teclado],
            ) as criar_template,
        ):
            saida = run()

        self.assertEqual(len(saida), 2)
        self.assertEqual(
            [chamada.args[0] for chamada in criar_template.call_args_list],
            ["pichau", "pichau"],
        )
        mouse.executar_extracao.assert_called_once_with("mouse")
        teclado.executar_extracao.assert_called_once_with("mouse")
        self.assertEqual(
            [item["produto"] for item in saida],
            ["mouse", "mouse"],
        )

    def test_erro_em_uma_categoria_nao_interrompe_a_proxima(self):
        scraper_base = Mock(loja="pichau")
        mouse = Mock()
        teclado = Mock()
        mouse.executar_extracao.return_value = resultado("mouse", "ERROR")
        teclado.executar_extracao.return_value = resultado("teclado")

        with (
            patch(
                "app.scrapers.run_scraper.PRODUCTS_SEARCH",
                ["perifericos", "teclado"],
            ),
            patch("app.scrapers.run_scraper.PRODUCT_NAME", "mouse"),
            patch(
                "app.scrapers.run_scraper.SiteFactory.criar_sites_habilitados",
                return_value=[scraper_base],
            ),
            patch.object(
                SiteFactory,
                "criar_template_categoria",
                side_effect=[mouse, teclado],
            ),
        ):
            saida = run()

        self.assertEqual([item["status"] for item in saida], ["ERROR", "OK"])
        teclado.executar_extracao.assert_called_once_with("mouse")

    def test_categoria_sem_template_usa_scraper_padrao(self):
        scraper = Mock(loja="pichau")
        scraper.executar_extracao.return_value = resultado("monitor")

        with (
            patch(
                "app.scrapers.run_scraper.PRODUCTS_SEARCH",
                ["monitor"],
            ),
            patch(
                "app.scrapers.run_scraper.SiteFactory.criar_sites_habilitados",
                return_value=[scraper],
            ),
            patch.object(
                SiteFactory, "criar_template_categoria", return_value=None
            ),
            patch.object(
                SiteFactory, "criar_template_produto", return_value=None
            ),
        ):
            saida = run()

        scraper.executar_extracao.assert_called_once_with("monitor")
        self.assertEqual(saida[0]["produto"], "monitor")

    def test_sem_categorias_preserva_fluxo_padrao_product_name(self):
        scraper = Mock(loja="kabum")
        scraper.executar_extracao.return_value = resultado("teclado mecanico")

        with (
            patch("app.scrapers.run_scraper.PRODUCTS_SEARCH", []),
            patch(
                "app.scrapers.run_scraper.PRODUCT_NAME",
                "teclado mecanico",
            ),
            patch(
                "app.scrapers.run_scraper.SiteFactory.criar_site",
                return_value=scraper,
            ),
            patch.object(
                SiteFactory, "criar_template_produto", return_value=None
            ),
        ):
            saida = run(site_name="pichau")

        scraper.executar_extracao.assert_called_once_with("teclado mecanico")
        self.assertEqual(saida, [resultado("teclado mecanico")])

    def test_factory_resolve_templates_registrados_e_fallback_desconhecido(self):
        with (
            patch.dict(
                os.environ,
                {
                    "PICHAU_URL": "https://www.pichau.com.br",
                },
            ),
            patch(
                "scrapers.pichau.pichau_scraper.PichauScraper._carregar_cache"
            ),
        ):
            perifericos = SiteFactory.criar_template_categoria("PICHAU", "perifericos")
            teclado = SiteFactory.criar_template_categoria("pichau", "teclado")

        self.assertEqual(type(perifericos).__name__, "PichauPerifericosTemplate")
        self.assertIsNone(teclado)
        self.assertIsNone(
            SiteFactory.criar_template_categoria("pichau", "monitor")
        )

    def test_templates_herdam_scraper_pichau_e_preservam_configuracao_comum(self):
        url_base = "https://loja-teste.pichau.com.br"
        user_agent = "Pichau test agent"

        with (
            patch.dict(
                os.environ,
                {
                    "PICHAU_URL": url_base,
                    "PICHAU_USER_AGENT": user_agent,
                },
            ),
            patch("scrapers.pichau.pichau_scraper.PichauScraper._carregar_cache"),
        ):
            template = SiteFactory.criar_template_categoria("pichau", "perifericos")
            template_teclado = SiteFactory.criar_template_produto("pichau", "teclado")

        self.assertIsInstance(template, PichauScraper)
        self.assertIsInstance(template_teclado, PichauScraper)
        self.assertEqual(template.url, url_base)
        self.assertEqual(template_teclado.url, url_base)
        self.assertEqual(template.headers["User-Agent"], user_agent)
        self.assertEqual(template_teclado.headers["User-Agent"], user_agent)
        self.assertEqual(template.loja, "pichau")

    def test_categoria_acessa_url_propria_e_reutiliza_extracao_json_ld(self):
        url_categoria = "https://www.pichau.com.br"
        pagina_categoria = requests.Response()
        pagina_categoria.status_code = 200
        pagina_categoria.url = url_categoria
        pagina_categoria._content = b"<html>categoria</html>"
        resultados = requests.Response()
        resultados.status_code = 200
        resultados.url = "https://www.pichau.com.br/perifericos/mouse"
        resultados._content = (
            b'<a href="/produto/mouse-gamer">Mouse Gamer</a>'
            b'<script type="application/ld+json">'
            b'{"@type":"Product","name":"Mouse Gamer","offers":'
            b'{"@type":"Offer","price":"249.90"}}'
            b"</script>"
        )

        with (
            patch.dict(
                os.environ,
                {
                    "PICHAU_URL": "https://www.pichau.com.br",
                },
            ),
            patch("scrapers.pichau.pichau_scraper.PichauScraper._carregar_cache"),
        ):
            template = SiteFactory.criar_template_categoria("pichau", "perifericos")

        self.assertEqual(template.url, url_categoria)
        with (
            patch.object(template, "_cookies_expirados", return_value=False),
            patch.object(
                template.session,
                "get",
                side_effect=[pagina_categoria, resultados],
            ) as get,
        ):
            saida = template.executar_extracao("mouse")

        self.assertEqual(saida["status"], "OK")
        self.assertEqual(saida["preco"], 249.9)
        self.assertEqual(get.call_args_list[0].args[0], url_categoria)
        self.assertEqual(
            get.call_args_list[1].args[0],
            "https://www.pichau.com.br/perifericos/mouse?pageSize=200",
        )
        self.assertTrue(
            all(etapa["status"] == "OK" for etapa in saida["etapas"].values())
        )

    def test_perifericos_expande_paginas_ate_limite_configurado(self):
        categoria = requests.Response()
        categoria.status_code = 200
        categoria.url = "https://www.pichau.com.br"
        categoria._content = b"<html>categoria</html>"

        pagina_1 = requests.Response()
        pagina_1.status_code = 200
        pagina_1.url = "https://www.pichau.com.br/perifericos/mouse"
        pagina_1._content = (
            b'<a href="/produto/mouse-1">Mouse 1</a>'
            b'<a aria-label="Go to next page" href="/perifericos/mouse?page=2">2</a>'
        )

        pagina_2 = requests.Response()
        pagina_2.status_code = 200
        pagina_2.url = "https://www.pichau.com.br/perifericos/mouse?page=2"
        pagina_2._content = (
            b'<a href="/produto/mouse-2">Mouse 2</a>'
            b'<a aria-label="Go to next page" href="/perifericos/mouse?page=3">3</a>'
        )

        with (
            patch.dict(
                os.environ,
                {
                    "PICHAU_URL": "https://www.pichau.com.br",
                },
            ),
            patch("scrapers.pichau.pichau_scraper.PichauScraper._carregar_cache"),
        ):
            template = SiteFactory.criar_template_categoria("pichau", "perifericos")
            template.max_paginas = 2

        with (
            patch.object(template, "_cookies_expirados", return_value=False),
            patch.object(
                template.session,
                "get",
                side_effect=[categoria, pagina_1, pagina_2],
            ) as get,
        ):
            pagina_inicial = template.acessar_pagina(template.url)
            template._pagina_inicial = pagina_inicial
            retorno = template.pesquisar_produto("mouse")

        self.assertIs(retorno, pagina_1)
        self.assertEqual(len(template.obter_html_paginas()), 2)
        self.assertEqual(
            get.call_args_list[1].args[0],
            "https://www.pichau.com.br/perifericos/mouse?pageSize=200",
        )
        self.assertEqual(
            get.call_args_list[2].args[0],
            "https://www.pichau.com.br/perifericos/mouse?pageSize=200&page=2",
        )

    def test_perifericos_url_preserva_filtros_e_tamanho_de_pagina(self):
        with (
            patch.dict(
                os.environ,
                {'PICHAU_URL': 'https://www.pichau.com.br'},
            ),
            patch('scrapers.pichau.pichau_scraper.PichauScraper._carregar_cache'),
        ):
            template = SiteFactory.criar_template_categoria("pichau", "perifericos")

        url = "https://www.pichau.com.br/perifericos/mouse?marca=abc&page=4&pageSize=36"
        self.assertEqual(
            template._url_com_pagina(url, 1, 200),
            "https://www.pichau.com.br/perifericos/mouse?marca=abc&pageSize=200",
        )
        self.assertEqual(
            template._url_com_pagina(url, 2, 200),
            "https://www.pichau.com.br/perifericos/mouse?marca=abc&page=2&pageSize=200",
        )

    def test_categoria_selecionada_usa_produto_do_env(self):
        scraper_base = Mock(loja="pichau")
        perifericos = Mock()
        perifericos.executar_extracao.return_value = resultado("mouse gamer")

        with (
            patch(
                "app.scrapers.run_scraper.PRODUCTS_SEARCH",
                ["perifericos"],
            ),
            patch(
                "app.scrapers.run_scraper.PRODUCT_NAME",
                "mouse gamer",
            ),
            patch(
                "app.scrapers.run_scraper.SiteFactory.criar_sites_habilitados",
                return_value=[scraper_base],
            ),
            patch.object(
                SiteFactory,
                "criar_template_categoria",
                return_value=perifericos,
            ),
        ):
            saida = run()

        perifericos.executar_extracao.assert_called_once_with("mouse gamer")
        self.assertEqual(saida[0]["produto"], "mouse gamer")


    def test_parser_de_categorias_normaliza_lista_csv(self):
        with patch.dict(
            os.environ,
            {"PRODUTOS_PESQUISA": " Mouse, teclado ,, SSD "},
        ):
            categorias = csv_env("PRODUTOS_PESQUISA", "", lowercase=True)

        self.assertEqual(categorias, ["mouse", "teclado", "ssd"])

    def test_fluxo_padrao_valida_conteudo_sem_regex_da_loja(self):
        scraper = BaseScraper()
        scraper.url = "https://loja.example/"
        response = requests.Response()
        response.status_code = 200
        response.url = scraper.url
        response._content = b"<html>pagina da loja</html>"

        with (
            patch.object(scraper, "_cookies_expirados", return_value=False),
            patch.object(scraper.session, "get", return_value=response),
        ):
            self.assertIs(scraper.acessar_pagina(scraper.url), response)


if __name__ == "__main__":
    unittest.main()
