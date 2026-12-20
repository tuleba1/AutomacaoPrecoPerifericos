"""Correcoes da revisao: canonico na execucao, inferir_marca, bloqueio, filtros SQL da API."""

import sys
import unittest
from datetime import datetime
from pathlib import Path
from unittest.mock import Mock

from app.scrapers.base.execucao import ExecucaoPesquisa
from app.scrapers.base.produto_utils import inferir_marca
from api.services import consultas
from tests.test_execucao_generica import ScraperFalso, prod, repo

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))


class ExecucaoCanonicaTests(unittest.TestCase):
    def test_alias_grava_no_tipo_canonico(self):
        for alias, esperado in (("mouses", "mouse"), ("gpu", "placa-de-video"), ("fone", "headset")):
            r = repo()
            scraper = ScraperFalso([prod("X A", "10.00", url="https://www.kabum.com.br/p/1")])
            scraper.pesquisar_produto = Mock(wraps=scraper.pesquisar_produto)
            ExecucaoPesquisa("Kabum", r).executar(scraper, alias)
            r.obter_id_tipo_produto.assert_called_once_with(esperado)
            scraper.pesquisar_produto.assert_called_once_with(esperado)


class InferirMarcaTests(unittest.TestCase):
    def test_casos(self):
        casos = {
            "Cooler Master MM720": "Cooler Master",
            "Gabinete Cooler Master MasterBox": "Cooler Master",
            "Memória DDR5 Corsair Vengeance": "Corsair",
            "Mouse-Logitech G203": "Logitech",
            "Case Gamer X": "X",
            "Mouse Gamer sem Fio Logitech G305": "Logitech",
            "Processador AMD Ryzen 5": "AMD",
            "Placa-Mãe MSI B550": "MSI",
            "Teclado Mecânico Redragon": "Redragon",
            "Razer Viper": "Razer",
        }
        for nome, esperado in casos.items():
            self.assertEqual(inferir_marca(nome), esperado, nome)


class BloqueioTests(unittest.TestCase):
    def test_bloqueio_so_por_http_ou_cloudflare(self):
        import executar_todas_lojas as etl

        self.assertTrue(etl._bloqueio("etapa=paginacao | http=403 | x"))
        self.assertTrue(etl._bloqueio("Bloqueio Cloudflare persistente"))
        self.assertTrue(etl._bloqueio("Bloqueio detectado na pagina 1 (HTTP 503)"))
        self.assertFalse(etl._bloqueio("nenhum produto valido (extraidos=429, motivos={})"))
        self.assertFalse(etl._bloqueio(None))


class ConsultasSqlTests(unittest.TestCase):
    def _sessao(self):
        sessao = Mock()
        sessao.execute.return_value.mappings.return_value.all.return_value = []
        return sessao

    def test_validade_vai_no_where(self):
        s = self._sessao()
        consultas.listar_produtos(s, q=None, loja=None, categoria=None, ordem="nome", pagina=1, por_pagina=10)
        consulta, params = s.execute.call_args.args
        self.assertIn("data_pesquisa >= :desde", str(consulta))
        self.assertIsInstance(params["desde"], datetime)

        s = self._sessao()
        consultas.listar_produtos(s, q=None, loja=None, categoria=None, ordem="nome", incluir_antigos=True, pagina=1, por_pagina=10)
        self.assertNotIn("desde", s.execute.call_args.args[1])

    def test_menores_precos_filtra_validade(self):
        s = self._sessao()
        consultas.menores_precos(s, categoria=None, limite=5)
        self.assertIn("desde", s.execute.call_args.args[1])


if __name__ == "__main__":
    unittest.main()


class HistoricoTodasAsLojasTests(unittest.TestCase):
    def test_loja_antiga_continua_nas_series(self):
        from datetime import timedelta
        from unittest.mock import patch

        agora = datetime.now()

        def linha(site, nome_site, dias):
            return {
                "id_site": site, "nome_site": nome_site, "tipo_produto": "mouse",
                "nome_produto": "Mouse Logitech G203", "marca": "Logitech", "preco": 100,
                "preco_original": None, "disponivel": True, "url_produto": None,
                "data_pesquisa": agora - timedelta(days=dias),
            }

        recente, antiga = linha(1, "Kabum", 0), linha(2, "Pichau", 30)

        def falso(session, **kw):
            return [recente] if kw.get("desde") is not None else [recente, antiga]

        pares = []
        with patch.object(consultas, "buscar_precos_atuais", side_effect=falso), \
             patch.object(consultas, "historico_por_pares", side_effect=lambda s, p: pares.extend(p) or []):
            pid = consultas.agrupar([recente])[0]["id"]
            r = consultas.historico_por_id(Mock(), pid)
        self.assertEqual(r["nome"], "Mouse Logitech G203")
        self.assertEqual(sorted(i for i, _ in pares), [1, 2])


class TermosCandidatosTests(unittest.TestCase):
    def test_termos_casam_o_nome_cru_acentuado(self):
        nome = "Memória DDR4 Kingston Fury"
        termos = consultas._termos_candidatos(nome).split()
        self.assertTrue(termos)
        for t in termos:
            self.assertIn(t, nome.casefold())  # equivale ao ILIKE %t% no nome cru
        self.assertNotIn("memoria", termos)

    def test_sem_token_ascii_usa_tokens_crus(self):
        self.assertEqual(consultas._termos_candidatos("Ação"), "ação")

    def test_historico_com_nome_acentuado_e_loja_antiga(self):
        from datetime import timedelta
        from unittest.mock import patch

        agora = datetime.now()
        nome = "Memória DDR4 Kingston Fury"

        def linha(site, nome_site, dias):
            return {"id_site": site, "nome_site": nome_site, "tipo_produto": "memoria", "nome_produto": nome,
                    "marca": "Kingston", "preco": 100, "preco_original": None, "disponivel": True,
                    "url_produto": None, "data_pesquisa": agora - timedelta(days=dias)}

        recente, antiga = linha(1, "Kabum", 0), linha(2, "Pichau", 30)
        consultados = []

        def falso(session, **kw):
            if kw.get("q"):
                consultados.append(kw["q"])
                # simula o ILIKE no nome cru: todos os termos precisam estar no nome
                ok = all(t in nome.casefold() for t in kw["q"].split())
                return [recente, antiga] if ok else []
            return [recente] if kw.get("desde") is not None else [recente, antiga]

        pares = []
        with patch.object(consultas, "buscar_precos_atuais", side_effect=falso), \
             patch.object(consultas, "historico_por_pares", side_effect=lambda s, p: pares.extend(p) or []):
            pid = consultas.agrupar([recente])[0]["id"]
            consultas.historico_por_id(Mock(), pid)
        self.assertEqual(sorted(i for i, _ in pares), [1, 2])
        self.assertTrue(consultados)
