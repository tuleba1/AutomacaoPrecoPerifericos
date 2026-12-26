"""Matriz completa de categorias: aliases, grupos, caminhos por loja e SiteFactory (offline)."""

import importlib
import unittest
from unittest.mock import patch

from app.scrapers import categorias as cat
from app.scrapers.site_factory import SiteFactory  # antes de qualquer patch 'scrapers.*' (ajusta sys.path)
from app.scrapers.categorias import (
    ALIAS_PARA_CANONICO,
    CATEGORIAS_META,
    GRUPO_POR_CANONICO,
    GRUPOS,
    LOJAS_SUPORTADAS,
    aliases_de,
    canonico,
    canonicos_do_grupo,
    grupo_de,
    normalizar_slug,
    suporta,
)

# Tabela do plano (secao 2): canonico -> aliases esperados (pelo menos estes)
TABELA = {
    "mouse": ["mouses"],
    "teclado": [],
    "headset": ["fone", "fones", "fone-de-ouvido", "headsets"],
    "mousepad": ["mousepads"],
    "microfone": ["microfones"],
    "webcam": ["webcams"],
    "caixa-de-som": ["caixa de som", "caixa", "som"],
    "acessorios": ["acessórios", "acessorio"],
    "processador": ["processadores", "cpu"],
    "placa-mae": ["placas-mae"],
    "memoria": ["memorias", "ram"],
    "placa-de-video": ["placas-de-video", "gpu"],
    "hd": ["hdd"],
    "ssd": [],
    "fonte": ["fontes", "psu"],
    "gabinete": ["gabinetes", "case"],
    "monitores-gamer": ["monitor", "monitores"],
    "notebook": ["notebooks", "laptop", "laptops"],
}
GRUPO_ESPERADO = {
    "perifericos": ["mouse", "teclado", "headset", "mousepad", "microfone", "webcam", "caixa-de-som", "acessorios"],
    "hardware": ["processador", "placa-mae", "memoria", "placa-de-video", "hd", "ssd", "fonte", "gabinete"],
    "monitores": ["monitores-gamer"],
    "notebooks": ["notebook"],
}


def _caminhos(loja):
    return importlib.import_module(f"app.scrapers.{loja}.caminhos")


