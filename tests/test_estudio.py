"""Tests del modo estudio con respuestas simuladas (sin red ni clave)."""
import sqlite3
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path

from bot.estudio import format_estudio, save_estudio
from bot.oddspapi import OddsPapiBudget
from bot.oddspapi_scan import OddsPapiScanner, _round_robin_fixtures, ev_status
try:
    from test_oddspapi_scan import (
        NOW, FakeClient, FakePropContext, book, market, nba_odds,
        simple_market,
    )
except ImportError:  # ejecución como paquete tests.*
    from tests.test_oddspapi_scan import (
        NOW, FakeClient, FakePropContext, book, market, nba_odds,
        simple_market,
    )


def laliga_odds():
    """1X2: local con EV alto (alerta), empate cerca, visitante sin valor."""
    return {"fixtureId": "fx-laliga", "bookmakerOdds": {
        "winamax.es": book({"101": simple_market(
            {101: 3.20, 102: 3.45, 103: 2.00})}),
        "pinnacle": book({"101": simple_market(
            {101: 2.90, 102: 3.30, 103: 2.60})}),
        "polymarket": book({"101": simple_market(
            {101: 2.95, 102: 3.25, 103: 2.55})}),
    }}


class RoutingClient(FakeClient):
    def odds(self, fixture_id, **params):
        self._count("odds")
        if fixture_id == "fx-laliga":
            return laliga_odds()
        return nba_odds()


