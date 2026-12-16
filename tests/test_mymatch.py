"""Combinadas MyMatch: método conservador, sin cuota inventada."""
import json
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path

from bot.mymatch import (MyMatchConfig, build_candidate,
                         compatibility_issues, conservative_probability,
                         export_mymatch, format_mymatch_es, generate,
                         is_combinable, joint_estimate, leg_options,
                         window_canary)
from bot.pagina_github import _seccion_mymatch


def _log(points=20, rebounds=8, assists=6, threes=2, minutes=32, n=24):
    return [{
        "date": f"2026-12-{max(1, 15 - (n - i) // 3):02d}T00:00Z",
        "minutes": minutes,
        "player_points": points + (i % 3) - 1,
        "player_rebounds": rebounds + (i % 2),
        "player_assists": assists,
        "player_threes": threes,
        "player_points_rebounds_assists": points + rebounds + assists,
    } for i in range(n)]


def _player(name, team, pid):
    return {"player": name, "player_id": pid, "team": team,
            "minutes": 32.0, "points": 20.0, "rebounds": 8.0,
            "assists": 6.0, "threes": 2.0, "games": 24.0}


class FakeEspn:
    def scoreboard(self, on_date):
        return [{
            "game_id": "1", "state": "pre",
            "start_utc": "2026-12-17T01:00Z",
            "away": {"team": "AAA", "team_name": "A Team"},
            "home": {"team": "BBB", "team_name": "B Team"},
        }, {
            "game_id": "2", "state": "pre",  # fuera de ventana (>07:00)
            "start_utc": "2026-12-17T09:00Z",
            "away": {"team": "AAA", "team_name": "A Team"},
            "home": {"team": "BBB", "team_name": "B Team"},
        }]

    def player_per_game_stats(self, limit=1000, qualified=False):
        return ([_player(f"A{i}", "AAA", f"a{i}") for i in range(5)]
                + [_player(f"B{i}", "BBB", f"b{i}") for i in range(5)]
                + [_player("Lesionado", "AAA", "ax")])

    def injuries(self):
        return [{"player": "Lesionado", "team": "A Team",
                 "status": "Out", "detail": "Knee"}]

    def player_gamelog(self, athlete_id):
        return _log()


