"""Tests de la primera fase de mejora de fútbol (sin red ni clave).

Cubre: registro completo de evaluaciones con dedupe/migración,
totales 1,5/3,5 con tope por familia, modelo de goles en sombra
(Poisson + Dixon-Coles) y cliente ESPN fútbol con transporte falso.
"""
import json
import sqlite3
import tempfile
import unittest
from datetime import date, datetime, timezone
from pathlib import Path

from bot.core import Alert
from bot.espn_football import EspnFootballClient, EspnFootballError
from bot.football_model import (
    market_probabilities, poisson_pmf, score_matrix,
)
from bot.oddspapi_scan import OddsPapiScanner
from bot.storage import (
    connect, insert_alert, list_alerts, list_evaluations,
    record_evaluations, window_bucket,
)
try:
    from test_oddspapi_scan import (
        MARKETS, NOW, FakeClient, FakePropContext, book, simple_market,
    )
except ImportError:  # ejecución como paquete tests.*
    from tests.test_oddspapi_scan import (
        MARKETS, NOW, FakeClient, FakePropContext, book, simple_market,
    )


def _totals_market(market_id, handicap):
    return {"marketId": market_id, "marketName": "Over Under",
            "playerProp": False, "sportId": 10, "handicap": handicap,
            "period": "fulltime", "marketType": "totals", "outcomes": [
                {"outcomeId": market_id * 10 + 1, "outcomeName": "Over"},
                {"outcomeId": market_id * 10 + 2, "outcomeName": "Under"}]}


EXTRA_MARKETS = [
    _totals_market(201, 1.5),
    _totals_market(202, 2.5),
    _totals_market(203, 3.5),
    _totals_market(204, 4.5),  # fuera de alcance en esta fase
    {"marketId": 206, "marketName": "Asian Handicap", "playerProp": False,
     "sportId": 10, "handicap": -0.5, "period": "fulltime",
     "marketType": "spreads", "outcomes": [
         {"outcomeId": 2061, "outcomeName": "1"},
         {"outcomeId": 2062, "outcomeName": "2"}]},
]


def laliga_totals_odds():
    """Varias líneas de goles con EV de alerta a la vez en Winamax."""
    winamax = {
        "201": simple_market({2011: 1.45, 2012: 2.90}),   # más 1,5 EV +
        "202": simple_market({2021: 2.20, 2022: 1.75}),   # más 2,5 EV ++
        "203": simple_market({2031: 3.15, 2032: 1.42}),   # más 3,5 EV +
        "204": simple_market({2041: 5.50, 2042: 1.15}),   # 4,5: no entra
        "206": simple_market({2061: 2.60, 2062: 1.55}),   # hándicap
    }
    reference = {
        "201": simple_market({2011: 1.30, 2012: 3.60}),
        "202": simple_market({2021: 1.95, 2022: 1.95}),
        "203": simple_market({2031: 2.90, 2032: 1.45}),
        "204": simple_market({2041: 4.50, 2042: 1.22}),
        "206": simple_market({2061: 2.90, 2062: 1.45}),
    }
    return {"fixtureId": "fx-laliga", "bookmakerOdds": {
        "winamax.es": book(winamax),
        "pinnacle": book(reference),
        "polymarket": book(reference),
    }}


class TotalsClient(FakeClient):
    def markets(self):
        self._count("markets")
        return MARKETS + EXTRA_MARKETS

    def odds(self, fixture_id, **params):
        self._count("odds")
        return laliga_totals_odds()


def make_scanner(tmp, client):
    return OddsPapiScanner(
        client, cache_path=Path(tmp) / "catalog.json",
        prop_context=FakePropContext(), now=NOW)


