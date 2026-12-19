import tempfile
import unittest
from pathlib import Path

from bot.daily_cache import archive_snapshot
from bot.prop_backtest import walk_forward
from bot.prop_model import (PropContext, calibrated_probabilities,
                            project_prop_v2)


def games(n=25, stat="player_rebounds", value=8.0, minutes=30.0):
    return [{"date": f"2026-12-{i + 1:02d}T00:00Z", "minutes": minutes,
             stat: value} for i in range(n)]


class TestPropModelV2(unittest.TestCase):
    def test_context_moves_mean_but_shrunk(self):
        base, _ = project_prop_v2(
            stat="player_points", season_mean=20, season_minutes=30,
            recent_games=games(stat="player_points", value=20))
        ctx, _ = project_prop_v2(
            stat="player_points", season_mean=20, season_minutes=30,
            recent_games=games(stat="player_points", value=20),
            context=PropContext(game_pace=110, league_pace=100,
                                opponent_factor=1.18, is_home=True,
                                rest_days=2))
        self.assertGreater(ctx.mean, base.mean)
        # Encogido: ni ritmo +10 % ni rival +18 % entran enteros.
        self.assertLess(ctx.mean, base.mean * 1.10)
        self.assertGreater(ctx.factors["rival"], 1.0)

    def test_recent_role_change_moves_minutes(self):
        recent = games(20) + games(5, minutes=36)
        _, minutes = project_prop_v2(
            stat="player_rebounds", season_mean=8, season_minutes=30,
            recent_games=recent)
        self.assertGreater(minutes, 30)

    def test_calibrated_less_extreme_and_coherent(self):
        p_over, p_under, p_push = calibrated_probabilities(
            30, 5, 20.5, "player_points")
        self.assertAlmostEqual(p_over + p_under + p_push, 1.0)
        self.assertLess(p_over, 0.99)

    def test_walk_forward_synthetic(self):
        players = [games(30, value=float(6 + i % 5)) for i in range(3)]
        result = walk_forward(players)
        self.assertEqual(result["player_rebounds"]["v2"]["n"], 30)
        self.assertIn("_pooled", result)

    def test_clippers_alias_gets_context(self):
        # DunkAPI: «LA Clippers»; PulseScore: «Los Angeles
        # Clippers». Sin alias, ritmo/rival/localía eran 1,0.
        from datetime import datetime, timezone

        from bot.oddspapi_scan import OddsPapiScanner
        scanner = object.__new__(OddsPapiScanner)
        scanner.now = datetime(2026, 12, 18, 19, 0,
                               tzinfo=timezone.utc)
        mia = {"display_name": "Miami Heat", "abbrev": "MIA",
               "pace": 103.9, "def_rating": 112.0}
        lac = {"display_name": "LA Clippers", "abbrev": "LAC",
               "pace": 101.3, "def_rating": 113.5}
        scanner._team_context_cache = {
            "miami heat": mia, "mia": mia,
            "la clippers": lac, "lac": lac}
        ctx = scanner._prop_context_for(
            {"participant1Name": "Miami Heat",
             "participant2Name": "Los Angeles Clippers",
             "_start": datetime(2026, 12, 19, 1, 10,
                                tzinfo=timezone.utc)},
            {"team": "LAC"}, "player_points_rebounds_assists",
            [{"date": "2026-12-17T00:00:00+00:00"}])
        self.assertIs(ctx.is_home, False)
        self.assertIsNotNone(ctx.game_pace)
        self.assertIsNotNone(ctx.opponent_factor)

    def test_archive_snapshot_once_per_day(self):
        with tempfile.TemporaryDirectory() as tmp:
            first = archive_snapshot(Path(tmp), "x", "{}", "2026-12-18T00:00")
            second = archive_snapshot(Path(tmp), "x", '{"a":1}',
                                      "2026-12-18T12:00")
            self.assertEqual(first, second)
            self.assertEqual(first.read_text(), "{}")


if __name__ == "__main__":
    unittest.main()
