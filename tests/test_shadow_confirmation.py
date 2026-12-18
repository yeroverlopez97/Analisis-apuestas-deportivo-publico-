"""Confirmación externa en sombra, señal de equipo y cobertura
declarada (auditoría 2026-12-18). Sin red, sin OddsPapi."""
import sqlite3
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

from bot.calibration_audit import build_audit, format_audit_es
from bot.propline import (PropLineTracker, _norm, consensus_reference,
                          milestone_reference)
from bot.shadow_confirmation import (classify_shadow_external,
                                     external_reference_for_prop,
                                     frequency_signal,
                                     requires_external_confirmation,
                                     shadow_summary_es)

NOW = datetime(2026, 12, 18, 21, 30, tzinfo=timezone.utc)


def _outcomes(player, line, over, under, filler=12):
    rows = [
        {"name": "Over", "description": player, "point": line,
         "price": over, "line_type": "main", "player_id": "nba:9"},
        {"name": "Under", "description": player, "point": line,
         "price": under, "line_type": "main", "player_id": "nba:9"},
    ]
    for i in range(filler):
        for side in ("Over", "Under"):
            rows.append({"name": side, "description": f"Relleno {i}",
                         "point": 10.5, "price": -110,
                         "line_type": "main"})
    return rows


def _event(books):
    return {"home_team": "Boston Celtics",
            "away_team": "Washington Wizards",
            "commence_time": (NOW + timedelta(hours=3)).isoformat(),
            "bookmakers": books}


def _book(key, outcomes, market="player_rebounds", line_type=None):
    market_row = {"key": market, "outcomes": outcomes}
    if line_type:
        market_row["line_type"] = line_type
    return {"key": key, "markets": [market_row]}


class ConsensusReferenceTest(unittest.TestCase):
    def test_all_lines_not_only_candidates(self):
        # Consenso sin desalineación: antes se tiraba; ahora queda
        # como referencia externa para contrastar la cuota Winamax.
        books = [_book(f"book{i}", _outcomes("AJ Dybantsa", 5.5,
                                             -150, 130))
                 for i in range(5)]
        refs = consensus_reference([_event(books)])
        over = refs[(_norm("AJ Dybantsa"), "player_rebounds", 5.5,
                     "over")]
        under = refs[(_norm("AJ Dybantsa"), "player_rebounds", 5.5,
                      "under")]
        self.assertEqual(over["books"], 5)
        self.assertAlmostEqual(
            over["fair_probability"] + under["fair_probability"],
            1.0, places=3)
        self.assertLessEqual(over["conservative_probability"],
                             over["fair_probability"])

    def test_two_books_not_enough(self):
        books = [_book(f"book{i}", _outcomes("AJ Dybantsa", 5.5,
                                             -150, 130))
                 for i in range(2)]
        self.assertEqual(consensus_reference([_event(books)]), {})

    def test_tracker_report_carries_references_without_extra_calls(self):
        calls = []

        def fake(sport_key, markets):
            calls.append(sport_key)
            books = [_book(f"book{i}", _outcomes("AJ Dybantsa", 5.5,
                                                 -150, 130))
                     for i in range(5)]
            return [_event(books)], {"used": 5, "limit": 1000}

        with tempfile.TemporaryDirectory() as tmp:
            tracker = PropLineTracker(cache_dir=Path(tmp), fetcher=fake)
            report = tracker.rank_fixtures(
                [{"_competition_id": "nba", "fixtureId": "f1",
                  "participant1Name": "Boston Celtics",
                  "participant2Name": "Washington Wizards"}],
                now=NOW, window_hours=36)
        self.assertEqual(len(calls), 1)
        self.assertTrue(report.prop_consensus)


