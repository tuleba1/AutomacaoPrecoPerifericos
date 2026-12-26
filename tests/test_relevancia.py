"""Relevancia por nome (app/scrapers/relevancia.py), filtro do scraper e filtro da API."""

import ast
import unittest
from datetime import datetime
from decimal import Decimal
from pathlib import Path
from unittest.mock import Mock, patch

from api.services import consultas
from app.scrapers import relevancia
from app.scrapers.base.produto_utils import ProdutoColetado
from app.scrapers.kabum.templates.perifericos import extrair_catalogo, extrair_next_data, produto_de_item
from app.scrapers.relevancia import (
    CATEGORIAS_COM_FILTRO_SCRAPER,
    RGX_KIT,
    nome_pertence_a_categoria as pertence,
)
from app.scrapers.terabyte.templates.perifericos import extrair_cards
from app.scrapers.validacao import validar_produtos

FIXTURES = Path(__file__).parent / "fixtures"


def ler(n):
    return (FIXTURES / n).read_text(encoding="utf-8")


class RelevanciaTests(unittest.TestCase):
    def test_casos_reais(self):
        dentro = [
            ("monitores-gamer", "Monitor Gamer AOC Agon G4"), ("monitores-gamer", "Monitor Portátil 15.6"),
            ("monitores-gamer", "Monitor Curvo Samsung"), ("headset", "Headset Gamer Redragon"),
            ("headset", "Fone de Ouvido JBL"), ("ssd", "SSD Kingston NV3"), ("ssd", "Unidade SSD Crucial"),
            ("mousepad", "Mouse Pad Gamer Grande"), ("mousepad", "Mousepad Gamer"), ("mouse", "Mouse Gamer Logitech"),
            ("mouse", "Mini Mouse Logitech M185"), ("memoria", "Kit 2 Memória Ram Kingston Fury DDR4"),
            ("memoria", "Kit Memória Kingston 16GB (2x8GB)"), ("memoria", "Memória Corsair"),
            ("placa-mae", "Placa-Mãe MSI B550"), ("placa-de-video", "Placa de Vídeo Zotac"),
            ("acessorios", "Qualquer coisa"),
        ]
        fora = [
            ("monitores-gamer", "Smart TV SEMP S42R"), ("monitores-gamer", "Lightbar SuperFrame Lumen"),
            ("monitores-gamer", "Suporte para Monitor"), ("gabinete", "Combo Montech, Gabinete + Water Cooler"),
            ("mouse", "Mouse Pad Gamer Grande"), ("mouse", "Mousepad Gamer Rise Mode"), ("mouse", "Kit Teclado e Mouse"),
            ("teclado", "Kit Teclado e Mouse"), ("placa-de-video", "Suporte Para Placa De Vídeo"),
            ("processador", "Adaptador Socket Para Processador Intel"),
        ]
        for c, n in dentro:
            self.assertTrue(pertence(c, n), (c, n))
        for c, n in fora:
            self.assertFalse(pertence(c, n), (c, n))

    def test_regra_secundaria_marca_antes_do_tipo(self):
        ok = [("monitores-gamer", "Smart Monitor Samsung M7 32"), ("monitores-gamer", "Samsung Odyssey G5 Monitor"),
              ("memoria", "Módulo de Memória 8GB"), ("memoria", "Kit 2x8GB Memoria"), ("memoria", "Kit Memória DDR4 2x8GB"),
              ("processador", "AMD Ryzen 5 5600 Processador"), ("ssd", "Samsung SSD Sata 870 Evo")]
        no = [("monitores-gamer", "Smart TV 43 Samsung"), ("monitores-gamer", "Lightbar para Monitor"),
              ("monitores-gamer", "Suporte para Monitor"), ("memoria", "Kit Upgrade AMD Ryzen 5 Placa Mãe"),
              ("memoria", "Cartão de Memória 64GB"), ("processador", "Cooler para Processador"),
              ("processador", "Adaptador Socket AM5 Processador"), ("ssd", "Case Gaveta SSD"),
              ("ssd", "Dissipador SSD M.2"), ("mouse", "Logitech Mouse Pad Grande"),
              ("headset", "Suporte Para Headset Mancer"), ("placa-de-video", "Suporte Placa De Vídeo Vertical")]
        for c, n in ok:
            self.assertTrue(pertence(c, n), (c, n))
        for c, n in no:
            self.assertFalse(pertence(c, n), (c, n))

    def test_acessorios_extras_e_keyboard(self):
        no = [("monitores-gamer", "Filtro Anti-reflexo Monitor 24"), ("monitores-gamer", "Mesa Gamer Monitor"),
              ("monitores-gamer", "Cadeira Gamer Monitor"), ("monitores-gamer", "Fonte Monitor LG 12V"),
              ("processador", "Pasta Térmica Arctic MX-4 Processador"), ("processador", "Soquete Processador AM5"),
              ("processador", "Contact Frame Processador Intel"), ("headset", "Almofada Fone Headset"),
              ("hd", "Lacre Hd"), ("headset", "Gamer Headset Stand"), ("memoria", "Kit Memória + Processador"),
              ("memoria", "Kit Memória Gabinete")]
        ok = [("memoria", "Kit 2x8GB Memoria"), ("fonte", "Fonte Corsair 850W"), ("fonte", "Corsair RM850 Fonte"),
              ("teclado", "Alienware Pro Wireless Gaming Keyboard"), ("teclado", "Keyboard Logitech K120")]
        for c, n in no:
            self.assertFalse(pertence(c, n), (c, n))
        for c, n in ok:
            self.assertTrue(pertence(c, n), (c, n))
        self.assertFalse(pertence("teclado", "Kit 20 Switch Para Teclado"))
        self.assertFalse(pertence("teclado", "Apoio de Pulso para Keyboard"))

    def test_alias_e_kit(self):
        self.assertTrue(pertence("gpu", "Placa de Vídeo X"))
        self.assertTrue(RGX_KIT.search("kit teclado e mouse"))
        self.assertTrue(RGX_KIT.search("combo gamer"))
        self.assertFalse(RGX_KIT.search("teclado kit"))

    def test_so_stdlib(self):
        arvore = ast.parse((Path(relevancia.__file__)).read_text(encoding="utf-8"))
        for no in ast.walk(arvore):
            if isinstance(no, ast.Import):
                mods = [a.name.split(".")[0] for a in no.names]
            elif isinstance(no, ast.ImportFrom):
                mods = ["."] if no.level else [(no.module or "").split(".")[0]]
            else:
                continue
            for m in mods:
                self.assertIn(m, {"__future__", "re", "unicodedata", "."})

    def test_filtro_scraper_so_categorias_seguras(self):
        self.assertEqual(
            CATEGORIAS_COM_FILTRO_SCRAPER,
            {"processador", "placa-mae", "memoria", "placa-de-video", "fonte", "gabinete", "monitores-gamer", "notebook"},
        )

    def test_fixtures_sem_falso_negativo(self):
        nomes = {
            "monitores-gamer": [produto_de_item(i).nome_produto for i in extrair_catalogo(extrair_next_data(ler("kabum_monitores_next_data.html")))["data"]],
            "processador": [produto_de_item(i).nome_produto for i in extrair_catalogo(extrair_next_data(ler("kabum_hardware_processadores_next_data.html")))["data"]],
            "ssd": [produto_de_item(i).nome_produto for i in extrair_catalogo(extrair_next_data(ler("kabum_ssd_next_data.html")))["data"]],
            "placa-mae": [p.nome_produto for p in extrair_cards(ler("terabyte_hardware_placas_mae_cards.html"))[0]],
        }
        for cat, lista in nomes.items():
            self.assertTrue(lista)
            for n in lista:
                self.assertTrue(pertence(cat, n), (cat, n))
        terabyte_monitores = [p.nome_produto for p in extrair_cards(ler("terabyte_monitores_cards.html"))[0]]
        rejeitados = [n for n in terabyte_monitores if not pertence("monitores-gamer", n)]
        self.assertTrue(any(n.startswith("Smart TV") for n in rejeitados))

    def test_kabum_ssd_fixture_inclui_m2(self):
        itens = extrair_catalogo(extrair_next_data(ler("kabum_ssd_next_data.html")))["data"]
        self.assertTrue(any("M.2" in i["name"] or "Nvme" in i["name"] for i in itens))