class TestTotalsAndFamilyCap(unittest.TestCase):
    def test_study_includes_totals_15_25_35_45(self):
        with tempfile.TemporaryDirectory() as tmp:
            result = make_scanner(tmp, TotalsClient()).study(
                competition_ids=["laliga"], window_hours=48)
        markets = {s.market for s in result.all_selections}
        self.assertEqual(markets, {"Más/menos 1,5 goles",
                                   "Más/menos 2,5 goles",
                                   "Más/menos 3,5 goles",
                                 "Más/menos 4,5 goles"})
        overs = {s.outcome for s in result.all_selections
                 if s.outcome.startswith("Más")}
        self.assertEqual(overs, {"Más de 1,5 goles", "Más de 2,5 goles",
                                 "Más de 3,5 goles", "Más de 4,5 goles"})

    def test_scan_one_alert_per_family_best_quality(self):
        with tempfile.TemporaryDirectory() as tmp:
            result = make_scanner(tmp, TotalsClient()).scan(
                competition_ids=["laliga"], apply_pacing=False)
        totals_alerts = [a for a in result.alerts
                         if a.market_family == "totals"]
        # Tres líneas con EV de alerta, pero una sola señal de goles.
        self.assertEqual(len(totals_alerts), 1)
        self.assertEqual(totals_alerts[0].outcome, "Más de 2,5 goles")
        # El registro completo sí guarda todas las líneas evaluadas
        # y también el hándicap de fútbol; las combinadas no lo usan.
        evaluated_markets = {s.market for s in result.evaluations}
        self.assertIn("Hándicap asiático", evaluated_markets)
        self.assertIn("Más/menos 1,5 goles", evaluated_markets)
        self.assertNotIn("Hándicap asiático",
                         {s.market for s in result.selections})


class TestEvaluationRegistry(unittest.TestCase):
    def test_record_all_dedupe_and_window(self):
        with tempfile.TemporaryDirectory() as tmp:
            result = make_scanner(tmp, TotalsClient()).study(
                competition_ids=["laliga"], window_hours=48)
            conn = connect(":memory:")
            first = record_evaluations(
                conn, result.evaluations, source="study",
                created_at="2026-12-13T12:00:00+00:00")
            again = record_evaluations(
                conn, result.evaluations, source="study",
                created_at="2026-12-13T12:05:00+00:00")
            rows = list_evaluations(conn, limit=100)
        self.assertEqual(first, len(result.evaluations))
        self.assertGreater(first, 0)
        self.assertEqual(again, 0)  # misma ventana: no infla
        self.assertEqual(len(rows), first)
        row = next(r for r in rows
                   if r["outcome"] == "Más de 2,5 goles")
        self.assertEqual(row["sport"], "football")
        self.assertEqual(row["competition_id"], "laliga")
        self.assertEqual(row["market_family"], "totals")
        self.assertEqual(row["status"], "alerta")
        self.assertTrue(row["confidence"])
        self.assertTrue(row["reason"])
        self.assertIsNotNone(row["quality"])
        self.assertIsNotNone(row["minutes_to_start"])
        reference_odds = json.loads(row["reference_odds"])
        self.assertEqual(set(reference_odds), {"pinnacle", "polymarket"})
        self.assertAlmostEqual(reference_odds["pinnacle"], 1.95)
        # El estudio registra evaluaciones, pero ninguna alerta.
        self.assertEqual(list_alerts(conn), [])

    def test_new_window_records_new_snapshot(self):
        with tempfile.TemporaryDirectory() as tmp:
            result = make_scanner(tmp, TotalsClient()).study(
                competition_ids=["laliga"], window_hours=48)
            conn = connect(":memory:")
            record_evaluations(conn, result.evaluations, source="study")
            # Al acercarse el partido (otra banda) sí hay foto nueva.
            for selection in result.evaluations:
                selection.minutes_to_start = 30.0
            inserted = record_evaluations(
                conn, result.evaluations, source="scan")
        self.assertEqual(inserted, len(result.evaluations))

    def test_scan_records_props_and_match_evaluations(self):
        with tempfile.TemporaryDirectory() as tmp:
            result = make_scanner(tmp, FakeClient()).scan(
                competition_ids=["nba"], apply_pacing=False)
            conn = connect(":memory:")
            inserted = record_evaluations(
                conn, result.evaluations, source="scan")
            rows = list_evaluations(conn, limit=100)
        self.assertEqual(inserted, len(result.evaluations))
        props = [r for r in rows if r["player"]]
        self.assertEqual(len(props), 2)  # más y menos, alerten o no
        self.assertTrue(all(r["reference_odds"] is None for r in props))
        self.assertTrue(any(r["market"] == "Ganador" for r in rows))

    def test_window_bucket_bands(self):
        self.assertEqual(window_bucket(2000), ">24h")
        self.assertEqual(window_bucket(1000), "12-24h")
        self.assertEqual(window_bucket(500), "6-12h")
        self.assertEqual(window_bucket(200), "3-6h")
        self.assertEqual(window_bucket(90), "1-3h")
        self.assertEqual(window_bucket(30), "<1h")
        self.assertEqual(window_bucket(-5), "empezado")
        self.assertEqual(
            window_bucket(None, "2026-12-13T12:00:00+00:00"),
            "dia:2026-12-13")

    def test_migration_old_alerts_table_and_precision_fields(self):
        with tempfile.TemporaryDirectory() as tmp:
            db = Path(tmp) / "alerts.sqlite"
            old = sqlite3.connect(db)
            old.execute("""
                CREATE TABLE alerts (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    created_at TEXT NOT NULL, competition TEXT NOT NULL,
                    event TEXT NOT NULL, market TEXT NOT NULL,
                    outcome TEXT NOT NULL, bookmaker TEXT NOT NULL,
                    candidate_odds REAL NOT NULL,
                    fair_probability REAL NOT NULL,
                    fair_odds REAL NOT NULL, ev REAL NOT NULL,
                    threshold REAL NOT NULL, source TEXT NOT NULL,
                    is_demo INTEGER NOT NULL DEFAULT 1,
                    closing_odds REAL, clv REAL, result TEXT,
                    phase TEXT NOT NULL DEFAULT 'pre_match',
                    event_minute INTEGER, score TEXT)""")
            old.execute(
                "INSERT INTO alerts (created_at, competition, event, "
                "market, outcome, bookmaker, candidate_odds, "
                "fair_probability, fair_odds, ev, threshold, source) "
                "VALUES ('2026-12-13', 'LaLiga', 'A vs B', '1X2', 'A', "
                "'Winamax ES', 2.0, 0.55, 1.82, 0.10, 0.03, 'oddspapi')")
            old.commit()
            old.close()
            conn = connect(db)  # migra sin perder la fila antigua
            alert = Alert(
                competition="LaLiga", event="C vs D", market="1X2",
                outcome="C", bookmaker="Winamax ES", candidate_odds=2.1,
                fair_probability=0.52, ev=0.092, threshold=0.03,
                source="oddspapi", is_demo=False, confidence="media",
                reason="Pinnacle y Polymarket de acuerdo", quality=0.09)
            insert_alert(conn, alert)
            rows = list_alerts(conn)
            evaluations = conn.execute(
                "SELECT COUNT(*) FROM evaluations").fetchone()[0]
        self.assertEqual(len(rows), 2)
        self.assertEqual(rows[0]["confidence"], "media")
        self.assertIn("de acuerdo", rows[0]["reason"])
        self.assertAlmostEqual(rows[0]["quality"], 0.09)
        self.assertEqual(evaluations, 0)