class ExternalReferenceTest(unittest.TestCase):
    def _milestones(self):
        books = []
        for i, price in enumerate((-400, -350, -300, -450, -380)):
            outcomes = [{"name": "3+ Assists",
                         "description": "VJ Edgecombe",
                         "price": price, "point": None,
                         "player_id": "nba:1"}]
            outcomes += _outcomes("Relleno", 5.5, -110, -110)
            books.append(_book(f"book{i}", outcomes,
                               market="player_assists",
                               line_type="milestone"))
        return milestone_reference([_event(books)])

    def test_milestone_under_asymmetry(self):
        miles = self._milestones()
        over = external_reference_for_prop(
            {}, miles, player="VJ Edgecombe", stat="player_assists",
            line=2.5, side="over")
        under = external_reference_for_prop(
            {}, miles, player="VJ Edgecombe", stat="player_assists",
            line=2.5, side="under")
        mile = miles[(_norm("VJ Edgecombe"), "player_assists", 2.5)]
        # Under conservador = 1 - implícita/1,07, NO 1 - implícita/1,10
        # (eso inflaría el under).
        self.assertAlmostEqual(
            under["conservative_probability"],
            round(1.0 - mile["implied_probability"] / 1.07, 4),
            places=4)
        self.assertLess(under["conservative_probability"],
                        1.0 - over["conservative_probability"])

    def test_no_reference_is_none_not_invented(self):
        self.assertIsNone(external_reference_for_prop(
            {}, {}, player="Nadie", stat="player_points", line=9.5,
            side="over"))


class ShadowClassificationTest(unittest.TestCase):
    EXT = {"conservative_probability": 0.62, "books": 12,
           "source": "consenso PropLine de-vig (sombra)"}

    def test_alert_confirmed_in_shadow(self):
        row = classify_shadow_external(
            status="alerta", conservative_ev=0.08, odds=1.75,
            stat="player_rebounds", side="under", line=5.5,
            external=self.EXT)
        self.assertEqual(row["verdict"], "confirma")
        self.assertEqual(row["shadow_status"],
                         "alerta (confirmada en sombra)")
        self.assertEqual(row["status_real"], "alerta")

    def test_alert_contradicted_drops_only_in_shadow(self):
        row = classify_shadow_external(
            status="alerta", conservative_ev=0.08, odds=1.50,
            stat="player_rebounds", side="under", line=5.5,
            external=self.EXT)
        self.assertEqual(row["verdict"], "contradice")
        self.assertIn("cerca en sombra", row["shadow_status"])
        # El estado real no se toca: la sombra mide, no manda.
        self.assertEqual(row["status_real"], "alerta")

    def test_ev_cap_blocked_becomes_review_candidate_never_alert(self):
        row = classify_shadow_external(
            status="cerca", conservative_ev=0.20, odds=1.75,
            stat="player_threes", side="under", line=0.5,
            reasons=["EV conservador +20,0 % demasiado alto para un "
                     "modelo sin validar"],
            external=self.EXT)
        self.assertEqual(row["shadow_status"],
                         "candidata a revisión en sombra")
        self.assertTrue(row["requires_external"])

    def test_no_reference_alert_unconfirmed_in_shadow(self):
        row = classify_shadow_external(
            status="alerta", conservative_ev=0.08, odds=1.75,
            stat="player_points", side="over", line=19.5,
            external=None)
        self.assertEqual(row["verdict"], "sin referencia externa")
        self.assertIn("sin confirmar", row["shadow_status"])
        self.assertIsNone(row["external_ev"])

    def test_requires_external_cases(self):
        self.assertTrue(requires_external_confirmation(
            stat="player_threes", side="under", line=0.5,
            conservative_ev=0.06))
        self.assertTrue(requires_external_confirmation(
            stat="player_points", side="over", line=19.5,
            conservative_ev=0.13))
        self.assertFalse(requires_external_confirmation(
            stat="player_rebounds", side="under", line=5.5,
            conservative_ev=0.08))

    def test_summary_counts(self):
        rows = [
            classify_shadow_external(
                status="alerta", conservative_ev=0.08, odds=1.75,
                stat="player_rebounds", side="under", line=5.5,
                external=self.EXT),
            classify_shadow_external(
                status="sin valor", conservative_ev=-0.1, odds=1.75,
                stat="player_rebounds", side="over", line=5.5,
                external=self.EXT),
        ]
        text = shadow_summary_es(rows)
        self.assertIn("1 props alerta/cerca", text)
        self.assertIn("no cambia alertas", text)


