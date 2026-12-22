"""tools/preparar_banco.py e scripts de preparacao: --simular nao escreve; PROD exige confirmacao."""

import contextlib
import io
import os
import re
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

RAIZ = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RAIZ / "tools"))

import _dev_guard  # noqa: E402
import inserir_sites_dev  # noqa: E402
import inserir_tipos_produto_dev  # noqa: E402
import migrar_historico_precos_dev  # noqa: E402
import migrar_tipos_produto_categoria_dev  # noqa: E402
import preparar_banco  # noqa: E402

SCRIPTS = (preparar_banco, inserir_sites_dev, inserir_tipos_produto_dev, migrar_historico_precos_dev, migrar_tipos_produto_categoria_dev)
PROD_ENV = {"APP_ENV": "prod", "APP_CONTEXTO": "docker", "PROD_DB_NAME": "pcprice_prod"}


def engine_de(banco):
    return SimpleNamespace(url=SimpleNamespace(database=banco, host="db"))


def rodar(modulo, argv):
    saida = io.StringIO()
    with contextlib.redirect_stdout(saida):
        codigo = modulo.main(argv)
    return codigo, saida.getvalue()


class SimularTests(unittest.TestCase):
    def test_simular_nunca_abre_sessao(self):
        for modulo in SCRIPTS:
            with self.subTest(modulo.__name__), \
                 patch.dict(os.environ, {"APP_ENV": "dev"}), \
                 patch.object(_dev_guard, "engine", engine_de("pcprice_Dev")), \
                 patch("database.connection.SessionLocal") as sessao:
                codigo, saida = rodar(modulo, ["--simular"])
            self.assertEqual(codigo, 0)
            sessao.assert_not_called()
            self.assertIn("SIMULACAO", saida)

    def test_preparar_simular_lista_etapas_sem_sessao(self):
        linhas = preparar_banco.preparar(None, simular=True)
        texto = "\n".join(linhas)
        for parte in ("baseline.sql", "v_preco_atual", "Pichau", "Kabum", "Terabyte", "mouse", "verificacao"):
            self.assertIn(parte, texto)

    def test_simular_em_prod_nao_exige_confirmacao_e_nao_escreve(self):
        with patch.dict(os.environ, PROD_ENV), patch.object(_dev_guard, "engine", engine_de("pcprice_prod")), \
             patch("database.connection.SessionLocal") as sessao:
            codigo, saida = rodar(preparar_banco, ["--simular"])
        self.assertEqual(codigo, 0)
        sessao.assert_not_called()
        self.assertIn("PROD", saida)


class ConfirmacaoTests(unittest.TestCase):
    def test_prod_sem_confirmacao_aborta_antes_de_abrir_sessao(self):
        for modulo in SCRIPTS:
            with self.subTest(modulo.__name__), patch.dict(os.environ, PROD_ENV), \
                 patch.object(_dev_guard, "engine", engine_de("pcprice_prod")), \
                 patch("database.connection.SessionLocal") as sessao, \
                 contextlib.redirect_stdout(io.StringIO()):
                with self.assertRaises(SystemExit):
                    modulo.main([])
                with self.assertRaises(SystemExit):
                    modulo.main(["--confirmar-banco", "errado"])
            sessao.assert_not_called()

    def test_prod_com_confirmacao_aplica_e_comita(self):
        sessao = MagicMock()
        sessao.__enter__.return_value = sessao
        with patch.dict(os.environ, PROD_ENV), patch.object(_dev_guard, "engine", engine_de("pcprice_prod")), \
             patch("database.connection.SessionLocal", return_value=sessao), \
             patch.object(preparar_banco, "preparar", return_value=["ok"]) as prep:
            codigo, saida = rodar(preparar_banco, ["--confirmar-banco", "pcprice_prod"])
        self.assertEqual(codigo, 0)
        prep.assert_called_once_with(sessao, False)
        sessao.commit.assert_called_once()

    def test_falha_na_preparacao_faz_rollback_sem_commit(self):
        sessao = MagicMock()
        sessao.__enter__.return_value = sessao
        with patch.dict(os.environ, {"APP_ENV": "dev"}), patch.object(_dev_guard, "engine", engine_de("pcprice_Dev")), \
             patch("database.connection.SessionLocal", return_value=sessao), \
             patch.object(preparar_banco, "preparar", side_effect=RuntimeError("x")):
            with self.assertRaises(RuntimeError), contextlib.redirect_stdout(io.StringIO()):
                preparar_banco.main([])
        sessao.rollback.assert_called_once()
        sessao.commit.assert_not_called()

    def test_dev_scripts_recusam_banco_errado(self):
        with patch.dict(os.environ, {"APP_ENV": "dev"}), patch.object(_dev_guard, "engine", engine_de("pcprice_prod")):
            for modulo in SCRIPTS:
                with self.subTest(modulo.__name__), self.assertRaises(SystemExit):
                    modulo.main(["--simular"])


