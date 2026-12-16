"""Tests de mercados de jugador NBA (proyección, EV, alerta, demo)."""
import unittest

from bot.config import load_config
from bot.odds_api import demo_alerts
from bot.player_props import (
    demo_player_alerts,
    evaluate_player_prop,
    line_probabilities,
    project_player_stat,
    prop_expected_value,
)
from bot.storage import connect, insert_alert, list_alerts
from bot.telegram import format_alert_es


class TestConfigPlayerMarkets(unittest.TestCase):
    def test_nba_player_markets_in_config(self):
        config = load_config()
        nba = next(c for c in config["competitions"] if c["name"] == "NBA")
        # Ganador/hándicap/total siguen siendo los mercados principales.
        self.assertEqual(nba["markets"], ["winner", "point_spread", "total_points"])
        keys = [m["key"] for m in nba["player_markets"]]
        for expected in ("player_points", "player_rebounds", "player_assists",
                         "player_threes", "player_points_rebounds_assists"):
            self.assertIn(expected, keys)
        self.assertTrue(all(m["label_es"] for m in nba["player_markets"]))
        self.assertTrue(config["nba_player_props"]["enabled"])


class TestProjection(unittest.TestCase):
    def test_minutes_and_context_move_mean(self):
        base = project_player_stat(
            stat="player_points", recent_per_game=20.0, recent_minutes=30.0,
            expected_minutes=30.0)
        self.assertAlmostEqual(base.mean, 20.0)
        more_minutes = project_player_stat(
            stat="player_points", recent_per_game=20.0, recent_minutes=30.0,
            expected_minutes=36.0, game_pace=105.0, opponent_factor=1.10,
            is_home=True, rest_days=2)
        self.assertGreater(more_minutes.mean, 24.0)
        tired_away = project_player_stat(
            stat="player_points", recent_per_game=20.0, recent_minutes=30.0,
            expected_minutes=30.0, is_home=False, rest_days=0)
        self.assertLess(tired_away.mean, 20.0)

    def test_sd_default_and_from_recent(self):
        default = project_player_stat(
            stat="player_assists", recent_per_game=8.0, recent_minutes=32.0,
            expected_minutes=32.0)
        self.assertAlmostEqual(default.sd, 8.0 * 0.50)  # CV asistencias, mejora 2
        with_sd = project_player_stat(
            stat="player_assists", recent_per_game=8.0, recent_minutes=32.0,
            expected_minutes=32.0, recent_sd=3.0)
        self.assertAlmostEqual(with_sd.sd, 3.0)

    def test_invalid_inputs(self):
        with self.assertRaises(ValueError):
            project_player_stat(stat="player_blocks", recent_per_game=1.0,
                                recent_minutes=30.0, expected_minutes=30.0)
        with self.assertRaises(ValueError):
            project_player_stat(stat="player_points", recent_per_game=20.0,
                                recent_minutes=0.0, expected_minutes=30.0)


class TestLineProbabilities(unittest.TestCase):
    def test_half_line_no_push_and_sums_to_one(self):
        p_over, p_under, p_push = line_probabilities(25.0, 8.0, 24.5)
        self.assertAlmostEqual(p_over + p_under + p_push, 1.0)
        self.assertAlmostEqual(p_push, 0.0, places=6)
        self.assertGreater(p_over, 0.5)

    def test_integer_line_has_push(self):
        p_over, p_under, p_push = line_probabilities(25.0, 8.0, 25.0)
        self.assertGreater(p_push, 0.0)
        self.assertAlmostEqual(p_over + p_under + p_push, 1.0)

    def test_ev_with_push(self):
        # 50 % ganar a 2.00, 10 % empate (devuelve), 40 % perder.
        self.assertAlmostEqual(prop_expected_value(0.5, 0.1, 2.0), 0.1)


class TestPlayerAlerts(unittest.TestCase):
    def _projection(self):
        return project_player_stat(
            stat="player_rebounds", recent_per_game=10.0, recent_minutes=32.0,
            expected_minutes=32.0)

    def test_alert_only_above_threshold(self):
        alerts = evaluate_player_prop(
            player="Jugador X", team="Equipo X", event="X vs Y",
            stat="player_rebounds", line=9.5, projection=self._projection(),
            candidate_odds_by_bookmaker={
                "Casa A": {"over": 2.10, "under": 1.70},
                "Casa B": {"over": 1.80, "under": 2.00},
            },
            ev_threshold=0.03, source="demo", is_demo=True)
        self.assertEqual(len(alerts), 1)
        alert = alerts[0]
        self.assertEqual(alert.bookmaker, "Casa A")
        self.assertEqual(alert.side, "over")
        self.assertEqual(alert.market, "Rebotes del jugador")
        self.assertIn("Más de 9,5 rebotes", alert.outcome)
        self.assertGreaterEqual(alert.ev, 0.03)
        self.assertAlmostEqual(alert.projection_mean, 10.0)

    def test_telegram_format_and_storage(self):
        alerts = demo_player_alerts()
        self.assertTrue(alerts)
        alert = alerts[0]
        text = format_alert_es(alert)
        for fragment in ("DEMO FICTICIO", "Jugador:", "Puntos del jugador",
                         "Más de 24,5 puntos", "Proyección del modelo",
                         "Probabilidad estimada", "EV:"):
            self.assertIn(fragment, text)
        conn = connect(":memory:")
        insert_alert(conn, alert)
        row = list_alerts(conn)[0]
        self.assertEqual(row["player"], alert.player)
        self.assertEqual(row["side"], "over")
        self.assertAlmostEqual(row["line"], 24.5)
        self.assertGreater(row["projection_mean"], 24.5)

    def test_demo_includes_player_alert_labelled(self):
        alerts = demo_alerts()
        player_alerts = [a for a in alerts if a.player]
        self.assertTrue(player_alerts)
        self.assertTrue(all(a.is_demo and "DEMO" in a.describe_es()
                            for a in player_alerts))


if __name__ == "__main__":
    unittest.main()
