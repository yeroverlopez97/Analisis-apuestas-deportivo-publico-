"""Tests de la capa de rastreo PropLine (payloads simulados, sin red)."""
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

from bot.oddspapi_scan import _balanced_fixtures, _round_robin_fixtures
from bot.propline import (PropLineError, PropLineTracker, _norm,
                          american_to_decimal, milestone_reference,
                          score_event)

NOW = datetime(2026, 12, 16, 21, 30, tzinfo=timezone.utc)


def _prop_outcomes(player, line, over, under, filler=12):
    outcomes = [
        {"name": "Over", "description": player, "point": line,
         "price": over, "line_type": "main"},
        {"name": "Under", "description": player, "point": line,
         "price": under, "line_type": "main"},
    ]
    # Relleno para superar el mínimo de cobertura de una casa real.
    for i in range(filler):
        outcomes.append(
            {"name": "Over", "description": f"Relleno {i}",
             "point": 10.5, "price": -110, "line_type": "main"})
        outcomes.append(
            {"name": "Under", "description": f"Relleno {i}",
             "point": 10.5, "price": -110, "line_type": "main"})
    return outcomes


def _book(key, outcomes, market="player_rebounds"):
    return {"key": key, "markets": [{"key": market,
                                     "outcomes": outcomes}]}


def _nba_event(books):
    return {"home_team": "Boston Celtics",
            "away_team": "Washington Wizards",
            "commence_time": (NOW + timedelta(hours=3)).isoformat(),
            "bookmakers": books}


class ConsensusTest(unittest.TestCase):
    def test_american_prices_convert(self):
        self.assertAlmostEqual(american_to_decimal(-110), 1.909, places=3)
        self.assertAlmostEqual(american_to_decimal(150), 2.5)
        self.assertAlmostEqual(american_to_decimal(1.85), 1.85)
        self.assertIsNone(american_to_decimal(0))
        self.assertIsNone(american_to_decimal("x"))

    def test_candidate_from_outlier_book_vs_consensus(self):
        books = [
            _book(f"book{i}", _prop_outcomes(
                "AJ Dybantsa", 5.5, -150, 130))
            for i in range(4)
        ]
        # Una casa paga el Over muy por encima del consenso.
        books.append(_book("generosa", _prop_outcomes(
            "AJ Dybantsa", 5.5, 110, -140)))
        event = score_event("nba", _nba_event(books))
        self.assertTrue(event.candidates)
        top = event.candidates[0]
        self.assertIn("AJ Dybantsa", top.selection)
        self.assertGreaterEqual(top.reference_ev, 0.03)
        self.assertEqual(top.best_book, "generosa")
        self.assertGreater(event.score, 0)

    def test_dfs_and_placeholder_books_excluded(self):
        books = [
            _book(f"book{i}", _prop_outcomes(
                "AJ Dybantsa", 5.5, -150, 130))
            for i in range(4)
        ]
        # DFS con precio disparatado: no debe crear candidato.
        books.append(_book("prizepicks", _prop_outcomes(
            "AJ Dybantsa", 5.5, 300, -400)))
        books.append(_book("underdog", _prop_outcomes(
            "AJ Dybantsa", 5.5, 300, -400)))
        # Placeholder tipo Pinnacle 2026-12-16: solo 2 outcomes.
        books.append(_book("pinnacle", _prop_outcomes(
            "AJ Dybantsa", 5.5, 300, -400, filler=0)))
        # Winamax FR: tampoco entra.
        books.append(_book("winamax", _prop_outcomes(
            "AJ Dybantsa", 5.5, 300, -400)))
        event = score_event("nba", _nba_event(books))
        self.assertEqual(event.books_used, 4)
        self.assertEqual(event.books_excluded, 4)
        self.assertFalse(
            [c for c in event.candidates
             if c.best_book in ("prizepicks", "underdog",
                                "pinnacle", "winamax")])

    def test_football_h2h_consensus(self):
        def h2h(home, draw, away):
            outcomes = [
                {"name": "Real Madrid", "price": home},
                {"name": "Draw", "price": draw},
                {"name": "Girona", "price": away},
            ]
            for i in range(8):
                outcomes.append({"name": f"X{i}", "price": -110,
                                 "point": 2.5})
            return {"key": "h2h", "outcomes": outcomes}
        books = [{"key": f"book{i}",
                  "markets": [h2h(-200, 320, 500)]} for i in range(4)]
        books.append({"key": "generosa",
                      "markets": [h2h(-120, 320, 500)]})
        event = {"home_team": "Real Madrid", "away_team": "Girona",
                 "commence_time": (NOW + timedelta(hours=20)).isoformat(),
                 "bookmakers": books}
        scored = score_event("laliga", event)
        self.assertTrue(any(c.selection == "Real Madrid"
                            for c in scored.candidates))


