"""QA complementar: relevancia, validacao, execucao e API (sem rede, sem gravar no banco)."""

import ast
import logging
import unittest
from datetime import datetime
from decimal import Decimal
from pathlib import Path
from unittest.mock import Mock, patch

from api.services import consultas
from app.scrapers import relevancia
from app.scrapers.base.execucao import ExecucaoPesquisa
from app.scrapers.base.produto_utils import ProdutoColetado
from app.scrapers.kabum.templates.perifericos import extrair_catalogo, extrair_next_data, produto_de_item
from app.scrapers.relevancia import nome_pertence_a_categoria as pertence
from app.scrapers.validacao import validar_produtos
from tests.test_execucao_generica import ScraperFalso, repo

FIXTURES = Path(__file__).parent / "fixtures"


def p(nome, preco="10.00"):
    return ProdutoColetado(nome, "M", Decimal(preco), url="https://www.kabum.com.br/p")


class ImportsTests(unittest.TestCase):
    def test_importa_apenas_stdlib_e_categorias(self):
        arvore = ast.parse(Path(relevancia.__file__).read_text(encoding="utf-8"))
        achados = []
        for no in ast.walk(arvore):
            if isinstance(no, ast.Import):
                achados += [(a.name, 0) for a in no.names]
            elif isinstance(no, ast.ImportFrom):
                achados.append((no.module or "", no.level))
        for modulo, nivel in achados:
            if nivel:
                self.assertEqual((modulo, nivel), ("categorias", 1))
            else:
                self.assertIn(modulo, {"__future__", "re", "unicodedata"})


class NomePertenceTests(unittest.TestCase):
    def test_parametrizado(self):
        casos = [
            ("monitores-gamer", "Monitor Gamer AOC", True),
            ("monitores-gamer", "Monitor Portátil 15.6", True),
            ("monitores-gamer", "Monitor Curvo Samsung", True),
            ("monitores-gamer", "Smart TV SEMP", False),
            ("monitores-gamer", "Lightbar SuperFrame", False),
            ("monitores-gamer", "Suporte para Monitor", False),
            ("gabinete", "Combo Gabinete + Fonte", False),
            ("gabinete", "Gabinete Gamer X", True),
            ("mouse", "Kit Teclado e Mouse", False),
            ("mouse", "Mouse Pad Gamer", False),
            ("mouse", "Mouse Padrão USB", True),
            ("mouse", "Mini Mouse", True),
            ("mouse", "Mouses Sem Fio", True),
            ("mousepad", "Mouse Pad Gamer", True),
            ("placa-mae", "Placa-Mãe B550", True),
            ("memoria", "Memória DDR4", True),
            ("memoria", "Kit 2 Memória Ram 8GB", True),
            ("memoria", "Suporte de Memória", False),
            ("acessorios", "Qualquer coisa", True),
            ("categoria-inexistente", "Qualquer", True),
            (None, "Qualquer", True),
            ("gpu", "Placa de Vídeo RTX", True),
            ("gpu", "Suporte Placa de Vídeo", False),
            ("cpu", "Processador Ryzen", True),
            ("cpu", "Cooler para Processador", False),
        ]
        for cat, nome, esperado in casos:
            with self.subTest(cat=cat, nome=nome):
                self.assertIs(pertence(cat, nome), esperado)

    def test_nome_vazio_ou_none_em_categoria_com_regra(self):
        self.assertFalse(pertence("mouse", ""))
        self.assertFalse(pertence("mouse", None))


