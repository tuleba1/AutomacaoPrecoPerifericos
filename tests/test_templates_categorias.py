"""Extracao com fixtures reais (hardware/monitores) das 3 lojas. Sem rede."""

import re
import unittest
from decimal import Decimal
from pathlib import Path
from unittest.mock import patch
from urllib.parse import urlparse

from app.scrapers.base.produto_utils import ProdutoColetado
from app.scrapers.site_factory import SiteFactory  # antes de qualquer patch 'scrapers.*' (ajusta sys.path)
from app.scrapers.kabum.templates.perifericos import extrair_catalogo, extrair_next_data, produto_de_item
from app.scrapers.terabyte.templates.perifericos import extrair_cards
from app.scrapers.validacao import validar_produtos

FIXTURES = Path(__file__).parent / "fixtures"
DOMINIOS = {"kabum": "www.kabum.com.br", "pichau": "www.pichau.com.br", "terabyte": "www.terabyteshop.com.br"}


def ler(nome):
    return (FIXTURES / nome).read_text(encoding="utf-8")


def checar_produtos(teste, produtos, loja):
    teste.assertGreater(len(produtos), 0)
    for p in produtos:
        # a classe pode vir de 'scrapers.base' ou 'app.scrapers.base' (quirk de imports duplicados)
        teste.assertEqual(type(p).__name__, ProdutoColetado.__name__)
        teste.assertIsInstance(p.preco, Decimal)
        teste.assertTrue(p.preco.is_finite() and p.preco > 0, p.nome_produto)
        teste.assertTrue(p.nome_produto.strip())
        teste.assertTrue(p.url, p.nome_produto)
        teste.assertEqual(urlparse(p.url).hostname, DOMINIOS[loja], p.url)
        teste.assertEqual(urlparse(p.url).scheme, "https")
        if p.preco_original is not None:
            teste.assertGreater(p.preco_original, p.preco)
    teste.assertEqual(validar_produtos(produtos, dominio_loja=DOMINIOS[loja]).motivos, {})


class KabumFixturesTests(unittest.TestCase):
    def test_hardware_e_monitores(self):
        for nome, prefixo in (("kabum_hardware_processadores_next_data.html", "Processador"), ("kabum_monitores_next_data.html", "Monitor")):
            with self.subTest(nome):
                itens = extrair_catalogo(extrair_next_data(ler(nome)))["data"]
                produtos = [produto_de_item(i) for i in itens]
                produtos = [p for p in produtos if p]
                self.assertEqual(len(produtos), len(itens))
                checar_produtos(self, produtos, "kabum")
                self.assertTrue(all(prefixo in p.nome_produto for p in produtos))

    def test_html_sem_next_data_levanta(self):
        with self.assertRaises(Exception):
            extrair_next_data("<html><body>nada</body></html>")


class TerabyteFixturesTests(unittest.TestCase):
    def test_hardware_e_monitores(self):
        for nome in ("terabyte_hardware_placas_mae_cards.html", "terabyte_monitores_cards.html"):
            with self.subTest(nome):
                produtos, _ = extrair_cards(ler(nome))
                checar_produtos(self, produtos, "terabyte")
                self.assertTrue(all(p.disponivel for p in produtos))

    def test_esgotado_e_descartado(self):
        motivos = {}
        produtos, descartados = extrair_cards(ler("terabyte_monitores_cards.html"), motivos=motivos)
        self.assertEqual(descartados, 1)
        self.assertEqual(motivos, {"esgotado_sem_preco": 1})
        html = ler("terabyte_monitores_cards.html")
        esgotado = re.search(r'tbt_esgotado.*?<h2[^>]*>(.*?)</h2>', html, re.S)
        if esgotado:  # nome do card esgotado nao pode estar nos produtos
            nome = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", "", esgotado.group(1))).strip()
            self.assertNotIn(nome, [p.nome_produto for p in produtos])

    def test_html_vazio_ou_sem_cards(self):
        self.assertEqual(extrair_cards(""), ([], 0))
        self.assertEqual(extrair_cards("<html></html>"), ([], 0))
        self.assertEqual(extrair_cards(None), ([], 0))

    def test_card_sintetico_esgotado_sem_preco(self):
        html = (
            '<div class="product-item tbt_esgotado"><a class="product-item__name" href="/p/1"><h2>Placa Mae X</h2></a></div>'
            '<div class="product-item"><a class="product-item__name" href="/p/2"><h2>Placa Mae Y</h2></a>'
            '<div class="product-item__new-price"><span>R$ 1.299,90</span></div></div>'
            '<div class="product-item"><a class="product-item__name" href="/p/2"><h2>Placa Mae Y</h2></a>'
            '<div class="product-item__new-price"><span>R$ 1.299,90</span></div></div>'
        )
        produtos, desc = extrair_cards(html)
        self.assertEqual([p.nome_produto for p in produtos], ["Placa Mae Y"])  # duplicado removido
        self.assertEqual(produtos[0].preco, Decimal("1299.90"))
        self.assertEqual(desc, 1)