class FrequencySignalTest(unittest.TestCase):
    def test_team_points_signal(self):
        values = [112, 98, 121, 105, 118, 99, 124, 110, 116, 108,
                  119, 102, 115, 111, 120, 107, 113, 109, 117, 114]
        signal = frequency_signal(values, line=109.5, side="over")
        self.assertEqual(signal["windows"][20]["sample"], 20)
        self.assertEqual(signal["windows"][5]["hits"], 3)
        self.assertGreater(signal["target_odds"],
                           signal["min_fair_odds"])
        self.assertIn("no es alerta", signal["note_es"])

    def test_football_btts_signal_and_small_sample(self):
        signal = frequency_signal([1, 1, 0, 1, 1, 1, 0, 1, 1, 1],
                                  line=0.5, side="over")
        self.assertEqual(signal["windows"][10]["hits"], 8)
        # Suavizada: 8/10 no se vende como 80 % seguro.
        self.assertLess(signal["smoothed_probability"], 0.80)
        self.assertIsNone(frequency_signal([1, 0, 1], line=0.5))


class DeclaredCoverageTest(unittest.TestCase):
    def _db(self):
        conn = sqlite3.connect(":memory:")
        conn.execute(
            "CREATE TABLE evaluations (id INTEGER, created_at TEXT,"
            " fixture_id TEXT, market TEXT, outcome TEXT,"
            " competition TEXT, competition_id TEXT, sport TEXT,"
            " market_family TEXT, status TEXT, reason TEXT,"
            " player TEXT, line REAL, side TEXT, result TEXT,"
            " fair_probability REAL, candidate_odds REAL, ev REAL,"
            " reference_label TEXT, clv REAL, closing_odds REAL)")
        conn.execute(
            "CREATE TABLE oddspapi_usage (month TEXT, requests INTEGER)")
        rows = [
            (1, "2026-12-16", "f1", "Triples", "J Más de 0,5", "NBA",
             "nba", "basketball", "prop:player_threes", "sin valor",
             "ni el modelo ni la frecuencia ven valor", "J", 0.5,
             "over", "lost", 0.50, 1.90, -0.05, "modelo", None, None),
            (2, "2026-12-16", "f1", "Triples", "J Menos de 0,5", "NBA",
             "nba", "basketball", "prop:player_threes", "alerta",
             "frecuencia", "J", 0.5, "under", "won", 0.55, 1.98,
             0.09, "modelo", None, None),
            (3, "2026-12-16", "f2", "Más/menos 2,5", "Más de 2,5",
             "LaLiga", "laliga", "football", "totals", "sin valor",
             "cuota", None, 2.5, None, "won", 0.52, 1.90, -0.01,
             "Pinnacle", None, None),
        ]
        conn.executemany(
            "INSERT INTO evaluations VALUES (" + ",".join("?"*21) + ")", rows)
        return conn

    def test_declared_zero_coverage_visible(self):
        audit = build_audit(self._db())
        declared = audit["coverage"]["declared"]
        # Las 8 de fútbol y las 5 props siempre declaradas.
        self.assertEqual(len(declared["football_competitions"]), 8)
        self.assertEqual(len(declared["nba_prop_markets"]), 5)
        self.assertEqual(
            declared["football_competitions"]["Ligue 1"]
            ["sides_evaluated"], 0)
        self.assertIn(
            "sin evaluaciones",
            declared["football_competitions"]["Champions League"]
            ["declared_status"])
        self.assertIn(
            "ciego",
            declared["nba_prop_markets"]["player_assists"]
            ["declared_status"])
        text = format_audit_es(audit)
        self.assertIn("Props NBA ciegas", text)
        self.assertIn("player_points", text)

    def test_calibration_by_market_side_and_sport(self):
        audit = build_audit(self._db())
        by_market = audit["calibration_by_market"]
        over = by_market["prop:player_threes:over"]
        under = by_market["prop:player_threes:under"]
        self.assertEqual(over["hit_rate"], 0.0)
        self.assertEqual(over["calibration_gap"], -0.5)
        self.assertEqual(under["hit_rate"], 1.0)
        # Totals de fútbol separados de los de NBA.
        self.assertEqual(by_market["football:totals"]["n_closed"], 1)
        self.assertEqual(by_market["basketball:totals"]["n_closed"], 0)
        self.assertEqual(
            by_market["prop:player_points:over"]["n_closed"], 0)


if __name__ == "__main__":
    unittest.main()
