import os
import unittest
from datetime import datetime
from decimal import Decimal
from unittest.mock import Mock

import requests
from sqlalchemy import text

from app.scrapers.pichau.perifericos_execucao import PichauPerifericosExecucao
from app.scrapers.pichau.produto_utils import inferir_marca, parse_preco_brl, truncar_texto
from sqlalchemy.orm import sessionmaker

from database.connection import engine
from database.repositories.scraper_repository import ScraperRepository, SiteInfo


def fake_response(url: str = "https://www.pichau.com.br", status_code: int = 200):
    response = requests.Response()
    response.url = url
    response.status_code = status_code
    response._content = b"<html>ok</html>"
    return response


class ProdutoUtilsTests(unittest.TestCase):
    def test_parse_preco_brl(self):
        self.assertEqual(parse_preco_brl("R$ 1.299,90"), Decimal("1299.90"))
        self.assertEqual(parse_preco_brl("3x de R$ 89,90"), Decimal("89.90"))
        self.assertEqual(parse_preco_brl("R$ 189.99"), Decimal("189.99"))
        self.assertEqual(parse_preco_brl("R$ 9.99"), Decimal("9.99"))
        self.assertIsNone(parse_preco_brl("sem preco"))
        self.assertIsNone(parse_preco_brl("R$ 0,00"))

    def test_truncar_nome_e_marca(self):
        nome = "A" * 300
        marca = "B" * 150
        self.assertEqual(len(truncar_texto(nome, 255)), 255)
        self.assertEqual(len(truncar_texto(marca, 100)), 100)

    def test_inferir_marca(self):
        self.assertEqual(inferir_marca("Mouse Gamer Logitech G203"), "Logitech")
        self.assertEqual(inferir_marca("Headset HyperX Cloud"), "HyperX")


class SiteAtivoInativoTests(unittest.TestCase):
    def _scraper_mock(self):
        scraper = Mock()
        scraper.url = "https://www.pichau.com.br"
        scraper.acessar_pagina.return_value = fake_response()
        scraper.pesquisar_produto.return_value = fake_response()
        scraper.extrair_produtos.return_value = ([], 0)
        scraper.obter_html_paginas.return_value = ["<html></html>"]
        return scraper

    def test_site_inativo_nao_persiste_produtos(self):
        repo = Mock()
        repo.obter_site_por_nome.return_value = SiteInfo(1, "Pichau", False)
        repo.obter_id_tipo_produto.return_value = 1
        repo.valores_status_execucao.return_value = {"sucesso", "falha", "parcial"}

        fluxo = PichauPerifericosExecucao(repository=repo)
        resultado = fluxo.executar(self._scraper_mock(), "mouse")

        self.assertEqual(resultado["status"], "ERROR")
        repo.persistir_pesquisa_e_resumo.assert_not_called()
        repo.registrar_execucao.assert_called_once()


