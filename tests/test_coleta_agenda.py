"""coletor/agenda.py: parse, clamp de fim de mes, proximo disparo e DST (puro, sem rede/banco)."""

import unittest
from datetime import datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo

from coletor.agenda import (
    ULTIMO,
    Agenda,
    AgendaInvalida,
    atraso_dentro_da_tolerancia,
    carregar_agenda,
    dia_efetivo,
    parse_dias,
    parse_horarios,
    proximo_disparo,
    proximos_disparos,
)

SP = ZoneInfo("America/Sao_Paulo")
NY = ZoneInfo("America/New_York")


def agenda(dias, horarios, tz=SP, tolerancia=15):
    return Agenda(tuple(parse_dias(dias)), tuple(parse_horarios(horarios)), tz, tolerancia)


def em(tz, *args):
    return datetime(*args, tzinfo=tz)


class ParseDiasTests(unittest.TestCase):
    def test_validos_ordenam_deduplicam_e_aceitam_espacos(self):
        self.assertEqual(parse_dias(" 20, 1 ,10,10"), [1, 10, 20])
        self.assertEqual(parse_dias("31,ultimo,1"), [1, 31, ULTIMO])
        self.assertEqual(parse_dias("ULTIMO"), [ULTIMO])
        self.assertEqual(parse_dias("01"), [1])

    def test_invalidos(self):
        for texto in ("", "   ", None, "0", "32", "-1", "a", "1,,2", "1.5", "1,", "+3", "٣"):
            with self.subTest(texto=texto), self.assertRaises(AgendaInvalida) as cm:
                parse_dias(texto)
            self.assertIn("COLETA_DIAS", str(cm.exception))

    def test_mensagem_cita_valor(self):
        with self.assertRaises(AgendaInvalida) as cm:
            parse_dias("1,40")
        self.assertIn("40", str(cm.exception))


class ParseHorariosTests(unittest.TestCase):
    def test_validos(self):
        self.assertEqual(parse_horarios("18:00, 6:05,06:05"), [time(6, 5), time(18, 0)])
        self.assertEqual(parse_horarios("00:00,23:59"), [time(0, 0), time(23, 59)])

    def test_invalidos(self):
        for texto in ("24:00", "06:60", "6", "06:00:30", "", None, "06:00,", "ab:cd", "-1:00"):
            with self.subTest(texto=texto), self.assertRaises(AgendaInvalida) as cm:
                parse_horarios(texto)
            self.assertIn("COLETA_HORARIOS", str(cm.exception))


class CarregarAgendaTests(unittest.TestCase):
    BASE = {"COLETA_DIAS": "1,15", "COLETA_HORARIOS": "06:00"}

    def test_padroes(self):
        ag = carregar_agenda(self.BASE)
        self.assertEqual(ag.tz, SP)
        self.assertEqual(ag.tolerancia_min, 15)
        self.assertEqual(ag.dias, (1, 15))

    def test_obrigatorias(self):
        env = {k: v for k, v in self.BASE.items() if k != "COLETA_HORARIOS"}
        with self.assertRaises(AgendaInvalida) as cm:
            carregar_agenda(env)
        self.assertIn("COLETA_HORARIOS", str(cm.exception))
        with self.assertRaises(AgendaInvalida) as cm:
            carregar_agenda({**env, "HORA": ""})
        self.assertIn("COLETA_HORARIOS", str(cm.exception))

    def test_dias_ausente_significa_todos_os_dias(self):
        env = {k: v for k, v in self.BASE.items() if k != "COLETA_DIAS"}
        self.assertEqual(carregar_agenda(env).dias, ())

    def test_tz_invalido_e_valido(self):
        with self.assertRaises(AgendaInvalida) as cm:
            carregar_agenda({**self.BASE, "COLETA_TZ": "Marte/Olympus"})
        self.assertIn("COLETA_TZ", str(cm.exception))
        self.assertEqual(carregar_agenda({**self.BASE, "COLETA_TZ": "UTC"}).tz, ZoneInfo("UTC"))

    def test_tolerancia(self):
        self.assertEqual(carregar_agenda({**self.BASE, "COLETA_TOLERANCIA_MIN": "30"}).tolerancia_min, 30)
        self.assertEqual(carregar_agenda({**self.BASE, "COLETA_TOLERANCIA_MIN": ""}).tolerancia_min, 15)
        for ruim in ("abc", "-5", "1.5"):
            with self.subTest(ruim), self.assertRaises(AgendaInvalida):
                carregar_agenda({**self.BASE, "COLETA_TOLERANCIA_MIN": ruim})


class DiaEfetivoTests(unittest.TestCase):
    def test_clamp(self):
        self.assertEqual(dia_efetivo(2027, 2, 31), 28)
        self.assertEqual(dia_efetivo(2028, 2, 31), 29)  # bissexto
        self.assertEqual(dia_efetivo(2026, 4, 31), 30)
        self.assertEqual(dia_efetivo(2026, 4, 15), 15)
        self.assertEqual(dia_efetivo(2026, 12, ULTIMO), 31)
        self.assertEqual(dia_efetivo(2027, 2, ULTIMO), 28)


