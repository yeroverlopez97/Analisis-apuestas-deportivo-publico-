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
                         window_canary, WINAMAX_LADDERS)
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
        if athlete_id[-1] in "234":
            # Patas algo menos seguras (prob. ~84-87%): con solo
            # patas ~93% ni 5 patas llegan a cuota estimada >1,50.
            log = _log(points=18, rebounds=7, assists=5)
            for i, game in enumerate(log):
                if i % 7 == 3:
                    game["player_points"] = 12
                    game["player_rebounds"] = 4
                    game["player_assists"] = 2
            return log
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

    def test_recorte_calibrado_foto_real_139(self):
        # Foto real 2026-12-16: 3 patas, justa ~1,52, Winamax 1,39.
        est = joint_estimate([0.89, 0.87, 0.88])
        self.assertAlmostEqual(est["min_fair_odds"], 1.52, delta=0.03)
        self.assertAlmostEqual(est["estimated_winamax_odds"], 1.39,
                               delta=0.03)
        self.assertLess(est["ev_at_estimated_odds"], 0)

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
        flojo = _log(points=4, rebounds=2, assists=2, threes=0)
        self.assertEqual(
            leg_options(_player("Y", "AAA", "y"), flojo, None, cfg), [])

    def test_genera_candidata_mismo_partido_sin_cuota_inventada(self):
        payload = generate(
            FakeEspn(),
            now=datetime(2026, 12, 16, 21, 0, tzinfo=timezone.utc))
        self.assertEqual(payload["games_considered"], 1)
        self.assertEqual(len(payload["candidates"]), 1)
        cand = payload["candidates"][0]
        self.assertTrue(4 <= len(cand["legs"]) <= 5)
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
        self.assertIsNone(cand["winamax_odds"])  # real no inventada
        self.assertEqual(cand["target_odds"], 1.50)
        # Recalibrado 2026-12-16: apunta a estimada >1,50 (la foto
        # real con 3 patas pagaba 1,39) y avisa de que no es valor.
        self.assertGreater(cand["estimated_winamax_odds"], 1.50)
        self.assertLess(cand["estimated_winamax_odds"],
                        cand["min_fair_odds"])
        self.assertIn("no significa valor", cand["value_warning"])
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
        ok = [{**base, "stat": "player_points", "line": 14.5},
              {"player": "B", "player_id": "b", "direction": "over",
               "stat": "player_rebounds", "line": 4.5},
              {"player": "C", "player_id": "c", "direction": "over",
               "stat": "player_assists", "line": 2.5}]
        self.assertTrue(is_combinable(ok))
        legs = leg_options(_player("A0", "AAA", "a0"), _log(), None,
                           MyMatchConfig())
        self.assertTrue(legs)
        self.assertFalse({l["stat"] for l in legs} & {
            "player_points_rebounds_assists", "player_threes"})

    def test_solo_escalones_winamax_sin_lineas_intermedias(self):
        # Corrección 2026-12-16: Bane no tiene 12,5/16,5
        # puntos en MyMatch; los escalones son 14,5/19,5.
        self.assertEqual(WINAMAX_LADDERS["player_points"][:5],
                         (4.5, 9.5, 14.5, 19.5, 24.5))
        self.assertEqual(WINAMAX_LADDERS["player_rebounds"],
                         (2.5, 4.5, 6.5, 9.5, 12.5, 14.5))
        self.assertEqual(WINAMAX_LADDERS["player_assists"],
                         (2.5, 4.5, 6.5, 9.5, 12.5, 14.5))
        legs = leg_options(_player("Bane", "ORL", "bane"),
                           _log(points=20, rebounds=8, assists=6),
                           None, MyMatchConfig())
        self.assertTrue(legs)
        for leg in legs:
            self.assertIn(leg["line"], WINAMAX_LADDERS[leg["stat"]])
            self.assertNotIn(leg["line"], (12.5, 16.5, 3.5, 5.5))
            self.assertIn("Más de", leg["winamax_line_label"])
        inventada = [{"player": "Bane", "player_id": "b",
                      "direction": "over", "stat": "player_points",
                      "line": 16.5}]
        self.assertFalse(is_combinable(inventada))
        self.assertTrue(any("escalón" in i
                            for i in compatibility_issues(inventada)))
        payload = generate(
            FakeEspn(),
            now=datetime(2026, 12, 16, 21, 0, tzinfo=timezone.utc))
        for cand in payload["candidates"]:
            for leg in cand["legs"]:
                self.assertIn(leg["line"], WINAMAX_LADDERS[leg["stat"]])
        self.assertIn("14,5/19,5", payload["ladder_note"])
        html = _seccion_mymatch(payload)
        self.assertIn("Escalones exactos Winamax", html)
        self.assertIn("Más de", html)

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
        self.assertIn("cuota mínima justa", html)
        self.assertIn("estimada", html)
        self.assertIn("no es valor", html)
        self.assertNotIn("<details open", html)  # sin scroll largo


