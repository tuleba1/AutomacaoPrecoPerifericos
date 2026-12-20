import unittest
from decimal import Decimal
from unittest.mock import Mock

from app.scrapers.base.execucao import ExecucaoPesquisa
from app.scrapers.base.produto_utils import ProdutoColetado, RespostaPagina
from database.repositories.scraper_repository import SiteInfo


class ScraperFalso:
    url = "https://www.kabum.com.br"
    loja = "kabum"
    motivos_extracao = {"esgotado_sem_preco": 2}

    def __init__(self, produtos, acesso=200, erro_pesquisa=None):
        self._produtos = produtos
        self._acesso = acesso
        self._erro = erro_pesquisa
        self.fechado = False

    def acessar_pagina(self, url):
        return RespostaPagina(self._acesso, url, "x")

    def pesquisar_produto(self, produto):
        if self._erro:
            raise ValueError(self._erro)
        return RespostaPagina(200, self.url, "x")

    def extrair_produtos(self):
        return self._produtos, 2

    def fechar(self):
        self.fechado = True


def repo(ativo=True):
    r = Mock()
    r.obter_site_por_nome.return_value = SiteInfo(7, "Kabum", ativo)
    r.obter_id_tipo_produto.return_value = 1
    r.valores_status_execucao.return_value = {"sucesso", "falha", "parcial"}
    r.persistir_pesquisa_resumo_e_catalogo.side_effect = lambda **kw: (len(kw["itens"]), 0)
    return r


def prod(nome, preco, **kw):
    return ProdutoColetado(nome, "Marca", Decimal(preco), **kw)


class ExecucaoGenericaTests(unittest.TestCase):
    def test_persiste_somente_validos_com_colunas_novas(self):
        r = repo()
        bons = [
            prod("Mouse A", "10.00", url="https://www.kabum.com.br/p/1", disponivel=True, preco_original=Decimal("20.00")),
            prod("Mouse B", "0", url=None),  # preco invalido
        ]
        scraper = ScraperFalso(bons)
        res = ExecucaoPesquisa("Kabum", r).executar(scraper, "mouse")

        self.assertEqual(res["status"], "OK")
        self.assertEqual((res["coletados"], res["validos"], res["itens_coletados"]), (4, 1, 1))
        self.assertEqual(res["descartados"], 3)  # 2 esgotados + 1 invalido
        self.assertEqual(res["motivos_descarte"], {"esgotado_sem_preco": 2, "preco_nao_positivo": 1})
        item = r.persistir_pesquisa_resumo_e_catalogo.call_args.kwargs["itens"][0]
        self.assertEqual(item["url_produto"], "https://www.kabum.com.br/p/1")
        self.assertIs(item["disponivel"], True)
        self.assertEqual(item["preco_original"], Decimal("20.00"))
        self.assertEqual(r.registrar_execucao.call_args.kwargs["status"], "sucesso")
        self.assertTrue(scraper.fechado)

    def test_falha_registra_etapa_e_http(self):
        r = repo()
        scraper = ScraperFalso([], erro_pesquisa="Bloqueio detectado na pagina 1 (HTTP 403)")
        res = ExecucaoPesquisa("Kabum", r).executar(scraper, "mouse")

        self.assertEqual(res["status"], "ERROR")
        kw = r.registrar_execucao.call_args.kwargs
        self.assertEqual(kw["status"], "falha")
        self.assertIn("etapa=paginacao", kw["mensagem_erro"])
        self.assertIn("http=403", kw["mensagem_erro"])
        r.persistir_pesquisa_resumo_e_catalogo.assert_not_called()

    def test_acesso_com_http_diferente_de_200_falha(self):
        r = repo()
        res = ExecucaoPesquisa("Kabum", r).executar(ScraperFalso([], acesso=403), "mouse")
        self.assertEqual(res["status"], "ERROR")
        self.assertIn("etapa=acesso", r.registrar_execucao.call_args.kwargs["mensagem_erro"])

    def test_zero_validos_e_falha(self):
        r = repo()
        res = ExecucaoPesquisa("Kabum", r).executar(ScraperFalso([prod("X", "0")]), "mouse")
        self.assertEqual(res["status"], "ERROR")
        r.persistir_pesquisa_resumo_e_catalogo.assert_not_called()

    def test_site_inativo(self):
        r = repo(ativo=False)
        res = ExecucaoPesquisa("Kabum", r).executar(ScraperFalso([prod("X", "5")]), "mouse")
        self.assertEqual(res["status"], "ERROR")
        self.assertIn("inativo", res["erro"])


if __name__ == "__main__":
    unittest.main()