class TestFootballModel(unittest.TestCase):
    def test_matrix_and_markets_coherent(self):
        matrix = score_matrix(1.6, 1.1)
        self.assertAlmostEqual(sum(sum(r) for r in matrix), 1.0, places=9)
        probs = market_probabilities(1.6, 1.1)
        self.assertAlmostEqual(
            probs.home_win + probs.draw + probs.away_win, 1.0, places=9)
        self.assertAlmostEqual(
            probs.both_teams_score + probs.both_teams_score_no,
            1.0, places=9)
        for over, under in probs.totals.values():
            self.assertAlmostEqual(over + under, 1.0, places=9)
        for home, away in probs.asian_handicap.values():
            self.assertAlmostEqual(home + away, 1.0, places=9)

    def test_stronger_team_and_totals_monotonic(self):
        strong = market_probabilities(2.4, 0.7)
        even = market_probabilities(1.3, 1.3)
        self.assertGreater(strong.home_win, strong.away_win)
        self.assertGreater(strong.home_win, even.home_win)
        overs = [even.total_over(line)
                 for line in (0.5, 1.5, 2.5, 3.5, 4.5)]
        self.assertEqual(overs, sorted(overs, reverse=True))
        # Hándicap: dar +0,5 al local cubre más que -0,5 (es ganar).
        self.assertGreater(even.asian_handicap[0.5][0],
                           even.asian_handicap[-0.5][0])
        self.assertAlmostEqual(even.asian_handicap[-0.5][0],
                               even.home_win, places=9)

    def test_dixon_coles_raises_low_score_draws(self):
        independent = market_probabilities(1.3, 1.1, rho=0.0)
        corrected = market_probabilities(1.3, 1.1, rho=-0.13)
        self.assertGreater(corrected.draw, independent.draw)
        self.assertAlmostEqual(
            sum(poisson_pmf(k, 1.3) for k in range(30)), 1.0, places=6)

    def test_invalid_inputs(self):
        with self.assertRaises(ValueError):
            score_matrix(0, 1.0)
        with self.assertRaises(ValueError):
            market_probabilities(1.0, 1.0, total_lines=(2.0,))
        with self.assertRaises(ValueError):
            market_probabilities(1.0, 1.0, handicap_lines=(0.25,))


