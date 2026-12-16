import json
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path

from bot.free_sources import (
    CachedJsonClient,
    FreeContextService,
    parse_espn_summary,
)


class FreeSourcesTests(unittest.TestCase):
    def test_parse_football_summary_lineups_stats_venue(self):
        payload = {
            "gameInfo": {
                "venue": {"fullName": "Estadio", "address": {
                    "city": "Sevilla", "country": "Spain"}},
                "attendance": 123,
            },
            "header": {"competitions": [{"status": {"type": {
                "state": "post"}}}]},
            "rosters": [{
                "homeAway": "home", "formation": "4-3-3",
                "team": {"displayName": "Local"},
                "roster": [{
                    "starter": True,
                    "position": {"abbreviation": "GK"},
                    "athlete": {"displayName": "Portero"},
                }],
            }],
            "boxscore": {"teams": [{
                "homeAway": "home", "team": {"displayName": "Local"},
                "statistics": [
                    {"name": "totalShots", "displayValue": "12"},
                    {"name": "shotsOnTarget", "displayValue": "5"},
                ],
            }]},
            "odds": [{"provider": {"name": "No debe copiarse"}}],
        }
        parsed = parse_espn_summary(payload, sport="football")
        self.assertEqual(parsed["city"], "Sevilla")
        self.assertTrue(parsed["lineups_published"])
        self.assertEqual(parsed["lineups"][0]["starters"], ["Portero"])
        self.assertEqual(
            parsed["team_statistics"][0]["statistics"]["totalShots"], "12")
        self.assertNotIn("odds", parsed)

    def test_parse_nba_summary_officials_injuries(self):
        payload = {
            "gameInfo": {
                "venue": {"fullName": "Arena", "address": {"city": "Boston"}},
                "officials": [{"fullName": "Árbitro Uno", "position": {
                    "displayName": "Referee"}}],
            },
            "injuries": [{
                "team": {"displayName": "Boston Celtics"},
                "injuries": [{
                    "status": "Out",
                    "athlete": {"displayName": "Jugador"},
                    "details": {"type": "ankle"},
                }],
            }],
        }
        parsed = parse_espn_summary(payload, sport="nba")
        self.assertEqual(parsed["officials"][0]["name"], "Árbitro Uno")
        self.assertEqual(parsed["injuries"][0]["status"], "Out")

    def test_cached_client_reuses_ttl(self):
        calls = []

        def transport(url, headers, timeout):
            calls.append(url)
            return 200, json.dumps({"ok": True}).encode()

        with tempfile.TemporaryDirectory() as tmp:
            client = CachedJsonClient(
                Path(tmp), transport=transport, now=lambda: 1000)
            self.assertEqual(client.get_json("https://example.test/x",
                                             ttl_seconds=60), {"ok": True})
            self.assertEqual(client.get_json("https://example.test/x",
                                             ttl_seconds=60), {"ok": True})
        self.assertEqual(len(calls), 1)

    def test_weather_picks_kickoff_hour_and_attribution(self):
        def transport(url, headers, timeout):
            if "geocoding-api" in url:
                payload = {"results": [{
                    "name": "Sevilla", "country": "España",
                    "latitude": 37.38, "longitude": -5.97}]}
            else:
                payload = {"hourly": {
                    "time": ["2026-12-17T20:00", "2026-12-17T21:00"],
                    "temperature_2m": [10, 9],
                    "precipitation_probability": [20, 70],
                    "precipitation": [0, 1.2],
                    "wind_speed_10m": [8, 18],
                    "wind_gusts_10m": [15, 35],
                }}
            return 200, json.dumps(payload).encode()

        with tempfile.TemporaryDirectory() as tmp:
            service = FreeContextService(Path(tmp), transport=transport)
            weather = service.weather_for_city(
                "Sevilla", "Spain", "2026-12-17T21:00:00Z")
        self.assertEqual(weather["precipitation_probability_pct"], 70)
        self.assertIn("Open-Meteo.com", weather["attribution"])

    def test_build_context_soft_failures_and_coverage(self):
        # Sin red útil: la foto se genera, registra errores y no inventa.
        def transport(url, headers, timeout):
            return 503, b""

        with tempfile.TemporaryDirectory() as tmp:
            service = FreeContextService(Path(tmp), transport=transport)
            context = service.build_context(
                hours=36, now=datetime(2026, 12, 16, 21, 0,
                                       tzinfo=timezone.utc))
        self.assertEqual(context["coverage"]["football_matches"], 0)
        self.assertTrue(context["errors"])
        self.assertIn("No crea alertas", context["purpose"])


if __name__ == "__main__":
    unittest.main()
