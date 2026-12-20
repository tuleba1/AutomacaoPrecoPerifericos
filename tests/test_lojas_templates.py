"""Testes offline dos templates Kabum/Terabyte usando snapshots reais em tests/fixtures/."""

import unittest
from decimal import Decimal
from pathlib import Path

from app.scrapers.kabum.templates.perifericos import (
    KabumPerifericosTemplate,
    extrair_catalogo,
    extrair_next_data,
    oferta_ativa,
    produto_de_item,
)
from app.scrapers.terabyte.templates.perifericos import TerabytePerifericosTemplate, extrair_cards
from app.scrapers.validacao import validar_produtos

FIXTURES = Path(__file__).parent / "fixtures"
AGORA = 1797638400  # 2026-12-19, dentro da janela da oferta do snapshot


def ler(nome):
    return (FIXTURES / nome).read_text(encoding="utf-8")


class KabumTests(unittest.TestCase):
    def setUp(self):
        self.itens = extrair_catalogo(extrair_next_data(ler("kabum_mouse_next_data.html")))["data"]

    def test_oferta_ativa_define_preco_exibido(self):
        item = next(i for i in self.itens if i["code"] == 904345)
        p = produto_de_item(item, AGORA)
        self.assertEqual(p.preco, Decimal("149.99"))  # offer.priceWithDiscount
        self.assertEqual(p.preco_original, Decimal("333.32"))
        self.assertEqual(p.marca, "Attack Shark")
        self.assertTrue(p.url.startswith("https://www.kabum.com.br/produto/904345/"))
        self.assertTrue(p.disponivel)

    def test_oferta_expirada_usa_preco_a_vista(self):
        item = next(i for i in self.itens if i["code"] == 904345)
        p = produto_de_item(item, item["offer"]["endsAt"] + 10)
        self.assertEqual(p.preco, Decimal("299.99"))  # priceWithDiscount

    def test_sem_oferta_e_marketplace(self):
        item = next(i for i in self.itens if i["code"] == 589135)
        p = produto_de_item(item, AGORA)
        self.assertEqual(p.preco, Decimal("9.99"))
        self.assertIsNone(p.preco_original)

    def test_todos_os_itens_do_snapshot_validam(self):
        produtos = [produto_de_item(i, AGORA) for i in self.itens]
        self.assertTrue(all(produtos))
        r = validar_produtos(produtos, dominio_loja="www.kabum.com.br")
        self.assertEqual(r.motivos, {})
        self.assertEqual(len(r.validos), len(self.itens))

    def test_oferta_ativa_janela(self):
        self.assertTrue(oferta_ativa({"startsAt": 10, "endsAt": 20}, 15))
        self.assertFalse(oferta_ativa({"startsAt": 10, "endsAt": 20}, 25))
        self.assertFalse(oferta_ativa(None, 15))

    def test_next_data_ausente_gera_erro_claro(self):
        with self.assertRaises(ValueError):
            extrair_next_data("<html>sem dados</html>")

    def test_mapeamento_de_categorias(self):
        t = KabumPerifericosTemplate()
        self.assertTrue(t._montar_url_categoria("mouse").endswith("/perifericos/-mouse-gamer"))
        self.assertTrue(t._montar_url_categoria("headset").endswith("/perifericos/headset-gamer"))
        with self.assertRaises(ValueError):
            t._montar_url_categoria("categoria-inexistente")


class TerabyteTests(unittest.TestCase):
    def test_cards_disponiveis_e_esgotados(self):
        motivos = {}
        produtos, descartados = extrair_cards(ler("terabyte_mouse_cards.html"), motivos=motivos)
        self.assertEqual(len(produtos), 8)
        self.assertEqual(descartados, 2)
        self.assertEqual(motivos, {"esgotado_sem_preco": 2})
        p = produtos[0]
        self.assertEqual(p.preco, Decimal("6.99"))  # preco a vista no Pix
        self.assertEqual(p.preco_original, Decimal("19.99"))
        self.assertTrue(p.url.startswith("https://www.terabyteshop.com.br/produto/"))
        self.assertTrue(all(x.disponivel for x in produtos))

    def test_snapshot_valida(self):
        produtos, _ = extrair_cards(ler("terabyte_mouse_cards.html"))
        r = validar_produtos(produtos, dominio_loja="www.terabyteshop.com.br")
        self.assertEqual(r.motivos, {})

    def test_mapeamento_de_categorias(self):
        t = TerabytePerifericosTemplate()
        self.assertTrue(t._montar_url_categoria("headset").endswith("/perifericos/fone-de-ouvido"))
        with self.assertRaises(ValueError):
            t._montar_url_categoria("xyz")


if __name__ == "__main__":
    unittest.main()
