"""Tests ESPN NBA (respaldo) + fallback, con respuestas simuladas sin red."""
import json
import tempfile
import unittest
from datetime import date
from pathlib import Path

from bot.espn_nba import EspnNbaClient, EspnNbaError, NbaWithEspnFallback
from bot.nba_official import NbaOfficialError


def fake_transport(payloads):
    calls = []

    def transport(url, headers, timeout):
        calls.append(url)
        for fragment, (status, body) in payloads.items():
            if fragment in url:
                if isinstance(body, (dict, list)):
                    body = json.dumps(body).encode()
                return status, body
        return 404, b""

    transport.calls = calls
    return transport


SCOREBOARD = {"events": [{
    "id": "401", "date": "2026-12-13T00:30Z",
    "status": {"period": 3, "displayClock": "4:12",
               "type": {"state": "in", "shortDetail": "Q3 4:12"}},
    "competitions": [{"competitors": [
        {"homeAway": "home", "score": "78",
         "team": {"abbreviation": "BOS"}, "records": [{"summary": "20-5"}]},
        {"homeAway": "away", "score": "74",
         "team": {"abbreviation": "NYK"}, "records": [{"summary": "18-7"}]},
    ]}],
}]}

STANDINGS = {"children": [{
    "name": "Eastern Conference",
    "standings": {"entries": [{
        "team": {"abbreviation": "BOS", "displayName": "Boston Celtics"},
        "stats": [{"name": "wins", "value": 20}, {"name": "losses", "value": 5},
                  {"name": "winPercent", "value": 0.8},
                  {"name": "gamesBehind", "value": 0}],
    }]},
}]}

INJURIES = {"injuries": [{
    "displayName": "Boston Celtics",
    "injuries": [{
        "status": "Out", "date": "2026-12-12",
        "athlete": {"displayName": "Jayson Tatum"},
        "details": {"type": "Ankle", "returnDate": "2026-12-20"},
        "shortComment": "Ankle sprain",
    }],
}]}

TEAM_STATS = {
    "team": {"id": "2", "abbreviation": "BOS"},
    "results": {"stats": {"categories": [
        {"name": "offensive", "stats": [
            {"name": "avgPoints", "value": 118.4},
            {"name": "avgRebounds", "value": 45.1},
            {"name": "avgAssists", "value": 27.3}]},
        {"name": "defensive", "stats": [
            {"name": "avgPointsAgainst", "value": 109.2}]},
    ]}},
}

PLAYER_STATS = {
    "categories": [
        {"name": "general", "names": ["gamesPlayed", "avgMinutes"]},
        {"name": "offensive", "names": ["avgPoints", "avgAssists",
                                        "avgThreePointFieldGoalsMade"]},
        {"name": "defensive", "names": ["avgRebounds"]},
    ],
    "athletes": [{
        "athlete": {"id": "4065648", "displayName": "Jayson Tatum",
                    "teamShortName": "BOS"},
        "categories": [
            {"name": "general", "totals": ["25", "35.1"]},
            {"name": "offensive", "totals": ["27.4", "4.9", "3.1"]},
            {"name": "defensive", "totals": ["8.2"]},
        ],
    }],
}