if __name__ == "__main__":
    unittest.main()

class CrossGameTest(unittest.TestCase):
    def test_combinada_entre_partidos_y_rachas(self):
        from bot.mymatch import build_cross_candidates, cross_leg_options
        cfg = MyMatchConfig()
        pools = []
        for gi in range(5):
            game = {"game_id": str(gi), "start_utc": "2026-12-17T01:00+00:00",
                    "away": {"team": f"A{gi}", "team_name": f"A{gi}"},
                    "home": {"team": f"B{gi}", "team_name": f"B{gi}"}}
            pool = []
            for pi in range(4):
                log = _log(points=16, rebounds=6, assists=5)
                for i, g in enumerate(log):
                    if i % 3 == 0:
                        g["player_points"] = 8; g["player_rebounds"] = 2
                        g["player_assists"] = 2
                pool.extend(cross_leg_options(
                    _player(f"P{gi}-{pi}", f"A{gi}", f"p{gi}{pi}"),
                    log, None, cfg))
            pools.append((game, pool))
        cands = build_cross_candidates(pools, cfg)
        self.assertTrue(cands)
        cand = cands[0]
        self.assertEqual(len(cand["legs"]), 4)
        self.assertEqual(len({l["event"] for l in cand["legs"]}), 4)
        self.assertGreater(cand["estimated_winamax_odds"], 2.5)
        self.assertLess(cand["ev_at_estimated_odds"], 0)
        self.assertIn("no significa valor", cand["value_warning"])
        for leg in cand["legs"]:
            self.assertIn("freq5", leg); self.assertIn("freq10", leg)
            self.assertIn("freq20", leg)


class RadarAllMarketsTest(unittest.TestCase):
    def test_radar_covers_five_markets_and_blind_balance(self):
        from bot.mymatch import RADAR_LINES, _check_in_winamax
        self.assertEqual(set(RADAR_LINES), {
            "player_points", "player_rebounds", "player_assists",
            "player_threes", "player_points_rebounds_assists"})
        def mk(stat):
            return {"player": "X", "team": "T", "stat": stat,
                    "stat_label": stat, "line": 9.5, "label_es": "x",
                    "winamax_line_label": "x",
                    "freq5": {"hits": 5, "sample": 5, "pct": 1.0},
                    "freq10": {"hits": 10, "sample": 10, "pct": 1.0},
                    "freq20": {"hits": 19, "sample": 20, "pct": 0.95},
                    "last_values": [], "mean20": 20, "minutes": {},
                    "injury_status": "sin parte ESPN", "prob": 0.85,
                    "fair_min_odds": 1.18, "odds_for_5pct_ev": 1.24,
                    "event": "A @ B", "start_time": None,
                    "market_reference": None, "governing_probability": 0.85,
                    "feed_blind_spot": True}
        streaks = [mk("player_points")] * 8 + [mk("player_assists")] * 8 \
            + [mk("player_points_rebounds_assists")] * 8
        out = _check_in_winamax(streaks)
        from collections import Counter
        self.assertEqual(Counter(x["stat"] for x in out), {
            "player_points": 5, "player_assists": 5,
            "player_points_rebounds_assists": 5})
