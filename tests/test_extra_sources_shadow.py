import json
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path

from bot.extra_sources_shadow import (
    ExtraClient,
    export_extra_sources,
    fetch_beyondelo,
    fetch_luma,
    luma_queries,
    parse_beyondelo_clubs,
    parse_luma_loki_csv,
    parse_luma_payload,
    refresh_extra_sources_if_stale,
    summarize_luma,
)


def _luma_payload(columns, rows):
    return {"ok": True, "tool": "sql", "columns": columns, "rows": rows}


class ExtraSourcesShadowTests(unittest.TestCase):
    def test_parse_luma_payload_and_reject_invalid(self):
        payload = _luma_payload(
            ["name", "team", "net"],
            [["Jugador Uno", "OKC", 12.67], ["fila", "corta"]])
        rows = parse_luma_payload(payload)
        self.assertEqual(rows, [{"name": "Jugador Uno", "team": "OKC",
                                 "net": 12.67}])
        self.assertEqual(parse_luma_payload({"ok": False}), [])
        self.assertEqual(parse_luma_payload({}), [])

    def test_luma_queries_bounded_and_season(self):
        queries = luma_queries(2027)
        self.assertIn("loki_release", queries["loki"])
        self.assertIn("limit 200", queries["loki"])
        self.assertIn("a.season = 2027", queries["arc"])
        self.assertIn('"window" = 2', queries["arc"])

    def test_summarize_luma_team_means_labelled_partial(self):
        loki = [{"name": "A", "team": "OKC", "net": 10.0},
                {"name": "B", "team": "OKC", "net": 2.0},
                {"name": "C", "team": "DEN", "net": 8.0}]
        arc = [{"name": "A", "team": "OKC", "net": 6.0, "poss": 3000},
               {"name": "B", "team": "OKC", "net": 0.0, "poss": 1000}]
        summary = summarize_luma(loki, arc, season_end_year=2027)
        self.assertTrue(summary["ok"])
        self.assertEqual(
            summary["loki_team_mean_listed"]["OKC"]["mean"], 6.0)
        # Ponderado por posesiones: (6*3000 + 0*1000) / 4000 = 4.5
        self.assertEqual(
            summary["arc_team_mean_listed_poss_weighted"]["OKC"]["mean"],
            4.5)
        self.assertIn("LUMA Basketball Research", summary["attribution"])
        self.assertIn("no crea", summary["note"])

    def test_parse_luma_loki_csv_frozen_board(self):
        text = (
            "rank_all,pid,name,loki,lo90,hi90,evidence,status\n"
            "1,1628983,Jugador Uno,12.667,9.256,16.079,high,active\n"
            "2,203999,Jugador Dos,11.379,7.915,14.843,high,active\n")
        rows = parse_luma_loki_csv(text)
        self.assertEqual(len(rows), 2)
        self.assertEqual(rows[0]["net"], 12.667)
        self.assertIsNone(rows[0]["team"])

    def test_luma_falls_back_to_frozen_github_board(self):
        def transport(url, headers, timeout, body=None):
            if "raw.githubusercontent.com" in url:
                self.assertIn("loki/2026-27/R1/v3.3/board.csv", url)
                return 200, (
                    "rank_all,pid,name,loki,lo90,hi90,evidence,status\n"
                    "1,1,Jugador Uno,12.667,9.256,16.079,high,active\n"
                ).encode()
            return 503, b""

        with tempfile.TemporaryDirectory() as tmp:
            client = ExtraClient(Path(tmp), transport=transport)
            result = fetch_luma(client, season_end_year=2027)
        self.assertTrue(result["ok"])
        self.assertEqual(result["source"], "github_frozen_loki_r1")
        self.assertEqual(result["loki_players"], 1)
        self.assertEqual(result["arc_players"], 0)
        self.assertTrue(result["partial_errors"])

    def test_beyondelo_without_key_makes_no_request(self):
        calls = []

        def transport(url, headers, timeout, body=None):
            calls.append(url)
            return 200, b"{}"

        with tempfile.TemporaryDirectory() as tmp:
            client = ExtraClient(Path(tmp), transport=transport)
            result = fetch_beyondelo(client, None)
        self.assertEqual(calls, [])
        self.assertEqual(result["status"], "preparada_sin_clave")
        self.assertFalse(result["ok"])

    def test_parse_beyondelo_clubs_filters_five_leagues(self):
        payload = {
            "data": [
                {"name": "Arsenal", "slug": "arsenal",
                 "country_code": "ENG", "elo": 2143, "rd": 74.0,
                 "hfa": 47.9, "rank": 1, "country_rank": 1,
                 "last_match_date": "2026-12-13"},
                {"name": "Barcelona", "slug": "barcelona",
                 "country_code": "ESP", "elo": 2050, "rd": 70.0,
                 "hfa": 50.0, "rank": 3, "country_rank": 1,
                 "last_match_date": "2026-12-15"},
                {"name": "Porto", "slug": "porto",
                 "country_code": "POR", "elo": 1859, "rd": 80.0,
                 "hfa": 40.0, "rank": 22, "country_rank": 1,
                 "last_match_date": "2026-12-13"},
                {"name": "Sin Elo", "country_code": "ITA", "elo": None},
            ],
            "meta": {"licence": "CC BY 4.0", "as_of": "2026-12-18"},
        }
        parsed = parse_beyondelo_clubs(payload)
        self.assertTrue(parsed["ok"])
        self.assertEqual(parsed["as_of"], "2026-12-18")
        self.assertEqual(
            parsed["leagues"]["Premier League"]["clubs"][0]["club"],
            "Arsenal")
        self.assertEqual(parsed["leagues"]["Serie A"]["clubs_listed"], 0)
        self.assertIn("CC BY 4.0", parsed["attribution"])

    def test_beyondelo_with_key_sends_header_and_caches(self):
        calls = []

        def transport(url, headers, timeout, body=None):
            calls.append((url, headers.get("X-API-Key")))
            payload = {"data": [{"name": "Arsenal", "slug": "arsenal",
                                 "country_code": "ENG", "elo": 2143}],
                       "meta": {"as_of": "2026-12-18"}}
            return 200, json.dumps(payload).encode()

        with tempfile.TemporaryDirectory() as tmp:
            client = ExtraClient(Path(tmp), transport=transport,
                                 now=lambda: 1000)
            first = fetch_beyondelo(client, "clave-de-prueba")
            second = fetch_beyondelo(client, "clave-de-prueba")
            cache_text = "".join(
                p.read_text(encoding="utf-8")
                for p in Path(tmp).glob("*.json"))
        self.assertTrue(first["ok"] and second["ok"])
        self.assertEqual(len(calls), 1)  # segunda sale de caché 24 h
        self.assertEqual(calls[0][1], "clave-de-prueba")
        self.assertNotIn("clave-de-prueba", cache_text)

    def test_export_soft_failures_and_no_key(self):
        def transport(url, headers, timeout, body=None):
            return 503, b""

        with tempfile.TemporaryDirectory() as tmp:
            path, snapshot = export_extra_sources(
                Path(tmp), transport=transport,
                now=datetime(2026, 12, 18, 16, 0, tzinfo=timezone.utc),
                beyondelo_key="")
            self.assertTrue(path.exists())
        self.assertFalse(snapshot["nba_luma"]["ok"])
        self.assertEqual(snapshot["football_beyondelo"]["status"],
                         "preparada_sin_clave")
        self.assertTrue(snapshot["errors"])
        self.assertIn("no crea alertas", snapshot["purpose"])
        ids = {s["id"] for s in snapshot["sources"]}
        self.assertEqual(ids, {"luma_arc_loki", "beyondelo"})

    def test_export_luma_ok_two_queries(self):
        calls = []

        def transport(url, headers, timeout, body=None):
            calls.append(json.loads(body)["args"]["query"])
            if "loki_release" in calls[-1]:
                payload = _luma_payload(
                    ["name", "team", "net", "lo90", "hi90", "evidence"],
                    [["Jugador Uno", "OKC", 12.67, 9.26, 16.08, "high"]])
            else:
                payload = _luma_payload(
                    ["name", "team", "net", "O", "D", "poss", "gp"],
                    [["Jugador Uno", "OKC", 9.0, 6.0, 3.0, 4000, 30]])
            return 200, json.dumps(payload).encode()

        with tempfile.TemporaryDirectory() as tmp:
            _, snapshot = export_extra_sources(
                Path(tmp), transport=transport,
                now=datetime(2026, 12, 18, 16, 0, tzinfo=timezone.utc),
                beyondelo_key="")
        self.assertEqual(len(calls), 2)
        self.assertTrue(snapshot["nba_luma"]["ok"])
        self.assertEqual(snapshot["nba_luma"]["season_end_year"], 2027)
        self.assertEqual(snapshot["errors"], [])

    def test_refresh_if_stale_skips_fresh_snapshot(self):
        calls = []

        def transport(url, headers, timeout, body=None):
            calls.append(url)
            return 503, b""

        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            (base / "data").mkdir()
            (base / "data" / "fuentes-nuevas-sombra.json").write_text(
                json.dumps({"generated_at":
                            "2026-12-18T16:00:00+00:00"}),
                encoding="utf-8")
            _, snapshot, refreshed = refresh_extra_sources_if_stale(
                base, transport=transport,
                now=datetime(2026, 12, 18, 18, 0,
                             tzinfo=timezone.utc))
        self.assertFalse(refreshed)
        self.assertEqual(calls, [])
        self.assertIn("generated_at", snapshot)


if __name__ == "__main__":
    unittest.main()