class ValidarProdutosQATests(unittest.TestCase):
    def test_sem_categoria_identico(self):
        r = validar_produtos([p("Smart TV"), p("Mouse"), p("mouse", "9.00")])
        self.assertEqual([x.nome_produto for x in r.validos], ["Smart TV", "mouse"])
        self.assertEqual(r.motivos, {"duplicado": 1})

    def test_categoria_do_conjunto_contabiliza(self):
        r = validar_produtos([p("Fonte 500W"), p("Cabo de Fonte"), p("Kit Fonte")], categoria="fonte")
        self.assertEqual(len(r.validos), 1)
        self.assertEqual(r.motivos, {"fora_da_categoria": 2})

    def test_categorias_fora_do_conjunto_nao_descartam(self):
        for cat in ("teclado", "ssd", "mouse", "headset", "hd"):
            with self.subTest(cat=cat):
                r = validar_produtos([p("Samsung 870 Evo"), p("Suporte X")], categoria=cat)
                self.assertEqual(len(r.validos), 2)

    def test_alias_e_canonizado_e_filtra_na_validacao_direta(self):
        # validar_produtos canoniza a categoria (alias "monitor" -> canonico com filtro)
        r = validar_produtos([p("Smart TV")], categoria="monitor")
        self.assertEqual(len(r.validos), 0)
        self.assertEqual(r.motivos, {"fora_da_categoria": 1})

    def test_um_motivo_por_item_e_ordem(self):
        itens = [
            p(" ", "10"),                 # nome_vazio
            p("Smart TV A", "-1"),        # preco antes de categoria
            p("Smart TV B"),              # fora_da_categoria
            p("Monitor X", "20"),         # valido
            p("monitor x", "30"),         # duplicado
            p("Monitor Y", "5"),          # valido
        ]
        r = validar_produtos(itens, categoria="monitores-gamer")
        self.assertEqual(len(r.descartados) + len(r.validos), len(itens))
        self.assertEqual(r.motivos, {"nome_vazio": 1, "preco_nao_positivo": 1, "fora_da_categoria": 1, "duplicado": 1})
        self.assertEqual([x.nome_produto for x in r.validos], ["Monitor X", "Monitor Y"])
        self.assertEqual(r.validos[0].preco, Decimal("20"))

    def test_duplicado_fora_da_categoria_conta_so_fora(self):
        r = validar_produtos([p("Smart TV"), p("Smart TV")], categoria="monitores-gamer")
        self.assertEqual(r.motivos, {"fora_da_categoria": 2})

    def test_deterministico(self):
        itens = [p("Monitor A"), p("Smart TV"), p("monitor a", "5.00")]
        a = validar_produtos(itens, categoria="monitores-gamer")
        b = validar_produtos(itens, categoria="monitores-gamer")
        self.assertEqual(a.motivos, b.motivos)
        self.assertEqual([x.preco for x in a.validos], [x.preco for x in b.validos])


class ExecucaoForaDaCategoriaTests(unittest.TestCase):
    def test_motivos_e_persistencia(self):
        r = repo()
        res = ExecucaoPesquisa("Kabum", r).executar(
            ScraperFalso([p("Monitor Gamer A"), p("Smart TV B"), p("Lightbar C")]), "monitores-gamer"
        )
        self.assertEqual(res["status"], "OK")
        self.assertEqual(res["motivos_descarte"]["fora_da_categoria"], 2)
        self.assertEqual(res["validos"], 1)
        itens = r.persistir_pesquisa_resumo_e_catalogo.call_args.kwargs["itens"]
        self.assertEqual([i["nome_produto"] for i in itens], ["Monitor Gamer A"])

    def test_todos_descartados_falha(self):
        r = repo()
        res = ExecucaoPesquisa("Kabum", r).executar(
            ScraperFalso([p("Smart TV B"), p("Lightbar C")]), "monitores-gamer"
        )
        self.assertEqual(res["status"], "ERROR")
        self.assertIn("fora_da_categoria", res["erro"])
        r.persistir_pesquisa_resumo_e_catalogo.assert_not_called()
        self.assertEqual(r.registrar_execucao.call_args.kwargs["status"], "falha")

    def test_alias_gpu_aplica_filtro(self):
        r = repo()
        res = ExecucaoPesquisa("Kabum", r).executar(
            ScraperFalso([p("Placa de Vídeo RTX"), p("Suporte para Placa de Vídeo")]), "gpu"
        )
        self.assertEqual(res["produto"], "placa-de-video")
        itens = r.persistir_pesquisa_resumo_e_catalogo.call_args.kwargs["itens"]
        self.assertEqual([i["nome_produto"] for i in itens], ["Placa de Vídeo RTX"])

    def test_categoria_sem_filtro_scraper_nao_descarta(self):
        r = repo()
        ExecucaoPesquisa("Kabum", r).executar(ScraperFalso([p("Samsung SSD 870"), p("Kingston NV3")]), "ssd")
        itens = r.persistir_pesquisa_resumo_e_catalogo.call_args.kwargs["itens"]
        self.assertEqual(len(itens), 2)

    def test_warning_quando_maioria_descartada(self):
        r = repo()
        with self.assertLogs("app.scrapers.base.execucao", level=logging.WARNING) as cm:
            ExecucaoPesquisa("Kabum", r).executar(
                ScraperFalso([p("Monitor A")] + [p(f"Smart TV {i}") for i in range(9)]), "monitores-gamer"
            )
        self.assertTrue(any("fora_da_categoria" in m for m in cm.output))


