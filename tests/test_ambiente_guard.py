"""config/ambiente.py e tools/guarda_ambiente.py: separacao DEV/PROD (sem banco)."""

import os
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))

import guarda_ambiente  # noqa: E402
from config.ambiente import AmbienteInvalido, ambiente_atual, descrever_alvo, validar_alvo  # noqa: E402


def engine_de(banco, host="db.interno"):
    return SimpleNamespace(url=SimpleNamespace(database=banco, host=host))


PROD_ENV = {"APP_ENV": "prod", "APP_CONTEXTO": "docker", "PROD_DB_NAME": "pcprice_prod", "PROD_DB_HOST": "db.interno"}


class AmbienteTests(unittest.TestCase):
    def test_ambiente_atual(self):
        self.assertEqual(ambiente_atual({}), "dev")
        self.assertEqual(ambiente_atual({"APP_ENV": " PROD "}), "prod")
        self.assertEqual(ambiente_atual({"APP_ENV": ""}), "dev")
        self.assertEqual(ambiente_atual({"APP_ENV": "   "}), "dev")
        with self.assertRaises(AmbienteInvalido):
            ambiente_atual({"APP_ENV": "staging"})

    def test_dev_so_aceita_pcprice_dev_case_insensitive(self):
        validar_alvo("dev", "pcprice_Dev", "localhost", {})
        validar_alvo("dev", "PCPRICE_DEV", "x", {})
        for banco in ("pcprice_prod", "postgres", "", None):
            with self.subTest(banco), self.assertRaises(AmbienteInvalido):
                validar_alvo("dev", banco, "x", {})

    def test_prod_exige_pin_e_recusa_dev(self):
        validar_alvo("prod", "pcprice_prod", "db.interno", PROD_ENV)
        validar_alvo("prod", "PcPrice_Prod", "DB.INTERNO", PROD_ENV)
        casos = [
            ("pcprice_Dev", "db.interno", PROD_ENV),  # banco de dev em prod
            ("pcprice_prod", "db.interno", {"APP_ENV": "prod"}),  # sem PROD_DB_NAME
            ("outro", "db.interno", PROD_ENV),  # difere do pin
            ("pcprice_prod", "outro-host", PROD_ENV),  # host difere
            ("", "db.interno", PROD_ENV),
        ]
        for banco, host, env in casos:
            with self.subTest(banco=banco, host=host), self.assertRaises(AmbienteInvalido):
                validar_alvo("prod", banco, host, env)

    def test_prod_sem_host_pin_nao_valida_host(self):
        env = {"PROD_DB_NAME": "pcprice_prod"}
        validar_alvo("prod", "pcprice_prod", "qualquer", env)

    def test_descrever_alvo_nao_vaza_senha(self):
        texto = descrever_alvo("pcprice_prod", "db", {"APP_ENV": "prod", "DB_PASSWORD": "segredo123"})
        self.assertIn("pcprice_prod", texto)
        self.assertNotIn("segredo123", texto)


class GuardColetaTests(unittest.TestCase):
    def test_dev_usa_exigir_banco_dev(self):
        with patch.dict(os.environ, {"APP_ENV": "dev"}), patch.object(guarda_ambiente, "engine", engine_de("pcprice_Dev")):
            self.assertEqual(guarda_ambiente.exigir_alvo_coleta(), "pcprice_Dev")

    def test_dev_chama_o_guard_patchavel(self):
        with patch.dict(os.environ, {"APP_ENV": "dev"}), patch("guarda_ambiente.exigir_banco_dev", return_value="x") as g:
            self.assertEqual(guarda_ambiente.exigir_alvo_coleta(), "x")
        g.assert_called_once()

    def test_dev_aborta_em_banco_de_prod(self):
        with patch.dict(os.environ, {"APP_ENV": "dev"}), patch.object(guarda_ambiente, "engine", engine_de("pcprice_prod")):
            with self.assertRaises(SystemExit) as cm:
                guarda_ambiente.exigir_alvo_coleta()
        self.assertIn("ABORTADO", str(cm.exception))

    def test_prod_ok_e_aborta(self):
        with patch.dict(os.environ, PROD_ENV), patch.object(guarda_ambiente, "engine", engine_de("pcprice_prod")):
            self.assertEqual(guarda_ambiente.exigir_alvo_coleta(), "pcprice_prod")
        with patch.dict(os.environ, PROD_ENV), patch.object(guarda_ambiente, "engine", engine_de("pcprice_Dev")):
            with self.assertRaises(SystemExit):
                guarda_ambiente.exigir_alvo_coleta()

    def test_prod_nao_chama_exigir_banco_dev(self):
        with patch.dict(os.environ, PROD_ENV), patch.object(guarda_ambiente, "engine", engine_de("pcprice_prod")), \
             patch("guarda_ambiente.exigir_banco_dev") as g:
            guarda_ambiente.exigir_alvo_coleta()
        g.assert_not_called()

    def test_app_env_invalido_aborta(self):
        with patch.dict(os.environ, {"APP_ENV": "xyz"}):
            with self.assertRaises(SystemExit):
                guarda_ambiente.exigir_alvo_coleta()


class GuardPreparacaoTests(unittest.TestCase):
    def test_dev_nao_exige_confirmacao(self):
        with patch.dict(os.environ, {"APP_ENV": "dev"}), patch.object(guarda_ambiente, "engine", engine_de("pcprice_Dev")):
            self.assertEqual(guarda_ambiente.exigir_alvo_preparacao(None), ("pcprice_Dev", False))

    def test_dev_recusa_outro_banco_mesmo_com_confirmacao(self):
        with patch.dict(os.environ, {"APP_ENV": "dev"}), patch.object(guarda_ambiente, "engine", engine_de("pcprice_prod")):
            with self.assertRaises(SystemExit):
                guarda_ambiente.exigir_alvo_preparacao("pcprice_prod")

    def test_prod_exige_confirmacao_exata(self):
        with patch.dict(os.environ, PROD_ENV), patch.object(guarda_ambiente, "engine", engine_de("pcprice_prod")):
            for ruim in (None, "", "PCPRICE_PROD", "pcprice_prod ", "outro"):
                with self.subTest(ruim), self.assertRaises(SystemExit) as cm:
                    guarda_ambiente.exigir_alvo_preparacao(ruim)
                self.assertIn("--confirmar-banco", str(cm.exception))
            self.assertEqual(guarda_ambiente.exigir_alvo_preparacao("pcprice_prod"), ("pcprice_prod", True))

    def test_prod_simular_dispensa_confirmacao(self):
        with patch.dict(os.environ, PROD_ENV), patch.object(guarda_ambiente, "engine", engine_de("pcprice_prod")):
            self.assertEqual(guarda_ambiente.exigir_alvo_preparacao(None, simular=True), ("pcprice_prod", True))

    def test_prod_recusa_banco_dev_e_pin_ausente(self):
        with patch.dict(os.environ, PROD_ENV), patch.object(guarda_ambiente, "engine", engine_de("pcprice_Dev")):
            with self.assertRaises(SystemExit):
                guarda_ambiente.exigir_alvo_preparacao("pcprice_Dev")
        with patch.dict(os.environ, {"APP_ENV": "prod"}, clear=False), patch.object(guarda_ambiente, "engine", engine_de("pcprice_prod")):
            os.environ.pop("PROD_DB_NAME", None)
            with self.assertRaises(SystemExit):
                guarda_ambiente.exigir_alvo_preparacao("pcprice_prod")


if __name__ == "__main__":
    unittest.main()