class ProximoDisparoTests(unittest.TestCase):
    def test_mesmo_dia_mais_tarde_e_proximo_horario(self):
        ag = agenda("10,20", "06:00,18:00")
        self.assertEqual(proximo_disparo(ag, em(SP, 2026, 5, 10, 5, 0)), em(SP, 2026, 5, 10, 6, 0))
        self.assertEqual(proximo_disparo(ag, em(SP, 2026, 5, 10, 7, 0)), em(SP, 2026, 5, 10, 18, 0))
        self.assertEqual(proximo_disparo(ag, em(SP, 2026, 5, 10, 19, 0)), em(SP, 2026, 5, 20, 6, 0))

    def test_estritamente_posterior(self):
        ag = agenda("10", "06:00")
        self.assertEqual(proximo_disparo(ag, em(SP, 2026, 5, 10, 6, 0)), em(SP, 2026, 6, 10, 6, 0))
        self.assertEqual(proximo_disparo(ag, em(SP, 2026, 5, 10, 5, 59, )), em(SP, 2026, 5, 10, 6, 0))

    def test_virada_de_mes_e_ano(self):
        ag = agenda("1", "06:00")
        self.assertEqual(proximo_disparo(ag, em(SP, 2026, 12, 20, 12, 0)), em(SP, 2027, 1, 1, 6, 0))

    def test_dia_31_em_fevereiro_vira_ultimo_dia_uma_vez(self):
        ag = agenda("31", "06:00")
        agora = em(SP, 2027, 2, 1, 0, 0)
        self.assertEqual(proximo_disparo(ag, agora), em(SP, 2027, 2, 28, 6, 0))
        self.assertEqual(proximo_disparo(ag, em(SP, 2027, 2, 28, 6, 0)), em(SP, 2027, 3, 31, 6, 0))
        self.assertEqual(proximo_disparo(agenda("31", "06:00"), em(SP, 2028, 2, 1)), em(SP, 2028, 2, 29, 6, 0))

    def test_dedup_apos_clamp(self):
        ag = agenda("28,29,30,31,ultimo", "06:00")
        disparos = proximos_disparos(ag, em(SP, 2027, 2, 1), 3)
        self.assertEqual(disparos, [em(SP, 2027, 2, 28, 6, 0), em(SP, 2027, 3, 28, 6, 0), em(SP, 2027, 3, 29, 6, 0)])

    def test_ultimo(self):
        ag = agenda("ultimo", "23:30")
        self.assertEqual(proximo_disparo(ag, em(SP, 2026, 4, 1)), em(SP, 2026, 4, 30, 23, 30))

    def test_sequencia_cresce_estritamente(self):
        ag = agenda("1,15,31", "06:00,18:00")
        disparos = proximos_disparos(ag, em(SP, 2026, 1, 1), 40)
        self.assertEqual(len(disparos), 40)
        self.assertTrue(all(a < b for a, b in zip(disparos, disparos[1:])))

    def test_agora_em_outro_fuso_e_convertido(self):
        ag = agenda("10", "06:00")
        agora_utc = datetime(2026, 5, 10, 8, 0, tzinfo=timezone.utc)  # 05:00 em SP
        self.assertEqual(proximo_disparo(ag, agora_utc), em(SP, 2026, 5, 10, 6, 0))
        self.assertEqual(proximo_disparo(ag, agora_utc).tzinfo, SP)

    def test_agora_sem_fuso_e_erro(self):
        with self.assertRaises(ValueError):
            proximo_disparo(agenda("1", "06:00"), datetime(2026, 1, 1))

    def test_dst_hora_inexistente_avanca_sem_excecao_nem_duplicata(self):
        # New York: 2026-03-08 02:30 nao existe (02:00 -> 03:00)
        ag = agenda("8", "02:30", tz=NY)
        disparos = proximos_disparos(ag, em(NY, 2026, 3, 1), 2)
        primeiro = disparos[0]
        self.assertEqual((primeiro.year, primeiro.month, primeiro.day), (2026, 3, 8))
        self.assertEqual(primeiro.hour, 3)
        self.assertEqual(primeiro.utcoffset(), timedelta(hours=-4))
        self.assertEqual(len({d.astimezone(timezone.utc) for d in disparos}), 2)

    def test_dst_hora_repetida_dispara_uma_vez(self):
        # New York: 2026-11-01 01:30 ocorre duas vezes
        ag = agenda("1", "01:30", tz=NY)
        disparos = proximos_disparos(ag, em(NY, 2026, 10, 31), 3)
        em_nov = [d for d in disparos if (d.year, d.month) == (2026, 11)]
        self.assertEqual(len(em_nov), 1)
        self.assertEqual(em_nov[0].utcoffset(), timedelta(hours=-4))  # primeira ocorrencia
        self.assertEqual(disparos[1].month, 12)


class ToleranciaTests(unittest.TestCase):
    def test_limites(self):
        ag = agenda("1", "06:00", tolerancia=15)
        previsto = em(SP, 2026, 1, 1, 6, 0)
        self.assertTrue(atraso_dentro_da_tolerancia(ag, previsto, previsto + timedelta(minutes=15)))
        self.assertFalse(atraso_dentro_da_tolerancia(ag, previsto, previsto + timedelta(minutes=15, seconds=1)))


if __name__ == "__main__":
    unittest.main()
