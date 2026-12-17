"""Reparto UEFA/NBA en noches europeas dentro del mismo tope.

La tanda UEFA principal empieza 20:00 hora canaria y el escaneo
de noche (21:15) ya no la caza. La fase uefa (~19:15) reserva
huecos del tope de noche y la fase noche gasta el resto
descontado: el total nunca supera el tope de un único escaneo.
"""
import sqlite3
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path

from bot.oddspapi import OddsPapiBudget
from bot.oddspapi_scan import OddsPapiScanner, uefa_reserve_slots
from tests.test_oddspapi_scan import FakeClient, FakePropContext

# 19:15 hora canaria (WET = UTC en diciembre), antes de la tanda
# UEFA de las 20:00 canarias.
NOW_UEFA = datetime(2026, 12, 17, 19, 15, tzinfo=timezone.utc)
NOW_NIGHT = datetime(2026, 12, 17, 21, 15, tzinfo=timezone.utc)

CONFERENCE_FIXTURE = {
    "fixtureId": "fx-conf", "participant1Name": "Braga",
    "participant2Name": "Egnatia", "statusName": "Upcoming",
    "hasOdds": True, "startTime": "2026-12-17T20:00:00.000Z",
    "tournamentId": 34480, "sportId": 10,
}
CHAMPIONS_FIXTURE = dict(
    CONFERENCE_FIXTURE, fixtureId="fx-ucl", tournamentId=7,
    participant1Name="Arsenal", participant2Name="Inter")
NBA_FIXTURE = {
    "fixtureId": "fx-nba", "participant1Name": "Denver Nuggets",
    "participant2Name": "Atlanta Hawks", "statusName": "Upcoming",
    "hasOdds": True, "startTime": "2026-12-18T02:00:00.000Z",
    "tournamentId": 132, "sportId": 11,
}


class EuropeanNightClient(FakeClient):
    def __init__(self, budget=None, uefa=True):
        super().__init__(budget=budget)
        self.uefa = uefa

    def fixtures(self, **params):
        self._count(f"fixtures:{params.get('sportId')}")
        if params.get("sportId") == 10:
            return [CONFERENCE_FIXTURE, CHAMPIONS_FIXTURE] \
                if self.uefa else []
        if params.get("sportId") == 11:
            return [NBA_FIXTURE]
        return []


def seeded_budget(used):
    conn = sqlite3.connect(":memory:")
    budget = OddsPapiBudget(conn, monthly_limit=250)
    for _ in range(used):
        budget.reserve()
    return budget


class TestNightSplitUefa(unittest.TestCase):
    def make_scanner(self, tmp, client, now):
        return OddsPapiScanner(
            client, cache_path=Path(tmp) / "catalog.json",
            prop_context=FakePropContext(), now=now)

    def seed_catalog(self, tmp, uefa=True):
        # Catálogo y fixtures de la mañana cacheados sin gastar el
        # presupuesto real del test (cliente sin presupuesto). La
        # mañana pide todas las competiciones: su caché cubre la
        # fase UEFA sin gastar en redescubrir fixtures.
        seed = EuropeanNightClient(uefa=uefa)
        self.make_scanner(tmp, seed, NOW_UEFA).scan(
            max_requests=20, apply_pacing=False)

    def test_reserve_slots_math(self):
        self.assertEqual(uefa_reserve_slots(6), 2)
        self.assertEqual(uefa_reserve_slots(5), 2)
        self.assertEqual(uefa_reserve_slots(4), 2)
        self.assertEqual(uefa_reserve_slots(3), 1)
        self.assertEqual(uefa_reserve_slots(2), 1)
        self.assertEqual(uefa_reserve_slots(1), 1)
        self.assertEqual(uefa_reserve_slots(0), 0)

    def test_uefa_phase_only_uefa_within_reserve(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.seed_catalog(tmp)
            # Quedan 138: tope de noche 5, reserva UEFA 2.
            client = EuropeanNightClient(budget=seeded_budget(112))
            result = self.make_scanner(tmp, client, NOW_UEFA).scan(
                window_hours=4, max_fixtures=2, phase="uefa")
        self.assertEqual(result.effective_max_requests, 2)
        self.assertLessEqual(result.requests_used, 2)
        self.assertEqual(result.fixtures_seen, 2)
        self.assertEqual(
            set(result.fixtures_by_competition_selected),
            {"conference_league", "champions_league"})
        self.assertTrue(any("Reparto noche europea" in n
                            for n in result.notes))

    def test_night_phase_discounts_uefa_spend_same_total_cap(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.seed_catalog(tmp)
            budget = seeded_budget(112)  # quedan 138, tope noche 5
            client = EuropeanNightClient(budget=budget)
            uefa = self.make_scanner(tmp, client, NOW_UEFA).scan(
                window_hours=4, max_fixtures=2, phase="uefa")
            night = self.make_scanner(tmp, client, NOW_NIGHT).scan(
                window_hours=36, max_fixtures=4, phase="noche")
        self.assertEqual(uefa.requests_used, 2)
        # Resto del tope: 5 - 2 = 3, ni una petición más en total.
        self.assertEqual(night.effective_max_requests, 3)
        self.assertLessEqual(
            uefa.requests_used + night.requests_used, 5)
        self.assertTrue(any("fase UEFA gastó 2 de 5" in n
                            for n in night.notes))

    def test_no_uefa_tonight_spends_no_odds(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.seed_catalog(tmp, uefa=False)
            client = EuropeanNightClient(
                budget=seeded_budget(112), uefa=False)
            # Caché de fixtures de la siembra caducada a propósito
            # no: sale de caché, cero gasto y cero odds.
            result = self.make_scanner(tmp, client, NOW_UEFA).scan(
                window_hours=4, max_fixtures=2, phase="uefa")
            uefa_calls = list(client.calls)
            night = self.make_scanner(tmp, client, NOW_NIGHT).scan(
                window_hours=36, max_fixtures=4, phase="noche")
        self.assertEqual(result.fixtures_seen, 0)
        self.assertEqual(result.requests_used, 0)
        self.assertNotIn("odds", uefa_calls)
        self.assertTrue(any("Sin partidos UEFA" in n
                            for n in result.notes))
        # La noche conserva el tope entero.
        self.assertEqual(night.effective_max_requests, 5)

    def test_uefa_phase_not_repeated_same_day(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.seed_catalog(tmp)
            client = EuropeanNightClient(budget=seeded_budget(112))
            first = self.make_scanner(tmp, client, NOW_UEFA).scan(
                window_hours=4, max_fixtures=2, phase="uefa")
            second = self.make_scanner(tmp, client, NOW_UEFA).scan(
                window_hours=4, max_fixtures=2, phase="uefa")
        self.assertGreater(first.requests_used, 0)
        self.assertEqual(second.requests_used, 0)
        self.assertTrue(any("ya ejecutada" in n for n in second.notes))

    def test_night_without_uefa_phase_uses_normal_cap(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.seed_catalog(tmp)
            client = EuropeanNightClient(budget=seeded_budget(112))
            night = self.make_scanner(tmp, client, NOW_NIGHT).scan(
                window_hours=36, max_fixtures=4, phase="noche")
        self.assertEqual(night.effective_max_requests, 5)


if __name__ == "__main__":
    unittest.main()