class TrackerTest(unittest.TestCase):
    def _fixture(self, comp, hours, fid, home="Boston Celtics",
                 away="Washington Wizards"):
        return {"_competition_id": comp,
                "_start": NOW + timedelta(hours=hours),
                "fixtureId": fid, "participant1Name": home,
                "participant2Name": away}

    def test_soft_failure_returns_empty_report(self):
        def boom(sport_key, markets):
            raise PropLineError("HTTP 500 en PropLine")
        with tempfile.TemporaryDirectory() as tmp:
            tracker = PropLineTracker(cache_dir=Path(tmp), fetcher=boom)
            report = tracker.rank_fixtures(
                [self._fixture("nba", 3, "f1")], now=NOW,
                window_hours=36)
        self.assertEqual(report.tracked_total, 0)
        self.assertEqual(report.fixture_scores, {})
        self.assertTrue(any("no disponible" in n
                            for n in report.notes))

    def test_rank_matches_fixture_and_caches(self):
        calls = []

        def fake(sport_key, markets):
            calls.append(sport_key)
            books = [_book(f"book{i}", _prop_outcomes(
                "AJ Dybantsa", 5.5, -150, 130)) for i in range(4)]
            books.append(_book("generosa", _prop_outcomes(
                "AJ Dybantsa", 5.5, 110, -140)))
            return [_nba_event(books)], {"used": 5, "limit": 1000}

        with tempfile.TemporaryDirectory() as tmp:
            tracker = PropLineTracker(cache_dir=Path(tmp), fetcher=fake)
            fixtures = [self._fixture("nba", 3, "f1"),
                        self._fixture("nba", 5, "f2",
                                      "Miami Heat", "Chicago Bulls")]
            report = tracker.rank_fixtures(
                fixtures, now=NOW, window_hours=36)
            self.assertEqual(report.tracked_total, 1)
            self.assertIn("f1", report.fixture_scores)
            self.assertNotIn("f2", report.fixture_scores)
            self.assertTrue(report.candidates)
            # Segunda pasada dentro de la caché: cero llamadas nuevas.
            tracker2 = PropLineTracker(cache_dir=Path(tmp), fetcher=fake)
            tracker2.rank_fixtures(fixtures, now=NOW, window_hours=36)
            self.assertEqual(len(calls), 1)

    def test_daily_cap_blocks_live_calls(self):
        def fake(sport_key, markets):
            return [], {"used": 1, "limit": 1000}
        with tempfile.TemporaryDirectory() as tmp:
            tracker = PropLineTracker(cache_dir=Path(tmp), fetcher=fake,
                                      max_calls_per_day=0)
            report = tracker.rank_fixtures(
                [self._fixture("nba", 3, "f1")], now=NOW,
                window_hours=36)
        self.assertEqual(report.tracked_total, 0)
        self.assertTrue(report.notes)


class OrderingTest(unittest.TestCase):
    def _fixture(self, comp, hours, fid):
        return {"_competition_id": comp,
                "_start": NOW + timedelta(hours=hours),
                "fixtureId": fid}

    def test_scores_pick_promising_within_competition(self):
        fixtures = [self._fixture("nba", 10, "nba-early"),
                    self._fixture("nba", 12, "nba-hot"),
                    self._fixture("laliga", 10, "liga")]
        chosen = _balanced_fixtures(
            fixtures, 2, NOW, scores={"nba-hot": 0.4})
        self.assertIn("nba-hot", [f["fixtureId"] for f in chosen])

    def test_imminent_still_wins_over_score(self):
        fixtures = [self._fixture("laliga", 1, "soon"),
                    self._fixture("nba", 20, "hot")]
        chosen = _balanced_fixtures(
            fixtures, 1, NOW, scores={"hot": 0.9})
        self.assertEqual(chosen[0]["fixtureId"], "soon")

    def test_competition_rounds_preserved_with_scores(self):
        fixtures = [self._fixture("nba", 20, "nba-1"),
                    self._fixture("nba", 21, "nba-2"),
                    self._fixture("laliga", 20, "liga-1")]
        chosen = _balanced_fixtures(
            fixtures, 2, NOW,
            scores={"nba-1": 0.9, "nba-2": 0.8, "liga-1": 0.1})
        comps = {f["_competition_id"] for f in chosen}
        self.assertEqual(comps, {"nba", "laliga"})

    def test_round_robin_scores_within_competition(self):
        fixtures = [self._fixture("nba", 10, "nba-early"),
                    self._fixture("nba", 12, "nba-hot"),
                    self._fixture("laliga", 10, "liga")]
        ordered = _round_robin_fixtures(
            fixtures, scores={"nba-hot": 0.4})
        self.assertEqual(ordered[0]["fixtureId"], "nba-hot")


class MilestoneReferenceTest(unittest.TestCase):
    def test_edgecombe_style_milestone_reference(self):
        # 3+ asistencias = más de 2,5; precios tipo foto real.
        books = []
        for i, price in enumerate((-400, -350, -300, -450, -380)):
            outcomes = [{"name": "3+ Assists",
                         "description": "VJ Edgecombe",
                         "price": price, "point": None,
                         "player_id": "nba:1"}]
            outcomes += _prop_outcomes("Relleno", 5.5, -110, -110)
            books.append({"key": f"book{i}", "markets": [
                {"key": "player_assists", "line_type": "milestone",
                 "outcomes": outcomes}]})
        refs = milestone_reference([_nba_event(books)])
        ref = refs[(_norm("VJ Edgecombe"), "player_assists", 2.5)]
        self.assertEqual(ref["books"], 5)
        self.assertLess(ref["conservative_probability"],
                        ref["fair_probability"])
        self.assertLess(ref["fair_probability"],
                        ref["implied_probability"])
        # ~76-80 % justo, no el 95 % bruto de la frecuencia 19/20.
        self.assertTrue(0.70 < ref["fair_probability"] < 0.85)


if __name__ == "__main__":
    unittest.main()