class MyMatchTest(unittest.TestCase):
    def test_ventana_canary_hoy_madrugada(self):
        start, end = window_canary(
            datetime(2026, 12, 16, 21, 0, tzinfo=timezone.utc))
        self.assertEqual(start.isoformat(), "2026-12-16T00:00:00+00:00")
        self.assertEqual(end.isoformat(), "2026-12-17T07:00:00+00:00")

    def test_probabilidad_suavizada_no_bruta(self):
        perfecta = conservative_probability(5, 5, 10, 10, 20, 20)
        self.assertLess(perfecta, 0.95)
        self.assertGreater(perfecta, 0.90)
        justa = conservative_probability(4, 5, 8, 10, 17, 20)
        self.assertLess(justa, 0.85)  # 17/20 no se vende como 85% pelado

    def test_conjunta_con_descuento_y_cuota_minima(self):
        est = joint_estimate([0.9, 0.9, 0.9, 0.9])
        self.assertAlmostEqual(est["joint_product_reference"], 0.6561)
        self.assertLess(est["joint_probability"],
                        est["joint_product_reference"])
        self.assertLessEqual(est["joint_range"][0],
                             est["joint_probability"])
        self.assertGreaterEqual(est["joint_range"][1],
                                est["joint_probability"])
        self.assertAlmostEqual(est["min_fair_odds"],
                               round(1 / est["joint_probability"], 2))

    def test_pata_exige_frecuencia_y_sin_lesion(self):
        cfg = MyMatchConfig()
        legs = leg_options(_player("A0", "AAA", "a0"), _log(), None, cfg)
        self.assertTrue(legs)
        for leg in legs:
            self.assertGreaterEqual(leg["freq20"]["pct"], 0.85)
            self.assertGreaterEqual(leg["freq10"]["pct"], 0.80)
            self.assertEqual(leg["direction"], "over")
            self.assertEqual(len(leg["last_values"]), 10)
        self.assertEqual(
            leg_options(_player("X", "AAA", "x"), _log(), "Out", cfg), [])
        flojo = _log(points=6, rebounds=3, assists=2, threes=0)
        self.assertEqual(
            leg_options(_player("Y", "AAA", "y"), flojo, None, cfg), [])

    def test_genera_candidata_mismo_partido_sin_cuota_inventada(self):
        payload = generate(
            FakeEspn(),
            now=datetime(2026, 12, 16, 21, 0, tzinfo=timezone.utc))
        self.assertEqual(payload["games_considered"], 1)
        self.assertEqual(len(payload["candidates"]), 1)
        cand = payload["candidates"][0]
        self.assertTrue(3 <= len(cand["legs"]) <= 5)
        self.assertEqual({l["team"] for l in cand["legs"]}, {"AAA", "BBB"})
        self.assertEqual(
            len({l["player"] for l in cand["legs"]}), len(cand["legs"]))
        self.assertNotIn("Lesionado",
                         [l["player"] for l in cand["legs"]])
        self.assertTrue(cand["combinable"])
        self.assertTrue(all(l["stat"] in {"player_points",
                                          "player_rebounds",
                                          "player_assists"}
                            for l in cand["legs"]))
        self.assertIsNone(cand["winamax_odds"])  # no se inventa
        self.assertEqual(cand["target_odds"], 1.50)
        self.assertIn("weakest_leg", cand)
        self.assertTrue(cand["warnings"])
        texto = format_mymatch_es(payload)
        self.assertIn("comprobar", texto.lower())
        self.assertIn("Winamax", texto)
        with tempfile.TemporaryDirectory() as d:
            path = export_mymatch(payload, Path(d) / "mymatch.json")
            data = json.loads(path.read_text(encoding="utf-8"))
        for key in ("generated_at", "method_note", "risk_note",
                    "candidates"):
            self.assertIn(key, data)
        leg = data["candidates"][0]["legs"][0]
        for key in ("player", "team", "stat", "line", "direction",
                    "freq5", "freq10", "freq20", "last_values",
                    "minutes", "prob"):
            self.assertIn(key, leg)

    def test_compatibilidad_pra_triples_y_mismo_jugador_fuera(self):
        base = {"player": "A", "player_id": "a", "direction": "over"}
        pra = [{**base, "stat": "player_points_rebounds_assists"},
               {"player": "B", "player_id": "b", "direction": "over",
                "stat": "player_rebounds"}]
        self.assertFalse(is_combinable(pra))
        self.assertTrue(any("no se combina" in i
                            for i in compatibility_issues(pra)))
        triples = [{**base, "stat": "player_threes"},
                   {"player": "B", "player_id": "b", "direction": "over",
                    "stat": "player_points"}]
        self.assertFalse(is_combinable(triples))
        mismo = [{**base, "stat": "player_points"},
                 {**base, "stat": "player_rebounds"}]
        self.assertFalse(is_combinable(mismo))
        ok = [{**base, "stat": "player_points"},
              {"player": "B", "player_id": "b", "direction": "over",
               "stat": "player_rebounds"},
              {"player": "C", "player_id": "c", "direction": "over",
               "stat": "player_assists"}]
        self.assertTrue(is_combinable(ok))
        legs = leg_options(_player("A0", "AAA", "a0"), _log(), None,
                           MyMatchConfig())
        self.assertTrue(legs)
        self.assertFalse({l["stat"] for l in legs} & {
            "player_points_rebounds_assists", "player_threes"})

    def test_sin_patas_no_se_fuerza(self):
        game = {"start_utc": "2026-12-17T01:00:00+00:00",
                "away": {"team": "AAA", "team_name": "A"},
                "home": {"team": "BBB", "team_name": "B"}}
        self.assertIsNone(build_candidate(game, [], MyMatchConfig()))

    def test_seccion_pagina_mymatch_caducidad_viva(self):
        payload = generate(
            FakeEspn(),
            now=datetime(2026, 12, 16, 21, 0, tzinfo=timezone.utc))
        html = _seccion_mymatch(payload)
        self.assertIn('data-vigente="1"', html)
        self.assertIn("cuota mínima", html)
        self.assertIn("no viene", html)
        self.assertNotIn("<details open", html)  # sin scroll largo


if __name__ == "__main__":
    unittest.main()
