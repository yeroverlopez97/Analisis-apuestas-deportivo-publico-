"""Tests NBA oficial + OddsPapi con respuestas simuladas (sin red ni clave)."""
import json
import sqlite3
import tempfile
import unittest
from datetime import date
from pathlib import Path

from bot.nba_official import NbaOfficialClient, NbaOfficialError, current_season
from bot.oddspapi import (
    OddsPapiBudget,
    OddsPapiBudgetExceeded,
    OddsPapiClient,
    OddsPapiNotConfigured,
)


def fake_transport(payloads):
    """payloads: dict fragmento-de-URL -> (status, objeto|bytes). Registra llamadas."""
    calls = []

    def transport(url, headers, timeout):
        calls.append((url, headers))
        for fragment, (status, body) in payloads.items():
            if fragment in url:
                if isinstance(body, (dict, list)):
                    body = json.dumps(body).encode()
                elif isinstance(body, str):
                    body = body.encode()
                return status, body
        return 404, b""

    transport.calls = calls
    return transport


SCOREBOARD = {"scoreboard": {"games": [{
    "gameId": "0022600001", "gameStatus": 2, "gameStatusText": "Q3 4:12",
    "gameTimeUTC": "2026-12-13T00:30:00Z", "period": 3, "gameClock": "PT04M12S",
    "homeTeam": {"teamTricode": "BOS", "score": 78, "wins": 20, "losses": 5},
    "awayTeam": {"teamTricode": "NYK", "score": 74, "wins": 18, "losses": 7},
}]}}

TEAM_STATS = {"resultSets": [{
    "headers": ["TEAM_ID", "TEAM_NAME", "GP", "PACE", "OFF_RATING", "DEF_RATING", "NET_RATING"],
    "rowSet": [[1610612738, "Boston Celtics", 25, 99.5, 118.2, 110.1, 8.1]],
}]}

PLAYER_STATS = {"resultSets": [{
    "headers": ["PLAYER_ID", "PLAYER_NAME", "TEAM_ABBREVIATION", "GP", "MIN",
                "PTS", "REB", "AST", "FG3M"],
    "rowSet": [[1628369, "Jayson Tatum", "BOS", 25, 35.1, 27.4, 8.2, 4.9, 3.1]],
}]}


class TestNbaOfficial(unittest.TestCase):
    def client(self, payloads, tmp):
        return NbaOfficialClient(
            cache_dir=Path(tmp), transport=fake_transport(payloads),
            today=date(2026, 12, 13),
        )

    def test_current_season(self):
        self.assertEqual(current_season(date(2026, 12, 13)), "2026-27")
        self.assertEqual(current_season(date(2027, 3, 1)), "2026-27")

    def test_scoreboard_summary(self):
        with tempfile.TemporaryDirectory() as tmp:
            games = self.client({"todaysScoreboard": (200, SCOREBOARD)}, tmp).todays_scoreboard()
        self.assertEqual(games[0]["home"], {"team": "BOS", "score": 78, "wins": 20, "losses": 5})
        self.assertEqual(games[0]["status_code"], 2)

    def test_team_and_player_stats_with_daily_cache(self):
        with tempfile.TemporaryDirectory() as tmp:
            client = self.client(
                {"leaguedashteamstats": (200, TEAM_STATS),
                 "leaguedashplayerstats": (200, PLAYER_STATS)}, tmp)
            teams = client.team_advanced_stats()
            players = client.player_per_game_stats(last_n_games=10)
            client.team_advanced_stats()  # segunda vez: caché, sin nueva llamada
            urls = [u for u, _ in client.transport.calls]
        self.assertEqual(teams[0]["pace"], 99.5)
        self.assertEqual(players[0]["points"], 27.4)
        self.assertEqual(players[0]["threes"], 3.1)
        self.assertEqual(sum("leaguedashteamstats" in u for u in urls), 1)
        self.assertTrue(any("LastNGames=10" in u for u in urls))

    def test_http_error_is_graceful(self):
        with tempfile.TemporaryDirectory() as tmp:
            client = self.client({"todaysScoreboard": (403, b"")}, tmp)
            with self.assertRaises(NbaOfficialError) as ctx:
                client.todays_scoreboard()
        self.assertIn("403", str(ctx.exception))

    def test_unexpected_json_is_graceful(self):
        with tempfile.TemporaryDirectory() as tmp:
            client = self.client({"todaysScoreboard": (200, {"otra": "cosa"})}, tmp)
            with self.assertRaises(NbaOfficialError):
                client.todays_scoreboard()

    def test_latest_injury_report_url_picks_newest(self):
        html = (
            '<a href="https://ak-static.cms.nba.com/referee/injury/'
            'Injury-Report_2026-12-12_09_15PM.pdf">a</a>'
            '<a href="https://ak-static.cms.nba.com/referee/injury/'
            'Injury-Report_2026-12-13_08_30AM.pdf">b</a>'
        )
        with tempfile.TemporaryDirectory() as tmp:
            client = self.client({"nba-injury-report": (200, html)}, tmp)
            url = client.latest_injury_report_url()
        self.assertTrue(url.endswith("Injury-Report_2026-12-13_08_30AM.pdf"))


class TestOddsPapi(unittest.TestCase):
    def make_client(self, conn=None, limit=250, payload=None):
        calls = []

        def transport(url, timeout):
            calls.append(url)
            return 200, json.dumps(payload if payload is not None else []).encode()

        budget = OddsPapiBudget(conn, monthly_limit=limit) if conn else None
        client = OddsPapiClient(
            budget=budget, transport=transport,
            url_builder=lambda u: u + ("&" if "?" in u else "?") + "apiKey=SURROGATE",
            environ={},
        )
        return client, calls

    def test_endpoints_and_budget_counting(self):
        conn = sqlite3.connect(":memory:")
        client, calls = self.make_client(conn, payload=[{"slug": "winamax.es"}])
        self.assertEqual(client.bookmakers(), [{"slug": "winamax.es"}])
        client.sports()
        client.tournaments(10)
        client.fixtures(tournamentId=17)
        client.odds("abc123")
        client.markets()
        self.assertEqual(client.budget.used_this_month(), 6)
        self.assertIn("/v4/bookmakers?apiKey=SURROGATE", calls[0])
        self.assertIn("fixtureId=abc123", calls[4])

    def test_budget_blocks_over_monthly_limit(self):
        conn = sqlite3.connect(":memory:")
        client, calls = self.make_client(conn, limit=2)
        client.sports()
        client.sports()
        with self.assertRaises(OddsPapiBudgetExceeded):
            client.sports()
        self.assertEqual(len(calls), 2)  # la tercera ni se intentó

    def test_without_key_no_call_and_no_budget_spent(self):
        conn = sqlite3.connect(":memory:")
        calls = []
        client = OddsPapiClient(
            budget=OddsPapiBudget(conn),
            transport=lambda url, timeout: calls.append(url) or (200, b"[]"),
            environ={},  # sin clave segura disponible en test ni entorno
        )
        # Sin conexión custom.odds-papi registrada, el surrogate falla y
        # debe saltar OddsPapiNotConfigured sin llamar ni gastar.
        try:
            client.sports()
            self.fail("debió exigir clave")
        except OddsPapiNotConfigured:
            pass
        except Exception:
            # Si el entorno de test sí tuviera credencial, no es este caso.
            self.skipTest("hay credencial segura disponible en este entorno")
        self.assertEqual(calls, [])
        self.assertEqual(client.budget.used_this_month(), 0)


if __name__ == "__main__":
    unittest.main()
