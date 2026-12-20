"""Testes offline de categorias canonicas, caminhos por loja e fixtures de hardware/monitores."""

import sys
import unittest
from decimal import Decimal
from pathlib import Path
from unittest.mock import patch

from app.scrapers import categorias as cat
from app.scrapers.site_factory import SiteFactory
from app.scrapers.kabum.caminhos import caminho_categoria as kabum_caminho
from app.scrapers.kabum.templates.perifericos import (
    KabumPerifericosTemplate,
    extrair_catalogo,
    extrair_next_data,
    produto_de_item,
)
from app.scrapers.terabyte.caminhos import caminho_categoria as terabyte_caminho
from app.scrapers.terabyte.templates.perifericos import extrair_cards
from app.scrapers.validacao import validar_produtos
from api.services.consultas import RELEVANCIA_NOME, normalizar, tipos_da_categoria

FIXTURES = Path(__file__).parent / "fixtures"
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))


def ler(nome):
    return (FIXTURES / nome).read_text(encoding="utf-8")


class CategoriasTests(unittest.TestCase):
    def test_aliases_viram_canonico(self):
        casos = {
            "Mouses": "mouse", "fone": "headset", "Fone de Ouvido": "headset",
            "caixa de som": "caixa-de-som", "Acessórios": "acessorios", "CPU": "processador",
            "ram": "memoria", "gpu": "placa-de-video", "monitor": "monitores-gamer",
            "placas-mae": "placa-mae", "psu": "fonte", "case": "gabinete", "hdd": "hd",
        }
        for entrada, esperado in casos.items():
            self.assertEqual(cat.canonico(entrada), esperado, entrada)

    def test_meta_e_desconhecido_nao_tem_canonico(self):
        self.assertIsNone(cat.canonico("perifericos"))
        self.assertIsNone(cat.canonico("periferico"))
        self.assertIsNone(cat.canonico("abacaxi"))

    def test_todo_canonico_tem_grupo_e_alias_unico(self):
        for c, g in cat.GRUPO_POR_CANONICO.items():
            self.assertIn(g, cat.GRUPOS)
            self.assertEqual(cat.canonico(c), c)
        self.assertEqual(cat.canonicos_do_grupo("monitores"), ["monitores-gamer"])

    def test_suporta_segue_tabela_de_caminhos(self):
        self.assertTrue(cat.suporta("kabum", "ssd"))
        self.assertFalse(cat.suporta("terabyte", "hd"))
        self.assertFalse(cat.suporta("kabum", "acessorios"))
        self.assertFalse(cat.suporta("outra", "mouse"))

    def test_templates_montam_url_pela_tabela(self):
        with patch("scrapers.pichau.pichau_scraper.PichauScraper._carregar_cache"):
            pichau = SiteFactory.criar_template_categoria("pichau", "hardware")
            monitores = SiteFactory.criar_template_categoria("pichau", "monitores")
        self.assertEqual(pichau._montar_url_produto("placa-mae"), "https://www.pichau.com.br/hardware/placa-m-e")
        self.assertEqual(pichau._montar_url_produto("cpu"), "https://www.pichau.com.br/hardware/processadores")
        self.assertEqual(monitores._montar_url_produto("monitor"), "https://www.pichau.com.br/monitores")
        self.assertEqual(KabumPerifericosTemplate()._montar_url_categoria("ram"), "https://www.kabum.com.br/hardware/memoria-ram")
        with self.assertRaises(ValueError):
            KabumPerifericosTemplate()._montar_url_categoria("acessorios")

    def test_factory_cobre_tres_grupos_nas_tres_lojas(self):

        with patch("scrapers.pichau.pichau_scraper.PichauScraper._carregar_cache"):
            for loja in ("pichau", "kabum", "terabyte"):
                for grupo in cat.GRUPOS:
                    self.assertIsNotNone(SiteFactory.criar_template_categoria(loja, grupo), (loja, grupo))

    def test_kabum_fixtures_hardware_e_monitores_validam(self):
        for nome, prefixo in (("kabum_hardware_processadores_next_data.html", "Processador"), ("kabum_monitores_next_data.html", "Monitor")):
            itens = extrair_catalogo(extrair_next_data(ler(nome)))["data"]
            produtos = [produto_de_item(i) for i in itens]
            self.assertTrue(all(produtos))
            self.assertTrue(all(p.nome_produto.startswith(prefixo) for p in produtos))
            self.assertEqual(validar_produtos(produtos, dominio_loja="www.kabum.com.br").motivos, {})

    def test_terabyte_fixtures_hardware_e_monitores(self):
        produtos, desc = extrair_cards(ler("terabyte_hardware_placas_mae_cards.html"))
        self.assertEqual((len(produtos), desc), (5, 0))
        self.assertTrue(all(p.nome_produto.startswith("Placa M") for p in produtos))
        produtos, desc = extrair_cards(ler("terabyte_monitores_cards.html"))
        self.assertEqual((len(produtos), desc), (5, 1))  # 1 card esgotado sem preco

    def test_pichau_fixtures_hardware_e_monitores(self):
        with patch("scrapers.pichau.pichau_scraper.PichauScraper._carregar_cache"):
            t = SiteFactory.criar_template_categoria("pichau", "hardware")
        for nome, prefixo in (("pichau_hardware_processadores_cards.html", "Processador"), ("pichau_monitores_cards.html", "Monitor")):
            t._html_paginas_pesquisa = [ler(nome)]
            produtos, desc = t.extrair_produtos()
            self.assertEqual((len(produtos), desc), (6, 0))
            self.assertTrue(all(p.nome_produto.startswith(prefixo) for p in produtos))
            self.assertTrue(all(p.preco > Decimal("0") for p in produtos))

    def test_caminhos_confirmados_sao_absolutos(self):
        for func in (kabum_caminho, terabyte_caminho):
            for c in cat.GRUPO_POR_CANONICO:
                caminho = func(c)
                self.assertTrue(caminho is None or caminho.startswith("/"))

    def test_api_relevancia_e_tipos(self):
        amostras = {
            "mousepad": "Mousepad Gamer Pichau", "placa-mae": "Placa-Mãe MSI B550", "placa-de-video": "Placa de Vídeo Zotac",
            "caixa-de-som": "Caixa de Som JBL", "monitores-gamer": "Monitor Gamer AOC", "hd": "HD WD Red", "memoria": "Memória XPG",
        }
        for c, nome in amostras.items():
            self.assertTrue(RELEVANCIA_NOME[c].search(normalizar(nome)), c)
        self.assertFalse(RELEVANCIA_NOME["monitores-gamer"].search(normalizar("Smart TV SEMP")))
        self.assertIn("caixa de som", tipos_da_categoria("caixa-de-som"))
        self.assertIn("fone-de-ouvido", tipos_da_categoria("headset"))