class TestEstudio(unittest.TestCase):
    def make_scanner(self, tmp, client):
        return OddsPapiScanner(
            client, cache_path=Path(tmp) / "catalog.json",
            prop_context=FakePropContext(), now=NOW)

    def test_ev_status_marks(self):
        self.assertEqual(ev_status(0.05), "alerta")
        self.assertEqual(ev_status(0.03), "alerta")
        self.assertEqual(ev_status(0.01), "cerca")
        self.assertEqual(ev_status(0.0), "cerca")
        self.assertEqual(ev_status(-0.02), "sin valor")

    def test_study_ranks_all_selections_by_quality(self):
        with tempfile.TemporaryDirectory() as tmp:
            client = RoutingClient()
            result = self.make_scanner(tmp, client).study(
                competition_ids=["laliga"], window_hours=48)
        self.assertEqual(len(result.fixtures), 1)
        selections = result.all_selections
        self.assertEqual(len(selections), 3)  # todas, no solo alertas
        evs = [s.ev for s in selections]
        self.assertEqual(evs, sorted(evs, reverse=True))
        self.assertEqual(selections[0].outcome, "Sevilla")
        self.assertEqual(selections[0].status, "alerta")
        statuses = {s.outcome: s.status for s in selections}
        self.assertEqual(statuses["Empate"], "cerca")
        self.assertEqual(statuses["Betis"], "sin valor")

    def test_study_props_with_projection_and_hit_rate(self):
        with tempfile.TemporaryDirectory() as tmp:
            client = RoutingClient()
            result = self.make_scanner(tmp, client).study(
                competition_ids=["nba"], window_hours=48)
        fixture = result.fixtures[0]
        self.assertEqual(fixture.props_seen, 1)
        self.assertEqual(len(fixture.props), 2)  # más y menos
        over = [p for p in fixture.props if p.side == "over"][0]
        self.assertEqual(over.player, "Nikola Jokic")
        self.assertAlmostEqual(over.projection_mean, 28.2, places=1)  # modelo v2
        self.assertIn("15 de 20", over.hit_rate)
        evs = [p.ev for p in fixture.props]
        self.assertEqual(evs, sorted(evs, reverse=True))

    def test_study_mixes_competitions_round_robin(self):
        with tempfile.TemporaryDirectory() as tmp:
            client = RoutingClient()
            # Sembrar catálogo+cachés sin contar contra el estudio.
            self.make_scanner(tmp, client).scan(apply_pacing=False)
            client.calls.clear()
            result = self.make_scanner(tmp, client).study(window_hours=48)
        comps = {f.competition for f in result.fixtures}
        self.assertEqual(comps, {"LaLiga", "NBA"})
        self.assertEqual(result.fixtures_seen, 2)

    def test_round_robin_includes_nba_despite_football_leagues(self):
        from datetime import timedelta
        fixtures = []
        for i, comp in enumerate(
                ["laliga", "premier_league", "bundesliga", "serie_a",
                 "ligue_1", "nba"]):
            fixtures.append({"_competition_id": comp,
                             "_start": NOW + timedelta(hours=i + 1)})
        ordered = _round_robin_fixtures(fixtures)
        # Con 5 huecos, la NBA (la más tardía) entra en el estudio.
        self.assertIn("nba", [f["_competition_id"] for f in ordered[:5]])

    def test_study_respects_pacing_cap(self):
        with tempfile.TemporaryDirectory() as tmp:
            conn = sqlite3.connect(":memory:")
            budget = OddsPapiBudget(conn, monthly_limit=250)
            for _ in range(212):  # quedan 38 -> tope 1
                budget.reserve()
            seed = FakeClient()
            self.make_scanner(tmp, seed).scan(competition_ids=["nba"])
            client = RoutingClient(budget=budget)
            result = self.make_scanner(tmp, client).study(
                competition_ids=["nba"], window_hours=48,
                max_requests=99)  # ni pidiendo más se salta el tope
        self.assertEqual(result.effective_max_requests, 1)
        self.assertLessEqual(result.requests_used, 1)
        self.assertTrue(any("Tope por presupuesto" in n
                            for n in result.notes))

    def test_format_report_spanish_canary_and_disclaimer(self):
        with tempfile.TemporaryDirectory() as tmp:
            client = RoutingClient()
            # Sembrar catálogo/cachés: el estudio gasta solo en odds.
            self.make_scanner(tmp, client).scan(apply_pacing=False)
            result = self.make_scanner(tmp, client).study(window_hours=48)
        injuries = [{"team": "Denver Nuggets", "player": "Jugador Lesionado",
                     "status": "Out", "detail": "rodilla"},
                    {"team": "Otro Equipo", "player": "No Sale",
                     "status": "Out", "detail": None}]
        text = format_estudio(result, generated_at=NOW, injuries=injuries,
                              window_hours=48)
        self.assertIn("# Estudio de partidos", text)
        self.assertIn("hora canaria", text)
        self.assertIn("ALERTA", text)
        self.assertIn("cerca", text)
        self.assertIn("no una recomendación", text)
        self.assertIn("Sevilla vs Betis", text)
        self.assertIn("Nikola Jokic", text)
        self.assertIn("15 de 20", text)
        self.assertIn("Jugador Lesionado", text)
        self.assertNotIn("No Sale", text)
        self.assertIn("Mejores picks del estudio (por precisión)", text)

    def test_format_no_props_offers_manual_hit_rate(self):
        payload = nba_odds(prop_active=False)

        class NoPropsClient(FakeClient):
            def odds(self, fixture_id, **params):
                self._count("odds")
                return payload

        with tempfile.TemporaryDirectory() as tmp:
            client = NoPropsClient()
            result = self.make_scanner(tmp, client).study(
                competition_ids=["nba"], window_hours=48)
        text = format_estudio(result, generated_at=NOW, window_hours=48)
        self.assertIn("no trae props de jugador activas", text)
        self.assertIn("--player-hit-rate", text)

    def test_save_estudio_filename_canary(self):
        with tempfile.TemporaryDirectory() as tmp:
            moment = datetime(2026, 12, 13, 15, 30, tzinfo=timezone.utc)
            path = save_estudio("# hola\n", Path(tmp) / "estudios", moment)
            self.assertEqual(path.name, "2026-12-13-1530.md")
            self.assertEqual(path.read_text(encoding="utf-8"), "# hola\n")


if __name__ == "__main__":
    unittest.main()
