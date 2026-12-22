"""coletor/lock.py: advisory lock com engine falso (sem banco)."""

import unittest
from unittest.mock import MagicMock

from coletor.lock import CHAVE_PADRAO, LockAdvisoryPostgres


def engine_falso(obtido=True):
    conn = MagicMock()
    conn.execute.return_value.scalar.return_value = obtido
    engine = MagicMock()
    engine.connect.return_value = conn
    return engine, conn


class LockAdvisoryTests(unittest.TestCase):
    def test_adquirir_mantem_conexao_aberta_ate_liberar(self):
        engine, conn = engine_falso(True)
        lock = LockAdvisoryPostgres(engine)
        self.assertTrue(lock.adquirir())
        conn.close.assert_not_called()
        self.assertEqual(str(conn.execute.call_args_list[0].args[0]), "SELECT pg_try_advisory_lock(:k)")
        self.assertEqual(conn.execute.call_args_list[0].args[1], {"k": CHAVE_PADRAO})
        lock.liberar()
        self.assertIn("pg_advisory_unlock", str(conn.execute.call_args_list[-1].args[0]))
        conn.close.assert_called_once()

    def test_ocupado_fecha_conexao_e_retorna_false(self):
        engine, conn = engine_falso(False)
        lock = LockAdvisoryPostgres(engine)
        self.assertFalse(lock.adquirir())
        conn.close.assert_called_once()
        lock.liberar()  # sem efeito
        conn.close.assert_called_once()

    def test_liberar_sem_adquirir_e_noop(self):
        engine, conn = engine_falso()
        LockAdvisoryPostgres(engine).liberar()
        engine.connect.assert_not_called()

    def test_erro_ao_liberar_ainda_fecha_conexao(self):
        engine, conn = engine_falso(True)
        lock = LockAdvisoryPostgres(engine)
        lock.adquirir()
        conn.execute.side_effect = RuntimeError("conexao caiu")
        lock.liberar()
        conn.close.assert_called_once()

    def test_erro_ao_adquirir_fecha_conexao_e_propaga(self):
        engine, conn = engine_falso()
        conn.execute.side_effect = RuntimeError("sem banco")
        with self.assertRaises(RuntimeError):
            LockAdvisoryPostgres(engine).adquirir()
        conn.close.assert_called_once()

    def test_adquirir_duas_vezes_nao_abre_nova_conexao(self):
        engine, _ = engine_falso(True)
        lock = LockAdvisoryPostgres(engine)
        lock.adquirir()
        lock.adquirir()
        self.assertEqual(engine.connect.call_count, 1)


if __name__ == "__main__":
    unittest.main()
