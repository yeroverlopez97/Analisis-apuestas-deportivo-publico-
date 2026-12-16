"""Tests de la segunda fase de fútbol (sin red ni clave).

Backtest walk-forward del modelo en sombra, veto suave en
precisión, cierre de evaluaciones con resultado y partidos por
temporada ESPN con transporte falso.
"""
import json
import tempfile
import unittest
from datetime import date
from pathlib import Path

from bot.espn_football import EspnFootballClient
from bot.football_backtest import (
    BacktestParams, grid_search, walk_forward,
)
from bot.football_shadow import FootballShadowModel
from bot.precision import classify_game_pick
from bot.storage import (
    close_football_evaluations, connect, evaluation_calibration,
    football_selection_result, record_evaluations,
    EvaluatedSelection,
)


def match(home, away, hg, ag, day, competition_id="laliga",
          state="post"):
    return {
        "event_id": f"{home}-{away}-{day}",
        "competition_id": competition_id, "season_year": 2026,
        "start_utc": f"2026-09-{day:02d}T20:00Z", "state": state,
        "home": {"team": home, "score": hg},
        "away": {"team": away, "score": ag},
    }


def synthetic_league(rounds=14):
    """Liga sintética: Fuerte golea, Débil encaja, Medio empata."""
    matches, day = [], 1
    teams = ["Fuerte", "Medio", "Débil", "Otro"]
    scores = {("Fuerte", "Débil"): (4, 0), ("Débil", "Fuerte"): (0, 3),
              ("Fuerte", "Medio"): (2, 0), ("Medio", "Fuerte"): (0, 2),
              ("Fuerte", "Otro"): (3, 1), ("Otro", "Fuerte"): (1, 3),
              ("Medio", "Débil"): (2, 0), ("Débil", "Medio"): (0, 1),
              ("Medio", "Otro"): (1, 1), ("Otro", "Medio"): (1, 1),
              ("Débil", "Otro"): (0, 2), ("Otro", "Débil"): (2, 0)}
    for _ in range(rounds):
        for (home, away), (hg, ag) in scores.items():
            matches.append(match(home, away, hg, ag, min(day, 28)))
            day += 1
    for i, m in enumerate(matches):  # orden temporal estricto
        m["start_utc"] = f"2026-{(i // 28) + 1:02d}-{(i % 28) + 1:02d}T20:00Z"
    return matches


class TestWalkForward(unittest.TestCase):
    def test_predicts_only_after_warmup_and_beats_baseline(self):
        matches = synthetic_league()
        params = BacktestParams(shrink_k=5.0, rho=-0.10,
                                min_prior_matches=5)
        model = walk_forward(matches, params)
        baseline = walk_forward(matches, params, use_teams=False)
        self.assertGreater(model.matches_predicted, 50)
        self.assertLess(model.matches_predicted, model.matches_seen)
        # Con equipos tan distintos, saber quién juega debe ganar
        # de calle a la media de liga en 1X2 y totales.
        self.assertLess(model.one_x_two.mean_log_loss,
                        baseline.one_x_two.mean_log_loss)
        self.assertLess(model.totals[2.5].mean_log_loss,
                        baseline.totals[2.5].mean_log_loss)
        self.assertGreater(model.favourite_accuracy, 0.7)
        summary = model.summary()
        self.assertEqual(summary["matches_predicted"],
                         model.matches_predicted)
        self.assertIn("2.5", summary["totals"])

    def test_no_future_leakage_first_matches_not_predicted(self):
        matches = synthetic_league(rounds=2)
        result = walk_forward(
            matches, BacktestParams(min_prior_matches=5))
        # Con 2 vueltas nadie llega a 5 partidos previos a tiempo
        # de predecir casi nada: el calentamiento manda.
        self.assertLess(result.matches_predicted, 10)

    def test_grid_search_orders_by_combined_log_loss(self):
        ranked = grid_search(
            synthetic_league(rounds=8),
            shrink_values=(2.0, 20.0), lambda_shrink_values=(1.0,),
            rho_values=(0.0, -0.10))
        self.assertEqual(len(ranked), 4)
        combined = [
            r.one_x_two.mean_log_loss + r.both_teams_score.mean_log_loss
            + sum(s.mean_log_loss for s in r.totals.values())
            for r in ranked]
        self.assertEqual(combined, sorted(combined))