def p(nome, preco="10.00"):
    return ProdutoColetado(nome, "M", Decimal(preco), url="https://www.kabum.com.br/p")


class ValidacaoForaDaCategoriaTests(unittest.TestCase):
    def test_sem_categoria_comportamento_atual(self):
        r = validar_produtos([p("Smart TV X")])
        self.assertEqual(len(r.validos), 1)
        self.assertEqual(r.motivos, {})

    def test_categoria_sem_filtro_nao_descarta(self):
        r = validar_produtos([p("Suporte para Headset")], categoria="headset")
        self.assertEqual(len(r.validos), 1)

    def test_categoria_com_filtro_descarta(self):
        r = validar_produtos([p("Monitor Gamer A"), p("Smart TV B"), p("Lightbar C")], categoria="monitores-gamer")
        self.assertEqual([x.nome_produto for x in r.validos], ["Monitor Gamer A"])
        self.assertEqual(r.motivos, {"fora_da_categoria": 2})

    def test_ordem_preco_invalido_antes_de_fora_da_categoria(self):
        r = validar_produtos([p("Smart TV B", "0")], categoria="monitores-gamer")
        self.assertEqual(r.motivos, {"preco_nao_positivo": 1})

    def test_fora_da_categoria_nao_chega_a_persistencia(self):
        from app.scrapers.base.execucao import ExecucaoPesquisa
        from tests.test_execucao_generica import ScraperFalso, repo

        r = repo()
        scraper = ScraperFalso([p("Monitor Gamer A"), p("Smart TV B")])
        ExecucaoPesquisa("Kabum", r).executar(scraper, "monitor")
        itens = r.persistir_pesquisa_resumo_e_catalogo.call_args.kwargs["itens"]
        self.assertEqual([i["nome_produto"] for i in itens], ["Monitor Gamer A"])