class TestEspnNba(unittest.TestCase):
    def client(self, payloads, tmp):
        return EspnNbaClient(cache_dir=Path(tmp), transport=fake_transport(payloads),
                             today=date(2026, 12, 13))

    def test_scoreboard_same_shape_as_official(self):
        with tempfile.TemporaryDirectory() as tmp:
            games = self.client({"/scoreboard": (200, SCOREBOARD)}, tmp).todays_scoreboard()
        self.assertEqual(games[0]["home"],
                         {"team": "BOS", "team_name": None,
                          "team_id": None, "score": 78, "wins": 20,
                          "losses": 5})
        self.assertEqual(games[0]["away"]["team"], "NYK")
        self.assertEqual(games[0]["status_code"], 2)
        self.assertEqual(games[0]["state"], "in")

    def test_scoreboard_by_date_uses_dates_param(self):
        with tempfile.TemporaryDirectory() as tmp:
            client = self.client({"/scoreboard": (200, SCOREBOARD)}, tmp)
            games = client.scoreboard(date(2026, 12, 12))
            self.assertIn("dates=20261212", client.transport.calls[0])
        self.assertEqual(games[0]["game_id"], "401")

    def test_standings_and_injuries_with_daily_cache(self):
        with tempfile.TemporaryDirectory() as tmp:
            client = self.client({"standings": (200, STANDINGS),
                                  "/injuries": (200, INJURIES)}, tmp)
            rows = client.standings()
            client.standings()  # caché diaria: sin segunda llamada
            injuries = client.injuries()
            self.assertEqual(len(client.transport.calls), 2)
        self.assertEqual(rows[0]["team"], "BOS")
        self.assertEqual((rows[0]["wins"], rows[0]["losses"]), (20, 5))
        self.assertEqual(injuries[0]["player"], "Jayson Tatum")
        self.assertEqual(injuries[0]["status"], "Out")
        self.assertEqual(injuries[0]["detail"], "Ankle")

    def test_team_and_player_stats(self):
        with tempfile.TemporaryDirectory() as tmp:
            client = self.client({"/teams/2/statistics": (200, TEAM_STATS),
                                  "byathlete": (200, PLAYER_STATS)}, tmp)
            team = client.team_statistics(2)
            players = client.player_per_game_stats()
        self.assertEqual(team["points_per_game"], 118.4)
        self.assertEqual(team["points_allowed_per_game"], 109.2)
        self.assertEqual(players[0]["player"], "Jayson Tatum")
        self.assertEqual(players[0]["points"], 27.4)
        self.assertEqual(players[0]["rebounds"], 8.2)
        self.assertEqual(players[0]["assists"], 4.9)
        self.assertEqual(players[0]["threes"], 3.1)
        self.assertEqual(players[0]["minutes"], 35.1)

    def test_http_error_is_controlled(self):
        with tempfile.TemporaryDirectory() as tmp:
            client = self.client({"/scoreboard": (403, b"")}, tmp)
            with self.assertRaises(EspnNbaError):
                client.todays_scoreboard()


class FakeOfficial:
    def __init__(self, fail=False):
        self.fail = fail

    def todays_scoreboard(self):
        if self.fail:
            raise NbaOfficialError("NBA oficial devolvió HTTP 403")
        return [{"game_id": "oficial"}]

    def player_per_game_stats(self):
        if self.fail:
            raise NbaOfficialError("timeout")
        return [{"player": "Oficial"}]

    def team_advanced_stats(self):
        if self.fail:
            raise NbaOfficialError("timeout")
        return [{"team": "BOS", "pace": 99.5}]

    def latest_injury_report_url(self):
        if self.fail:
            raise NbaOfficialError("HTTP 403")
        return "https://example.invalid/Injury-Report.pdf"


class TestFallback(unittest.TestCase):
    def espn(self, tmp):
        return EspnNbaClient(
            cache_dir=Path(tmp),
            transport=fake_transport({"/scoreboard": (200, SCOREBOARD),
                                      "standings": (200, STANDINGS),
                                      "/injuries": (200, INJURIES),
                                      "byathlete": (200, PLAYER_STATS)}),
            today=date(2026, 12, 13))

    def test_official_ok_does_not_touch_espn(self):
        with tempfile.TemporaryDirectory() as tmp:
            espn = self.espn(tmp)
            source, games = NbaWithEspnFallback(FakeOfficial(), espn).todays_scoreboard()
            self.assertEqual(source, "NBA oficial")
            self.assertEqual(games[0]["game_id"], "oficial")
            self.assertEqual(espn.transport.calls, [])

    def test_official_403_falls_back_to_espn_with_source(self):
        with tempfile.TemporaryDirectory() as tmp:
            service = NbaWithEspnFallback(FakeOfficial(fail=True), self.espn(tmp))
            source, games = service.todays_scoreboard()
            self.assertEqual(source, "ESPN (respaldo)")
            self.assertEqual(games[0]["home"]["team"], "BOS")
            source, players = service.player_per_game_stats()
            self.assertEqual(source, "ESPN (respaldo)")
            self.assertEqual(players[0]["points"], 27.4)
            source, teams = service.team_summary()
            self.assertEqual(source, "ESPN (respaldo)")
            self.assertEqual(teams[0]["wins"], 20)
            source, report = service.injury_report()
            self.assertEqual(source, "ESPN (respaldo)")
            self.assertEqual(report[0]["status"], "Out")

    def test_both_fail_names_both_sources(self):
        with tempfile.TemporaryDirectory() as tmp:
            espn = EspnNbaClient(cache_dir=Path(tmp),
                                 transport=fake_transport({"/scoreboard": (500, b"")}))
            service = NbaWithEspnFallback(FakeOfficial(fail=True), espn)
            with self.assertRaises(EspnNbaError) as ctx:
                service.todays_scoreboard()
            self.assertIn("NBA oficial", str(ctx.exception))
            self.assertIn("ESPN", str(ctx.exception))


if __name__ == "__main__":
    unittest.main()