class TestModelVeto(unittest.TestCase):
    def test_veto_downgrades_alert_to_observation(self):
        # EV sharp de alerta, pero el modelo da 40 % a algo que la
        # cuota exige al 52,6 %: contradicción con margen.
        assessment = classify_game_pick(
            ev=0.06, odds=1.90, fair_probability=0.558,
            reference_count=2, reference_spread=0.01,
            minutes_to_start=300, model_probability=0.40)
        self.assertEqual(assessment.status, "cerca")
        self.assertIn("modelo de goles no lo respalda",
                      assessment.reason_es)

    def test_model_confirmation_keeps_alert_and_adds_reason(self):
        assessment = classify_game_pick(
            ev=0.06, odds=1.90, fair_probability=0.558,
            reference_count=2, reference_spread=0.01,
            minutes_to_start=300, model_probability=0.57)
        self.assertEqual(assessment.status, "alerta")
        self.assertIn("modelo de goles también lo ve",
                      assessment.reason_es)

    def test_model_never_promotes_without_sharp_ev(self):
        # El modelo enamorado no crea alerta si el EV sharp es flojo.
        assessment = classify_game_pick(
            ev=0.01, odds=1.90, fair_probability=0.532,
            reference_count=2, reference_spread=0.01,
            minutes_to_start=300, model_probability=0.80)
        self.assertEqual(assessment.status, "cerca")
        assessment = classify_game_pick(
            ev=-0.05, odds=1.90, fair_probability=0.50,
            reference_count=2, reference_spread=0.01,
            minutes_to_start=300, model_probability=0.80)
        self.assertEqual(assessment.status, "sin valor")

    def test_small_disagreement_does_not_veto(self):
        assessment = classify_game_pick(
            ev=0.06, odds=1.90, fair_probability=0.558,
            reference_count=2, reference_spread=0.01,
            minutes_to_start=300, model_probability=0.50)
        self.assertEqual(assessment.status, "alerta")


class FakeSeasonClient:
    def __init__(self, matches):
        self.matches = matches
        self.calls = 0

    def season_matches(self, competition_id, season_year):
        self.calls += 1
        return self.matches


class TestShadowModel(unittest.TestCase):
    def test_probability_for_totals_and_btts(self):
        model = FootballShadowModel(
            FakeSeasonClient(synthetic_league()),
            today=date(2026, 12, 13))
        over = model.probability(
            competition_id="laliga", home_team="Fuerte",
            away_team="Débil", market_family="totals",
            outcome="Más de 2,5 goles")
        under = model.probability(
            competition_id="laliga", home_team="Fuerte",
            away_team="Débil", market_family="totals",
            outcome="Menos de 2,5 goles")
        btts_no = model.probability(
            competition_id="laliga", home_team="Fuerte",
            away_team="Débil", market_family="both_teams_score",
            outcome="No")
        self.assertIsNotNone(over)
        self.assertAlmostEqual(over + under, 1.0, places=9)
        self.assertGreater(over, 0.5)       # Fuerte golea a Débil
        self.assertGreater(btts_no, 0.5)    # Débil casi no marca

    def test_unknown_team_or_market_returns_none(self):
        model = FootballShadowModel(
            FakeSeasonClient(synthetic_league()),
            today=date(2026, 12, 13))
        self.assertIsNone(model.probability(
            competition_id="laliga", home_team="Inexistente",
            away_team="Débil", market_family="totals",
            outcome="Más de 2,5 goles"))
        self.assertIsNone(model.probability(
            competition_id="laliga", home_team="Fuerte",
            away_team="Débil", market_family="1x2", outcome="Fuerte"))
        self.assertIsNone(model.probability(
            competition_id="nba", home_team="Fuerte",
            away_team="Débil", market_family="totals",
            outcome="Más de 2,5 goles"))


