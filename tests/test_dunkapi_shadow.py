import json, tempfile, unittest
from datetime import datetime, timezone
from pathlib import Path
from bot.dunkapi_shadow import refresh_dunkapi

class DunkapiShadowTest(unittest.TestCase):
    def test_refresh_and_cache_guard(self):
        calls = []
        def fake(tool, body):
            calls.append(tool)
            rows = {"get_injuries": [{"name": "X", "status": "Out"}],
                    "get_starting_lineups": [{"team": "BOS"}],
                    "get_team_stats": [{"team": "BOS", "pace": 99.0}]}[tool]
            key = {"get_injuries": "injuries", "get_starting_lineups": "lineups",
                   "get_team_stats": "teams"}[tool]
            return {"meta": {"x-credits-remaining": "487"},
                    "data": {"data": {key: rows}}}
        with tempfile.TemporaryDirectory() as td:
            now = datetime(2026, 12, 16, tzinfo=timezone.utc)
            path, ctx, spent = refresh_dunkapi(Path(td), now=now, caller=fake)
            self.assertEqual(spent, 9)
            self.assertEqual(ctx["credits_remaining"], 487)
            self.assertEqual(len(ctx["injuries"]), 1)
            self.assertTrue(path.exists())
            _, _, spent2 = refresh_dunkapi(Path(td), now=now, caller=fake)
            self.assertEqual(spent2, 0)
            self.assertEqual(len(calls), 3)
if __name__ == "__main__":
    unittest.main()
