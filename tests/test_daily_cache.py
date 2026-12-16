import tempfile, unittest
from datetime import date
from pathlib import Path
from bot.daily_cache import prune_daily_cache

class DailyCacheTests(unittest.TestCase):
    def test_prunes_old_daily_files_only(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            for name in ("2026-12-16-aaa.json", "2026-12-15-bbb.json",
                         "2026-12-14-ccc.json", "2026-12-13-ddd.json",
                         "catalog.json", "2026-12-13-notas.txt",
                         "2026-13-40-eee.json"):
                (base / name).write_text("{}")
            removed = prune_daily_cache(base, date(2026, 12, 16))
            self.assertEqual(removed, 2)
            left = sorted(p.name for p in base.iterdir())
            self.assertEqual(left, ["2026-12-13-notas.txt",
                                    "2026-12-15-bbb.json",
                                    "2026-12-16-aaa.json",
                                    "2026-13-40-eee.json",
                                    "catalog.json"])
    def test_missing_dir_is_noop(self):
        self.assertEqual(
            prune_daily_cache(Path("/no/existe"), date(2026, 12, 16)), 0)

if __name__ == "__main__":
    unittest.main()