class TestClosingEvaluations(unittest.TestCase):
    def test_selection_result_parsing(self):
        self.assertEqual(football_selection_result(
            "totals", "Más/menos 2,5 goles", "Más de 2,5 goles",
            "A", "B", 2, 1), "won")
        self.assertEqual(football_selection_result(
            "totals", "Más/menos 2,5 goles", "Menos de 2,5 goles",
            "A", "B", 2, 1), "lost")
        self.assertEqual(football_selection_result(
            "both_teams_score", "Ambos marcan", "Sí",
            "A", "B", 1, 0), "lost")
        self.assertEqual(football_selection_result(
            "1x2", "1X2", "Empate", "A", "B", 1, 1), "won")
        self.assertEqual(football_selection_result(
            "1x2", "1X2", "Atlético Madrid", "Atlético de Madrid",
            "Valencia", 2, 0), "won")
        self.assertEqual(football_selection_result(
            "spreads", "Hándicap asiático", "Valencia +1,5",
            "Atlético de Madrid", "Valencia", 2, 0), "lost")
        self.assertIsNone(football_selection_result(
            "corners", "Córners", "Más de 9,5", "A", "B", 1, 0))

    def test_close_and_calibration(self):
        conn = connect(":memory:")
        evaluations = [
            EvaluatedSelection(
                fixture_id="fx1", competition="LaLiga",
                competition_id="laliga", sport="football",
                event="Atlético Madrid vs Valencia",
                market="Más/menos 2,5 goles", market_family="totals",
                outcome="Más de 2,5 goles", candidate_odds=1.90,
                fair_probability=0.55, ev=0.045, status="alerta",
                start_time="2026-12-13T13:00:00+00:00"),
            EvaluatedSelection(
                fixture_id="fx1", competition="LaLiga",
                competition_id="laliga", sport="football",
                event="Atlético Madrid vs Valencia",
                market="Ambos marcan", market_family="both_teams_score",
                outcome="Sí", candidate_odds=1.80,
                fair_probability=0.57, ev=0.026, status="cerca",
                start_time="2026-12-13T13:00:00+00:00"),
            EvaluatedSelection(
                fixture_id="fx2", competition="LaLiga",
                competition_id="laliga", sport="football",
                event="Equipo Sin Partido vs Otro",
                market="Más/menos 2,5 goles", market_family="totals",
                outcome="Más de 2,5 goles", candidate_odds=1.90,
                fair_probability=0.55, ev=0.045, status="alerta"),
        ]
        record_evaluations(conn, evaluations, source="scan")
        played = [match("Atlético de Madrid", "Valencia", 2, 1, 13)]
        played[0]["start_utc"] = "2026-12-13T13:00Z"
        stats = close_football_evaluations(conn, played)
        self.assertEqual(stats["closed"], 2)
        self.assertEqual(stats["unmatched"], 1)
        rows = evaluation_calibration(conn)
        self.assertEqual(sum(r["n"] for r in rows), 2)
        totals = next(r for r in rows if r["market_family"] == "totals")
        self.assertEqual(totals["hit_rate"], 1.0)
        self.assertAlmostEqual(totals["roi_per_unit"], 0.90)
        # Cerrar otra vez no duplica ni reescribe.
        again = close_football_evaluations(conn, played)
        self.assertEqual(again["closed"], 0)


SEASON_PAYLOAD = {"events": [
    {"id": "1", "date": "2026-08-15T19:00Z",
     "season": {"year": 2026, "slug": "2026-27-laliga"},
     "status": {"type": {"state": "post", "shortDetail": "FT"}},
     "competitions": [{"competitors": [
         {"homeAway": "home", "score": "3",
          "team": {"id": "83", "displayName": "Barcelona"}},
         {"homeAway": "away", "score": "1",
          "team": {"id": "86", "displayName": "Real Madrid"}}]}]},
    {"id": "2", "date": "2026-05-20T19:00Z",
     "season": {"year": 2025, "slug": "2025-26-laliga"},
     "status": {"type": {"state": "post", "shortDetail": "FT"}},
     "competitions": [{"competitors": [
         {"homeAway": "home", "score": "0",
          "team": {"id": "83", "displayName": "Barcelona"}},
         {"homeAway": "away", "score": "0",
          "team": {"id": "86", "displayName": "Real Madrid"}}]}]},
]}


class TestSeasonMatches(unittest.TestCase):
    def test_filters_by_season_year_across_calendar_years(self):
        calls = []

        def transport(url, headers, timeout):
            calls.append(url)
            return 200, json.dumps(SEASON_PAYLOAD).encode()

        with tempfile.TemporaryDirectory() as tmp:
            client = EspnFootballClient(
                cache_dir=Path(tmp), transport=transport,
                today=date(2026, 12, 13))
            matches = client.season_matches("laliga", 2026)
        # Pide los dos años naturales y se queda con la temporada.
        self.assertEqual(len(calls), 2)
        self.assertIn("dates=2026", calls[0])
        self.assertIn("dates=2027", calls[1])
        self.assertEqual(len(matches), 1)
        self.assertEqual(matches[0]["season_year"], 2026)
        self.assertEqual(matches[0]["home"]["score"], 3)


if __name__ == "__main__":
    unittest.main()