def _linha(site, nome, tipo="monitores-gamer", preco=None, marca="M"):
    return {"id_site": site, "nome_site": f"L{site}", "tipo_produto": tipo, "nome_produto": nome, "marca": marca,
            "preco": preco or 100 + site, "preco_original": None, "disponivel": True, "url_produto": None,
            "data_pesquisa": datetime.now()}


class ApiListagemQATests(unittest.TestCase):
    def test_422_incluir_fora_do_tipo_invalido(self):
        from fastapi.testclient import TestClient
        from api.main import app

        c = TestClient(app)
        self.assertEqual(c.get("/api/produtos?incluir_fora_do_tipo=abc").status_code, 422)

    def test_paginacao_coerente(self):
        linhas = [_linha(i, f"Monitor Gamer {i:02d}", marca=f"M{i}") for i in range(1, 6)]
        linhas += [_linha(10 + i, f"Smart TV {i}", marca=f"T{i}") for i in range(3)]
        vistos = []
        with patch.object(consultas, "buscar_precos_atuais", return_value=linhas):
            for pg in range(1, 7):
                r = consultas.listar_produtos(Mock(), q=None, loja=None, categoria=None, ordem="nome",
                                              pagina=pg, por_pagina=1)
                self.assertEqual(r["total"], 5)
                vistos += [i["nome"] for i in r["itens"]]
        self.assertEqual(len(vistos), 5)
        self.assertEqual(len(set(vistos)), 5)
        self.assertFalse(any("TV" in n for n in vistos))

    def test_grupo_multiloja_mantem_ofertas_pertinentes(self):
        # mesma chave (marca+nome normalizado): ofertas de varias lojas permanecem juntas
        linhas = [_linha(1, "Monitor Gamer X", preco=100), _linha(2, "monitor  gamer x", preco=90),
                  _linha(3, "Smart TV X", preco=50)]
        with patch.object(consultas, "buscar_precos_atuais", return_value=linhas):
            r = consultas.listar_produtos(Mock(), q=None, loja=None, categoria=None, ordem="nome", pagina=1, por_pagina=10)
        self.assertEqual(r["total"], 1)
        self.assertEqual(sorted(o["loja"] for o in r["itens"][0]["lojas"]), ["L1", "L2"])

    def test_historico_produto_escondido(self):
        linhas = [_linha(1, "Monitor Gamer A"), _linha(2, "Smart TV B")]
        pid = consultas.agrupar([linhas[1]])[0]["id"]
        with patch.object(consultas, "buscar_precos_atuais", return_value=linhas), \
             patch.object(consultas, "historico_por_pares", return_value=[]):
            self.assertEqual(consultas.historico_por_id(Mock(), pid)["nome"], "Smart TV B")

    def test_menores_precos_regras(self):
        linhas = [_linha(1, "Mouse Gamer", "mouse"), _linha(2, "Mouse Pad Gamer", "mouse"),
                  _linha(3, "Samsung SSD 870", "ssd"), _linha(4, "SSD Kingston", "ssd")]
        with patch.object(consultas, "buscar_precos_atuais", return_value=linhas):
            r = consultas.menores_precos(Mock(), categoria=None, limite=5)
        por_cat = {c["categoria"]: [i["nome"] for i in c["itens"]] for c in r}
        self.assertEqual(por_cat["mouse"], ["Mouse Gamer"])
        # "Samsung SSD 870" passou a ser aceito pela regra secundaria (tipo na janela, sem acessorio)
        self.assertEqual(sorted(por_cat["ssd"]), ["SSD Kingston", "Samsung SSD 870"])


class KabumSsdFixtureTests(unittest.TestCase):
    def test_oito_produtos_validos_incluindo_m2(self):
        html = (FIXTURES / "kabum_ssd_next_data.html").read_text(encoding="utf-8")
        itens = extrair_catalogo(extrair_next_data(html))["data"]
        produtos = [produto_de_item(i) for i in itens]
        produtos = [x for x in produtos if x is not None]
        self.assertEqual(len(produtos), 8)
        r = validar_produtos(produtos, dominio_loja="www.kabum.com.br", categoria="ssd")
        self.assertEqual(len(r.validos), 8, r.motivos)
        self.assertTrue(any("m.2" in x.nome_produto.lower() or "nvme" in x.nome_produto.lower() for x in r.validos))


if __name__ == "__main__":
    unittest.main()