class ExecutarTodasLojasTests(unittest.TestCase):
    def setUp(self):
        import executar_todas_lojas as etl

        self.etl = etl

    def test_resolver_categorias_grupos_e_aliases(self):
        r = self.etl.resolver_categorias(["fone", "headset", "monitores"])
        self.assertEqual(r, ["headset", "monitores-gamer"])
        self.assertEqual(self.etl.resolver_categorias(["todas"]), self.etl.categorias_de_todos_os_grupos())
        with self.assertRaises(ValueError):
            self.etl.resolver_categorias(["perifericos2"])

    def test_pulado_nao_e_falha_e_circuit_breaker(self):
        chamadas = []

        def falso(loja, categoria):
            chamadas.append((loja, categoria))
            base = self.etl._linha_base(loja, categoria)
            if categoria == "ssd":
                return {**base, "status": "pulado", "erro": "sem caminho"}
            return {**base, "status": "falha", "erro": "HTTP 403"}

        with patch.object(self.etl.time, "sleep"):
            linhas = self.etl.executar_plano(["kabum"], ["mouse", "ssd", "teclado", "headset", "webcam", "fonte"], 0, falso)
        self.assertEqual([c for _, c in chamadas], ["mouse", "ssd", "teclado", "headset"])
        self.assertEqual(linhas[-1]["status"], "pulado")
        self.assertIn("bloqueada", linhas[-1]["erro"])


if __name__ == "__main__":
    unittest.main()