class PichauFixturesTests(unittest.TestCase):
    def test_hardware_e_monitores_via_template(self):
        for grupo, nome in (("hardware", "pichau_hardware_processadores_cards.html"), ("monitores", "pichau_monitores_cards.html")):
            with self.subTest(grupo):
                with patch("scrapers.pichau.pichau_scraper.PichauScraper._carregar_cache"):
                    t = SiteFactory.criar_template_categoria("pichau", grupo)
                t._html_paginas_pesquisa = [ler(nome)]
                produtos, descartados = t.extrair_produtos()
                self.assertEqual(descartados, 0)
                checar_produtos(self, produtos, "pichau")

    def test_sem_html_nao_quebra(self):
        with patch("scrapers.pichau.pichau_scraper.PichauScraper._carregar_cache"):
            t = SiteFactory.criar_template_categoria("pichau", "hardware")
        t._html_paginas_pesquisa = ["<html></html>"]
        self.assertEqual(t.extrair_produtos(), ([], 0))


class MarcaInferidaTests(unittest.TestCase):
    """BUG: inferir_marca so remove prefixos de perifericos; em hardware/monitores a marca vira o tipo."""

    def test_marca_nao_pode_ser_o_tipo_do_produto(self):
        from app.scrapers.base.produto_utils import inferir_marca

        casos = {
            "Processador AMD Ryzen 5 5600, 6-Core": "AMD",
            "Monitor Gamer AOC Agon G4, 27 Pol": "AOC",
            "Placa Mãe Gigabyte B550M AORUS": "Gigabyte",
            "Placa de Vídeo Zotac RTX 4060": "Zotac",
            "Memória RAM Kingston Fury 16GB": "Kingston",
            "SSD Kingston NV2 1TB": "Kingston",
            "Fonte Corsair CV650": "Corsair",
            "Mousepad Gamer Razer Goliathus": "Razer",
            "Webcam Logitech C920": "Logitech",
        }
        for nome, marca in casos.items():
            with self.subTest(nome=nome):
                self.assertEqual(inferir_marca(nome), marca)

    def test_marca_pichau_e_terabyte_nas_fixtures(self):
        proibidas = {"processador", "monitor", "placa", "memoria", "memória", "smart", "lightbar", "suporte"}
        produtos, _ = extrair_cards(ler("terabyte_hardware_placas_mae_cards.html"))
        self.assertFalse([p.marca for p in produtos if p.marca.lower() in proibidas])
        with patch("scrapers.pichau.pichau_scraper.PichauScraper._carregar_cache"):
            t = SiteFactory.criar_template_categoria("pichau", "hardware")
        t._html_paginas_pesquisa = [ler("pichau_hardware_processadores_cards.html")]
        produtos, _ = t.extrair_produtos()
        self.assertFalse([p.marca for p in produtos if p.marca.lower() in proibidas])


if __name__ == "__main__":
    unittest.main()