class PrepararTests(unittest.TestCase):
    def test_ordem_das_etapas_e_verificacao(self):
        ordem = []
        sessao = MagicMock()
        with patch.object(preparar_banco, "_aplicar_baseline", side_effect=lambda s: ordem.append("baseline") or "b"), \
             patch.object(migrar_historico_precos_dev, "aplicar", side_effect=lambda s: ordem.append("historico") or (1, 2)), \
             patch.object(inserir_sites_dev, "aplicar", side_effect=lambda s: ordem.append("sites") or []), \
             patch.object(migrar_tipos_produto_categoria_dev, "aplicar", side_effect=lambda s: ordem.append("migrar_tipos") or {"atualizados": 0, "desativados": 0}), \
             patch.object(inserir_tipos_produto_dev, "aplicar", side_effect=lambda s: ordem.append("tipos") or (0, 1)), \
             patch.object(preparar_banco, "verificar", side_effect=lambda s: ordem.append("verificar") or []):
            preparar_banco.preparar(sessao, simular=False)
        self.assertEqual(ordem, ["baseline", "historico", "sites", "migrar_tipos", "tipos", "verificar"])
        sessao.commit.assert_not_called()  # commit e do chamador (transacao unica)

    def test_verificar_falha_se_relacao_ausente(self):
        sessao = MagicMock()
        sessao.execute.return_value.scalar.return_value = None
        with self.assertRaises(preparar_banco.VerificacaoFalhou):
            preparar_banco.verificar(sessao)


class BaselineTests(unittest.TestCase):
    sql = (RAIZ / "database" / "schema" / "baseline.sql").read_text(encoding="utf-8")

    def test_tabelas_base_idempotentes_e_sem_dados(self):
        for tabela in preparar_banco.TABELAS_BASE:
            self.assertRegex(self.sql, rf"CREATE TABLE IF NOT EXISTS public\.{tabela}\b")
        sem_comentarios = re.sub(r"--.*", "", self.sql)
        self.assertNotRegex(sem_comentarios, r"(?i)\bINSERT\b|\bCOPY\b|\bOWNER\b|\bGRANT\b|\bDROP\b|\bTRUNCATE\b|\bDELETE\b")
        indices = re.findall(r"(?i)CREATE\s+(?:UNIQUE\s+)?INDEX\s+(.*?)\s+ON\b", sem_comentarios)
        self.assertTrue(indices)
        for criacao in indices:
            self.assertTrue(criacao.upper().startswith("IF NOT EXISTS"), criacao)

    def test_sem_marcadores_incompativeis_com_exec_driver_sql(self):
        self.assertNotIn("%", self.sql)

    def test_tem_colunas_exigidas_pelo_codigo(self):
        for coluna in ("categoria_template", "url_produto", "disponivel", "preco_original", "status_execucao"):
            self.assertIn(coluna, self.sql)

    def test_aplicar_baseline_usa_exec_driver_sql(self):
        sessao = MagicMock()
        preparar_banco._aplicar_baseline(sessao)
        sessao.connection.return_value.exec_driver_sql.assert_called_once_with(self.sql)


if __name__ == "__main__":
    unittest.main()