class AliasesTests(unittest.TestCase):
    def test_todos_os_aliases_da_tabela_viram_canonico(self):
        for canon, aliases in TABELA.items():
            self.assertEqual(canonico(canon), canon)
            for alias in aliases:
                with self.subTest(alias=alias):
                    self.assertEqual(canonico(alias), canon)

    def test_normalizacao(self):
        casos = {
            "Caixa de Som": "caixa-de-som", "acessórios": "acessorios", "Placas-Mãe": "placa-mae",
            "  MOUSES  ": "mouse", "Placa_de_Vídeo": "placa-de-video", "Fone  de   Ouvido": "headset",
            "PLACA DE VIDEO": "placa-de-video", "Monitores": "monitores-gamer",
        }
        for entrada, esperado in casos.items():
            with self.subTest(entrada=entrada):
                self.assertEqual(canonico(entrada), esperado)
        self.assertEqual(normalizar_slug("Caixa de Som"), "caixa-de-som")
        self.assertEqual(normalizar_slug(None), "")
        self.assertEqual(normalizar_slug("--Ação!!--"), "acao")

    def test_meta_vazio_e_desconhecido(self):
        for valor in ("perifericos", "Periférico", "periferico", "", None, "   ", "abacaxi", "mouse; DROP", 123):
            with self.subTest(valor=valor):
                self.assertIsNone(canonico(valor))
        self.assertEqual(CATEGORIAS_META, {"periferico", "perifericos"})
        for meta in CATEGORIAS_META:
            self.assertNotIn(meta, ALIAS_PARA_CANONICO)

    def test_sem_cadeias_de_alias(self):
        for alias, alvo in ALIAS_PARA_CANONICO.items():
            self.assertIn(alvo, GRUPO_POR_CANONICO, alias)
            self.assertEqual(ALIAS_PARA_CANONICO[alvo], alvo, f"{alias} -> {alvo} e cadeia")
            self.assertEqual(normalizar_slug(alias), alias, "chaves devem estar normalizadas")

    def test_canonicos_exatamente_os_da_tabela(self):
        self.assertEqual(set(GRUPO_POR_CANONICO), set(TABELA))

    def test_cada_canonico_tem_um_grupo_valido(self):
        for c, g in GRUPO_POR_CANONICO.items():
            self.assertIn(g, GRUPOS, c)
            self.assertEqual(grupo_de(c), g)
        todos = [c for g in GRUPOS for c in canonicos_do_grupo(g)]
        self.assertEqual(sorted(todos), sorted(GRUPO_POR_CANONICO))
        self.assertEqual(len(todos), len(set(todos)), "canonico em mais de um grupo")
        for g, esperado in GRUPO_ESPERADO.items():
            self.assertEqual(sorted(canonicos_do_grupo(g)), sorted(esperado), g)

    def test_grupo_de_aceita_alias_e_rejeita_desconhecido(self):
        self.assertEqual(grupo_de("gpu"), "hardware")
        self.assertEqual(grupo_de("Fone"), "perifericos")
        self.assertIsNone(grupo_de("xyz"))
        self.assertIsNone(grupo_de("perifericos"))
        self.assertEqual(canonicos_do_grupo("inexistente"), [])
        self.assertEqual(canonicos_do_grupo("Hardware"), canonicos_do_grupo("hardware"))

    def test_aliases_de(self):
        self.assertEqual(sorted(aliases_de("headset")), sorted(["fone", "fones", "fone-de-ouvido", "headsets"]))
        self.assertEqual(aliases_de("ssd"), [])
        self.assertEqual(aliases_de("nada"), [])
        self.assertIn("gpu", aliases_de("placas-de-video"))  # aceita alias na entrada
        self.assertNotIn("headset", aliases_de("headset"))

    def test_modulo_so_stdlib(self):
        import ast
        from pathlib import Path

        arvore = ast.parse(Path(cat.__file__).read_text(encoding="utf-8"))
        permitidos = {"__future__", "importlib", "re", "unicodedata"}
        for no in ast.walk(arvore):
            if isinstance(no, ast.Import):
                self.assertTrue({a.name.split(".")[0] for a in no.names} <= permitidos)
            elif isinstance(no, ast.ImportFrom):
                self.assertIn(no.module.split(".")[0], permitidos)


class CaminhosTests(unittest.TestCase):
    def test_caminhos_so_tem_chaves_canonicas_e_cobrem_todas(self):
        for loja in LOJAS_SUPORTADAS:
            chaves = set(_caminhos(loja).CAMINHOS)
            self.assertEqual(chaves, set(GRUPO_POR_CANONICO), loja)
            for chave in chaves:
                self.assertEqual(canonico(chave), chave, f"{loja}:{chave} nao e canonico")

    def test_caminhos_sao_absolutos_sem_query_nem_barra_final(self):
        for loja in LOJAS_SUPORTADAS:
            for c, caminho in _caminhos(loja).CAMINHOS.items():
                if caminho is None:
                    continue
                with self.subTest(loja=loja, categoria=c):
                    self.assertTrue(caminho.startswith("/"))
                    self.assertNotIn("?", caminho)
                    self.assertNotIn(" ", caminho)
                    self.assertFalse(caminho.endswith("/"))
                    self.assertNotIn("//", caminho)

    def test_suporta_coerente_com_caminhos(self):
        for loja in LOJAS_SUPORTADAS:
            for c in GRUPO_POR_CANONICO:
                self.assertEqual(suporta(loja, c), _caminhos(loja).caminho_categoria(c) is not None, (loja, c))

    def test_suporta_aceita_alias_e_rejeita_invalidos(self):
        self.assertEqual(suporta("pichau", "gpu"), suporta("pichau", "placa-de-video"))
        self.assertTrue(suporta("PICHAU ", "gpu"))
        for loja, c in (("xyz", "mouse"), ("", "mouse"), (None, "mouse"), ("pichau", "perifericos"), ("pichau", "abacaxi"), ("kabum", None)):
            self.assertFalse(suporta(loja, c), (loja, c))

    def test_lacunas_declaradas(self):
        self.assertFalse(suporta("kabum", "acessorios"))
        self.assertFalse(suporta("terabyte", "acessorios"))
        self.assertFalse(suporta("terabyte", "mousepad"))
        self.assertFalse(suporta("terabyte", "hd"))
        self.assertTrue(suporta("pichau", "acessorios"))
        # toda categoria tem ao menos uma loja
        for c in GRUPO_POR_CANONICO:
            self.assertTrue(any(suporta(l, c) for l in LOJAS_SUPORTADAS), c)