class ListarProdutosFiltroTests(unittest.TestCase):
    def _linhas(self):
        agora = datetime.now()
        def l(site, nome, tipo="monitores-gamer"):
            return {"id_site": site, "nome_site": f"L{site}", "tipo_produto": tipo, "nome_produto": nome, "marca": "M",
                    "preco": 100 + site, "preco_original": None, "disponivel": True, "url_produto": None, "data_pesquisa": agora}
        return [l(1, "Monitor Gamer A"), l(2, "Smart TV B"), l(3, "Lightbar C"), l(4, "Monitor Portatil D")]

    def test_filtra_por_linha_e_total_coerente(self):
        with patch.object(consultas, "buscar_precos_atuais", return_value=self._linhas()):
            r = consultas.listar_produtos(Mock(), q=None, loja=None, categoria=None, ordem="nome", pagina=1, por_pagina=1)
            self.assertEqual(r["total"], 2)
            self.assertEqual(len(r["itens"]), 1)
            tudo = consultas.listar_produtos(Mock(), q=None, loja=None, categoria=None, ordem="nome",
                                             incluir_fora_do_tipo=True, pagina=1, por_pagina=10)
            self.assertEqual(tudo["total"], 4)

    def test_listagem_so_filtra_categorias_seguras(self):
        agora = datetime.now()
        def l(site, nome, tipo):
            return {"id_site": site, "nome_site": f"L{site}", "tipo_produto": tipo, "nome_produto": nome, "marca": "M",
                    "preco": 100 + site, "preco_original": None, "disponivel": True, "url_produto": None, "data_pesquisa": agora}
        linhas = [
            l(1, "Samsung SSD Sata 870 Evo 500 Gb", "ssd"), l(2, "Alienware Pro Wireless Gaming Keyboard", "teclado"),
            l(3, "Alienware Pro Wireless Gaming Headset", "headset"), l(4, "Seagate Exos Enterprise 24gb Hd", "hd"),
            l(5, "Smart TV SEMP", "monitores-gamer"), l(6, "Mouse Pad Gamer Grande", "mouse"),
            l(7, "Monitor Gamer AOC", "monitores-gamer"), l(8, "Mouse Gamer Logitech", "mouse"),
        ]
        with patch.object(consultas, "buscar_precos_atuais", return_value=linhas):
            r = consultas.listar_produtos(Mock(), q=None, loja=None, categoria=None, ordem="nome", pagina=1, por_pagina=50)
            nomes = {i["nome"] for i in r["itens"]}
            self.assertTrue({"Samsung SSD Sata 870 Evo 500 Gb", "Alienware Pro Wireless Gaming Keyboard",
                             "Alienware Pro Wireless Gaming Headset", "Seagate Exos Enterprise 24gb Hd",
                             "Monitor Gamer AOC", "Mouse Gamer Logitech"} <= nomes)
            self.assertNotIn("Smart TV SEMP", nomes)
            self.assertNotIn("Mouse Pad Gamer Grande", nomes)
            tudo = consultas.listar_produtos(Mock(), q=None, loja=None, categoria=None, ordem="nome",
                                             incluir_fora_do_tipo=True, pagina=1, por_pagina=50)
            self.assertEqual(tudo["total"], 8)
            # o ranking continua com todas as regras
            ranking = consultas.menores_precos(Mock(), categoria=None, limite=5)
        todos = {i["nome"] for c in ranking for i in c["itens"]}
        self.assertIn("Samsung SSD Sata 870 Evo 500 Gb", todos)  # aceito pela regra secundaria
        self.assertNotIn("Smart TV SEMP", todos)

    def test_menores_precos_sem_regressao(self):
        with patch.object(consultas, "buscar_precos_atuais", return_value=self._linhas()):
            r = consultas.menores_precos(Mock(), categoria=None, limite=5)
        self.assertEqual(sorted(i["nome"] for i in r[0]["itens"]), ["Monitor Gamer A", "Monitor Portatil D"])

    def test_parametro_da_api(self):
        from fastapi.testclient import TestClient
        from api.main import app

        c = TestClient(app)
        self.assertEqual(c.get("/api/produtos?incluir_fora_do_tipo=talvez").status_code, 422)
        self.assertEqual(c.get("/api/produtos?incluir_fora_do_tipo=true&por_pagina=1").status_code, 200)

    def test_historico_acha_produto_filtrado(self):
        linhas = self._linhas()
        pid = consultas.agrupar([linhas[1]])[0]["id"]  # Smart TV (fora do tipo)
        with patch.object(consultas, "buscar_precos_atuais", return_value=linhas), \
             patch.object(consultas, "historico_por_pares", return_value=[]):
            self.assertEqual(consultas.historico_por_id(Mock(), pid)["nome"], "Smart TV B")


if __name__ == "__main__":
    unittest.main()