SCOREBOARD = {"events": [{
    "id": "704843", "date": "2026-12-13T13:00Z",
    "status": {"type": {"state": "post", "shortDetail": "FT"}},
    "competitions": [{"competitors": [
        {"homeAway": "home", "score": "2",
         "team": {"id": "1068", "displayName": "Atlético Madrid",
                  "abbreviation": "ATM"}},
        {"homeAway": "away", "score": "2",
         "team": {"id": "102", "displayName": "Valencia",
                  "abbreviation": "VAL"}},
    ]}],
}]}

STANDINGS = {"children": [{"standings": {"entries": [
    {"team": {"id": "83", "displayName": "Barcelona",
              "abbreviation": "BAR"},
     "stats": [
         {"name": "rank", "value": 1.0},
         {"name": "gamesPlayed", "value": 17.0},
         {"name": "wins", "value": 16.0},
         {"name": "ties", "value": 0.0},
         {"name": "losses", "value": 1.0},
         {"name": "pointsFor", "value": 68.0},
         {"name": "pointsAgainst", "value": 18.0},
         {"name": "pointDifferential", "value": 50.0},
         {"name": "points", "value": 48.0}]},
    {"team": {"id": "86", "displayName": "Real Madrid",
              "abbreviation": "RMA"},
     "stats": [
         {"name": "rank", "value": 2.0},
         {"name": "gamesPlayed", "value": 17.0},
         {"name": "wins", "value": 14.0},
         {"name": "ties", "value": 2.0},
         {"name": "losses", "value": 1.0},
         {"name": "pointsFor", "value": 51.0},
         {"name": "pointsAgainst", "value": 20.0},
         {"name": "pointDifferential", "value": 31.0},
         {"name": "points", "value": 44.0}]},
]}}]}


class TestEspnFootball(unittest.TestCase):
    def make_client(self, tmp, calls, status=200):
        def transport(url, headers, timeout):
            calls.append(url)
            payload = STANDINGS if "standings" in url else SCOREBOARD
            return status, json.dumps(payload).encode()
        return EspnFootballClient(
            cache_dir=Path(tmp) / "espn-football", transport=transport,
            today=date(2026, 12, 13))

    def test_scoreboard_and_standings_with_cache(self):
        with tempfile.TemporaryDirectory() as tmp:
            calls = []
            client = self.make_client(tmp, calls)
            matches = client.scoreboard("laliga", on_date=date(2026, 12, 13))
            again = client.scoreboard("laliga", on_date=date(2026, 12, 13))
            table = client.standings("laliga")
            client.standings("laliga")  # caché diaria: sin otra llamada
        self.assertEqual(matches, again)
        self.assertEqual(len(calls), 2)
        self.assertIn("esp.1/scoreboard?dates=20261213", calls[0])
        self.assertEqual(matches[0]["home"]["team"], "Atlético Madrid")
        self.assertEqual(matches[0]["home"]["score"], 2)
        self.assertEqual(matches[0]["state"], "post")
        self.assertEqual(table[0]["team"], "Barcelona")
        self.assertEqual(table[0]["goals_for"], 68)
        self.assertAlmostEqual(table[0]["goals_for_per_game"], 4.0)
        self.assertAlmostEqual(
            table[0]["goals_against_per_game"], 18 / 17)

    def test_invalid_league_and_http_error(self):
        with tempfile.TemporaryDirectory() as tmp:
            client = self.make_client(tmp, [])
            with self.assertRaises(EspnFootballError):
                client.standings("champions")
            failing = self.make_client(tmp, [], status=403)
            with self.assertRaises(EspnFootballError):
                failing.scoreboard("premier_league")


if __name__ == "__main__":
    unittest.main()