def _templates():
    with patch("scrapers.pichau.pichau_scraper.PichauScraper._carregar_cache"):
        return {
            (loja, grupo): SiteFactory.criar_template_categoria(loja, grupo)
            for loja in LOJAS_SUPORTADAS
            for grupo in GRUPOS
        }


class UrlPorLojaTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.templates = _templates()

    def _url(self, loja, grupo, termo):
        t = self.templates[(loja, grupo)]
        return t._montar_url_produto(termo) if loja == "pichau" else t._montar_url_categoria(termo)

    def test_factory_3_lojas_x_4_grupos(self):
        for chave, t in self.templates.items():
            self.assertIsNotNone(t, chave)
        self.assertEqual(len({type(t) for t in self.templates.values()}), 12)

    def test_factory_grupo_invalido_e_loja_invalida(self):
        self.assertIsNone(SiteFactory.criar_template_categoria("kabum", "inexistente"))
        self.assertIsNone(SiteFactory.criar_template_categoria("outraloja", "hardware"))

    def test_alias_e_canonico_geram_mesma_url(self):
        for loja in LOJAS_SUPORTADAS:
            for canon, aliases in TABELA.items():
                if not suporta(loja, canon):
                    continue
                grupo = GRUPO_POR_CANONICO[canon]
                esperado = self._url(loja, grupo, canon)
                for alias in aliases:
                    with self.subTest(loja=loja, alias=alias):
                        self.assertEqual(self._url(loja, grupo, alias), esperado)

    def test_url_usa_caminho_da_tabela(self):
        bases = {"pichau": "https://www.pichau.com.br", "kabum": "https://www.kabum.com.br", "terabyte": "https://www.terabyteshop.com.br"}
        for loja in LOJAS_SUPORTADAS:
            for canon, grupo in GRUPO_POR_CANONICO.items():
                caminho = _caminhos(loja).caminho_categoria(canon)
                if caminho is None:
                    continue
                with self.subTest(loja=loja, categoria=canon):
                    self.assertEqual(self._url(loja, grupo, canon), bases[loja] + caminho)

    def test_categoria_sem_caminho_levanta_erro_claro(self):
        for loja in LOJAS_SUPORTADAS:
            for canon, grupo in GRUPO_POR_CANONICO.items():
                if suporta(loja, canon):
                    continue
                with self.subTest(loja=loja, categoria=canon):
                    with self.assertRaises(ValueError) as ctx:
                        self._url(loja, grupo, canon)
                    self.assertIn("sem caminho confirmado", str(ctx.exception))

    def test_kabum_terabyte_categoria_desconhecida_levanta(self):
        for loja in ("kabum", "terabyte"):
            with self.assertRaises(ValueError):
                self._url(loja, "perifericos", "abacaxi")
            with self.assertRaises(ValueError):
                self._url(loja, "perifericos", "perifericos")

    def test_pichau_preserva_pagesize_e_page(self):
        from app.scrapers.pichau.templates.perifericos import PichauPerifericosTemplate as P

        base = "https://www.pichau.com.br/hardware/processadores"
        self.assertEqual(P._url_com_pagina(base, 1, 200), base + "?pageSize=200")
        self.assertEqual(P._url_com_pagina(base, 3, 200), base + "?pageSize=200&page=3")
        # query existente e preservada; page antigo e removido na pagina 1
        com_filtro = base + "?sort=price&page=9"
        self.assertEqual(P._url_com_pagina(com_filtro, 1, 100), base + "?sort=price&pageSize=100")
        self.assertEqual(P._url_com_pagina(com_filtro, 2, 100), base + "?sort=price&page=2&pageSize=100")

    def test_pichau_tamanho_pagina_do_template(self):
        t = self.templates[("pichau", "hardware")]
        url = t._url_com_pagina(t._montar_url_produto("cpu"), 2, t.tamanho_pagina)
        self.assertIn(f"pageSize={t.tamanho_pagina}", url)
        self.assertIn("page=2", url)
        self.assertTrue(url.startswith("https://www.pichau.com.br/hardware/processadores?"))


if __name__ == "__main__":
    unittest.main()
