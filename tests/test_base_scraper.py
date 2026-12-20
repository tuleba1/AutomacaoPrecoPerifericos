import os
import unittest
from unittest.mock import patch

import requests

from app.scrapers.base.BaseScraper import BaseScraper
from app.scrapers.site_factory import SiteFactory


def response(text: str = "", status_code: int = 200) -> requests.Response:
    result = requests.Response()
    result.status_code = status_code
    result.url = "https://loja.example/"
    result._content = text.encode("utf-8")
    return result


class FakeScraper(BaseScraper):
    def __init__(self):
        self.loja = "teste"
        self.url = "https://loja.example/"
        self.calls = []
        super().__init__()

    def _carregar_cache(self):
        pass

    def acessar_pagina(self, url, _tentativa=0):
        self.calls.append("acessar_pagina")
        return response("<html>home</html>")

    def pesquisar_produto(self, produto):
        self.calls.append("pesquisar_produto")
        return response("<html>resultado</html>")

    def extrair_preco(self, produto):
        self.calls.append("extrair_preco")
        return 129.9


class BaseScraperTests(unittest.TestCase):
    def test_executa_etapas_na_ordem_e_retorna_status(self):
        scraper = FakeScraper()

        resultado = scraper.executar_extracao("Mouse")

        self.assertEqual(
            scraper.calls,
            ["acessar_pagina", "pesquisar_produto", "extrair_preco"],
        )
        self.assertEqual(resultado["status"], "OK")
        self.assertEqual(resultado["preco"], 129.9)
        self.assertTrue(
            all(etapa["status"] == "OK" for etapa in resultado["etapas"].values())
        )

    def test_falha_na_busca_interrompe_extracao(self):
        scraper = FakeScraper()

        def falhar_busca(produto):
            scraper.calls.append("pesquisar_produto")
            raise ValueError("formulÃ¡rio nÃ£o encontrado")

        scraper.pesquisar_produto = falhar_busca
        resultado = scraper.executar_extracao("Mouse")

        self.assertEqual(scraper.calls, ["acessar_pagina", "pesquisar_produto"])
        self.assertEqual(resultado["status"], "ERROR")
        self.assertEqual(resultado["etapas"]["pesquisar_produto"]["status"], "ERROR")
        self.assertFalse(resultado["etapas"]["extrair_preco"]["executada"])
        self.assertEqual(resultado["erro"], "formulÃ¡rio nÃ£o encontrado")

    def test_falha_no_acesso_impede_pesquisa_e_extracao(self):
        scraper = FakeScraper()

        def falhar_acesso(url, _tentativa=0):
            scraper.calls.append("acessar_pagina")
            return None

        scraper.acessar_pagina = falhar_acesso
        resultado = scraper.executar_extracao("Mouse")

        self.assertEqual(scraper.calls, ["acessar_pagina"])
        self.assertEqual(resultado["status"], "ERROR")
        self.assertEqual(resultado["etapas"]["acessar_pagina"]["status"], "ERROR")
        self.assertFalse(resultado["etapas"]["pesquisar_produto"]["executada"])
        self.assertFalse(resultado["etapas"]["extrair_preco"]["executada"])

    def test_preco_invalido_interrompe_fluxo(self):
        scraper = FakeScraper()
        scraper.extrair_preco = lambda produto: 0

        resultado = scraper.executar_extracao("Mouse")

        self.assertEqual(resultado["status"], "ERROR")
        self.assertEqual(resultado["etapas"]["extrair_preco"]["status"], "ERROR")
        self.assertIn("maior que zero", resultado["erro"])

    def test_produto_sem_configuracao_impede_inicio_do_fluxo(self):
        scraper = FakeScraper()

        resultado = scraper.executar_extracao(" ")

        self.assertEqual(scraper.calls, [])
        self.assertEqual(resultado["status"], "ERROR")
        self.assertIn("PRODUCT_NAME", resultado["erro"])

    def test_pesquisa_usa_campo_do_formulario(self):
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
            scraper = SiteFactory.criar_site("pichau")
        scraper.url = "https://loja.example/"
        scraper._pagina_inicial = response(
            '<form action="/busca" method="get">'
            '<input type="search" name="q">'
            "</form>"
        )

        with patch.object(
            scraper.session,
            "get",
            return_value=response("<html>resultado</html>"),
        ) as get:
            scraper.pesquisar_produto("Mouse")

        get.assert_called_once_with(
            "https://loja.example/busca",
            params={"q": "Mouse"},
            timeout=30,
            headers=scraper.headers,
        )

    def test_extrai_preco_json_ld_do_produto_correspondente(self):
        scraper = FakeScraper()
        scraper._resultado_busca = response(
            '<script type="application/ld+json">'
            '{"@type":"Product","name":"Mouse Gamer","offers":'
            '{"@type":"Offer","price":"249.90"}}'
            "</script>"
        )

        self.assertEqual(BaseScraper.extrair_preco(scraper, "Mouse Gamer"), 249.9)

    def test_parser_valida_preco_brasileiro_e_rejeita_zero(self):
        self.assertEqual(
            BaseScraper._parse_preco("R$ 1.234,56", texto_localizado=True),
            1234.56,
        )
        self.assertEqual(
            BaseScraper._parse_preco("3x de R$ 99,00", texto_localizado=True),
            99.0,
        )
        with self.assertRaises(ValueError):
            BaseScraper._parse_preco("0")


if __name__ == "__main__":
    unittest.main()