@unittest.skipUnless(
    os.getenv("RUN_DB_INTEGRATION") == "1",
    "Defina RUN_DB_INTEGRATION=1 para executar testes de integracao com PostgreSQL.",
)
class PichauExecucaoIntegracaoTests(unittest.TestCase):
    """Roda tudo dentro de uma transacao externa com ROLLBACK no tearDown.

    As sessoes do repositorio usam SAVEPOINT (join_transaction_mode="create_savepoint"),
    entao seus commit()/rollback() nunca confirmam nada no banco: os DELETEs/UPDATEs do
    teste e os dados inseridos somem no rollback e os dados reais do DEV ficam intactos.
    """

    def setUp(self):
        self.conn = engine.connect()
        self.outer = self.conn.begin()
        self.session_factory = sessionmaker(
            bind=self.conn, autoflush=False, join_transaction_mode="create_savepoint"
        )
        self.repo = ScraperRepository(session_factory=self.session_factory)

        site = self.repo.obter_site_por_nome("Pichau")
        tipo_id = self.repo.obter_id_tipo_produto("mouse")
        if site is None or tipo_id is None:
            self.outer.rollback()
            self.conn.close()
            raise RuntimeError("Necessario existir site 'Pichau' e tipo_produto='mouse' no DEV.")
        self.site_id = site.id_site
        self.tipo_id = tipo_id

        # Limpeza visivel apenas dentro da transacao (sera desfeita no rollback).
        with self.session_factory() as session:
            for tabela in ("pesquisa_preco", "execucao_scraper", "resumo_pesquisa"):
                session.execute(
                    text(f"DELETE FROM public.{tabela} WHERE id_site=:id_site AND id_tipo_produto=:id_tipo"),  # noqa: S608
                    {"id_site": self.site_id, "id_tipo": self.tipo_id},
                )
            session.execute(
                text("UPDATE public.sites SET ativo=TRUE WHERE id_site=:id_site"),
                {"id_site": self.site_id},
            )
            session.execute(
                text(
                    """
                    DELETE FROM public.produtos_catalogo
                    WHERE id_tipo_produto=:id_tipo
                      AND nome_padrao IN ('Mouse Gamer Logitech G203', 'Mouse Gamer Razer Cobra')
                    """
                ),
                {"id_tipo": self.tipo_id},
            )
            session.commit()  # apenas libera o SAVEPOINT

    def tearDown(self):
        # ROLLBACK da transacao externa: nada do que o teste fez persiste (inclui ativo/execucoes).
        self.outer.rollback()
        self.conn.close()

    def _scraper_mock(self, itens=None):
        itens = itens or []
        scraper = Mock()
        scraper.url = "https://www.pichau.com.br"
        scraper.acessar_pagina.return_value = fake_response()
        scraper.pesquisar_produto.return_value = fake_response()
        scraper.extrair_produtos.return_value = (itens, 0)
        scraper.obter_html_paginas.return_value = ["<html></html>"]
        return scraper

    def _buscar_ultima_execucao(self):
        with self.session_factory() as session:
            return session.execute(
                text(
                    """
                    SELECT status, itens_coletados, mensagem_erro, finalizado_em
                    FROM public.execucao_scraper
                    WHERE id_site=:id_site AND id_tipo_produto=:id_tipo
                    ORDER BY id DESC
                    LIMIT 1
                    """
                ),
                {"id_site": self.site_id, "id_tipo": self.tipo_id},
            ).mappings().first()

    def test_site_ativo_persiste_e_registra_sucesso(self):
        itens = [
            Mock(nome_produto="Mouse Gamer Logitech G203", marca="Logitech", preco=Decimal("129.90")),
            Mock(nome_produto="Mouse Gamer Razer Cobra", marca="Razer", preco=Decimal("259.90")),
        ]
        fluxo = PichauPerifericosExecucao(repository=self.repo)

        resultado = fluxo.executar(self._scraper_mock(itens), "mouse")

        self.assertEqual(resultado["status"], "OK")
        self.assertEqual(resultado["itens_coletados"], 2)

        with self.session_factory() as session:
            count = session.execute(
                text(
                    "SELECT COUNT(*) FROM public.pesquisa_preco WHERE id_site=:id_site AND id_tipo_produto=:id_tipo"
                ),
                {"id_site": self.site_id, "id_tipo": self.tipo_id},
            ).scalar_one()
            resumo = session.execute(
                text(
                    "SELECT quantidade_pesquisada FROM public.resumo_pesquisa WHERE id_site=:id_site AND id_tipo_produto=:id_tipo"
                ),
                {"id_site": self.site_id, "id_tipo": self.tipo_id},
            ).scalar_one()
            catalogo_count = session.execute(
                text(
                    """
                    SELECT COUNT(*)
                    FROM public.produtos_catalogo pc
                    JOIN public.marcas m ON m.id_marca = pc.id_marca
                    WHERE pc.id_tipo_produto=:id_tipo
                      AND (pc.nome_padrao, m.nome_marca) IN (
                        ('Mouse Gamer Logitech G203', 'Logitech'),
                        ('Mouse Gamer Razer Cobra', 'Razer')
                      )
                    """
                ),
                {"id_tipo": self.tipo_id},
            ).scalar_one()

        execucao = self._buscar_ultima_execucao()
        self.assertEqual(count, 2)
        self.assertEqual(resumo, 2)
        self.assertEqual(catalogo_count, 2)
        self.assertEqual(execucao["status"], "sucesso")
        self.assertEqual(execucao["itens_coletados"], 2)
        self.assertIsNone(execucao["mensagem_erro"])
        self.assertIsInstance(execucao["finalizado_em"], datetime)

    def test_site_inativo_nao_insere_produtos(self):
        with self.session_factory() as session:
            session.execute(
                text("UPDATE public.sites SET ativo=FALSE WHERE id_site=:id_site"),
                {"id_site": self.site_id},
            )
            session.commit()

        fluxo = PichauPerifericosExecucao(repository=self.repo)
        resultado = fluxo.executar(self._scraper_mock([]), "mouse")

        self.assertEqual(resultado["status"], "ERROR")
        with self.session_factory() as session:
            count = session.execute(
                text(
                    "SELECT COUNT(*) FROM public.pesquisa_preco WHERE id_site=:id_site AND id_tipo_produto=:id_tipo"
                ),
                {"id_site": self.site_id, "id_tipo": self.tipo_id},
            ).scalar_one()

        execucao = self._buscar_ultima_execucao()
        self.assertEqual(count, 0)
        self.assertEqual(execucao["status"], "falha")
        self.assertIn("inativo", execucao["mensagem_erro"])

    def test_falha_no_insert_nao_deixa_registro_parcial(self):
        class RepoFalhaInsert(ScraperRepository):
            def persistir_pesquisa_resumo_e_catalogo(self, **kwargs):
                with self._session_factory() as session:
                    try:
                        self._executar_insert_lote(session, kwargs["itens"])
                        raise RuntimeError("falha simulada no insert")
                    except Exception:
                        session.rollback()
                        raise

        repo_falha = RepoFalhaInsert(session_factory=self.session_factory)
        itens = [
            Mock(nome_produto="Mouse Gamer Logitech G203", marca="Logitech", preco=Decimal("129.90")),
        ]
        fluxo = PichauPerifericosExecucao(repository=repo_falha)
        resultado = fluxo.executar(self._scraper_mock(itens), "mouse")

        self.assertEqual(resultado["status"], "ERROR")

        with self.session_factory() as session:
            count = session.execute(
                text(
                    "SELECT COUNT(*) FROM public.pesquisa_preco WHERE id_site=:id_site AND id_tipo_produto=:id_tipo"
                ),
                {"id_site": self.site_id, "id_tipo": self.tipo_id},
            ).scalar_one()
        execucao = self._buscar_ultima_execucao()

        self.assertEqual(count, 0)
        self.assertEqual(execucao["status"], "falha")
        self.assertIn("insert", execucao["mensagem_erro"])


if __name__ == "__main__":
    unittest.main()

