"""Cierre automático de alertas NBA de jugador (gamelog ESPN).

Caso real: Mikel Brown menos de 2,5 rebotes @1,74 ganó con 2
rebotes pero seguía pendiente porque el cierre manual exigía
cuota de cierre. Aquí se prueba que cierra sin ella (CLV nulo).
"""
import unittest
from datetime import datetime, timezone

from bot.hit_rate import parse_gamelog
from bot.nba_close import close_nba_player_alerts, prop_result
from bot.panel_sync import collect_panel_alerts
from bot.storage import connect, update_closing

NOW = datetime(2026, 12, 15, 14, 30, tzinfo=timezone.utc)


class _FakeEspn:
    def __init__(self, gamelogs):
        self.gamelogs = gamelogs

    def player_gamelog(self, athlete_id):
        return self.gamelogs[athlete_id]


class _FakeContext:
    """EspnPropContext compatible: nombre -> id, gamelog por id."""

    def __init__(self, players, gamelogs):
        self.players = players
        self.espn = _FakeEspn(gamelogs)

    def player_stats(self, name):
        athlete_id = self.players.get(name)
        return {"player": name, "player_id": athlete_id} \
            if athlete_id else None


def _game(date, opponent, *, rebounds=2.0, points=22.0, minutes=31.0,
          home_score=106.0, away_score=108.0, event_id="401910105"):
    return {"date": date, "event_id": event_id, "opponent": opponent,
            "minutes": minutes, "player_points": points,
            "player_rebounds": rebounds, "player_assists": 8.0,
            "player_threes": 3.0,
            "player_points_rebounds_assists": points + rebounds + 8.0,
            "home_score": home_score, "away_score": away_score,
            "score": None}


class NbaCloseTest(unittest.TestCase):
    def setUp(self):
        self.conn = connect(":memory:")

    def _alert(self, **kw):
        cols = dict(created_at="2026-12-14T21:15:45+00:00",
                    competition="NBA",
                    event="Detroit Pistons vs Brooklyn Nets",
                    market="Rebotes del jugador",
                    outcome="Menos de 2,5 rebotes",
                    bookmaker="Winamax ES", candidate_odds=1.74,
                    fair_probability=0.626, fair_odds=1.60, ev=0.09,
                    threshold=0.03, source="oddspapi", is_demo=0,
                    player="Mikel Brown", line=2.5, side="under",
                    confidence="alta")
        cols.update(kw)
        names = ",".join(cols)
        marks = ",".join("?" * len(cols))
        cur = self.conn.execute(
            f"INSERT INTO alerts ({names}) VALUES ({marks})",
            list(cols.values()))
        self.conn.commit()
        return cur.lastrowid

    def _evaluation(self, **kw):
        cols = dict(created_at="2026-12-14T21:15:45+00:00",
                    source="scan", fixture_id="f1", competition="NBA",
                    competition_id="nba", sport="basketball",
                    event="Detroit Pistons vs Brooklyn Nets",
                    start_time="2026-12-15T00:00:00+00:00",
                    market="Rebotes del jugador",
                    market_family="prop:player_rebounds",
                    outcome="Mikel Brown · Menos de 2,5 rebotes",
                    bookmaker="Winamax ES", candidate_odds=1.74,
                    fair_probability=0.626, ev=0.09, status="alerta",
                    confidence="alta", window_bucket="1-3h",
                    dedupe_key="f1|reb|1", player="Mikel Brown",
                    line=2.5, side="under")
        cols.update(kw)
        names = ",".join(cols)
        marks = ",".join("?" * len(cols))
        cur = self.conn.execute(
            f"INSERT INTO evaluations ({names}) VALUES ({marks})",
            list(cols.values()))
        self.conn.commit()
        return cur.lastrowid

    def _context(self, games=None):
        games = games if games is not None else [
            _game("2026-12-13T20:00:00+00:00", "Boston Celtics",
                  rebounds=5.0, event_id="401910098"),
            _game("2026-12-15T00:00:00+00:00", "Detroit Pistons",
                  rebounds=2.0),
        ]
        return _FakeContext({"Mikel Brown": "5101761"},
                            {"5101761": games})

    def test_mikel_brown_won_closed_without_closing_odds(self):
        alert_id = self._alert()  # sin start_time: se rescata de eval
        self._evaluation()
        stats = close_nba_player_alerts(self.conn, self._context(),
                                        now=NOW)
        self.assertEqual(stats["closed"], 2)  # alerta + evaluación
        row = self.conn.execute(
            "SELECT result, result_detail, score, closing_odds, clv "
            "FROM alerts WHERE id = ?", (alert_id,)).fetchone()
        self.assertEqual(row["result"], "won")
        self.assertIn("Hizo 2 rebotes", row["result_detail"])
        self.assertIn("106-108", row["result_detail"])
        self.assertEqual(row["score"], "106-108")
        self.assertIsNone(row["closing_odds"])  # CLV no inventado
        self.assertIsNone(row["clv"])
        panel = [a for a in collect_panel_alerts(self.conn)
                 if a["odds"] == 1.74]
        self.assertEqual(len(panel), 1)
        self.assertEqual(panel[0]["estado"], "ganada")
        self.assertEqual(panel[0]["vigencia"], "cerrada")
        self.assertIn("2 rebotes", panel[0]["result_detail"])

    def test_lost_and_void(self):
        self.assertEqual(prop_result(5, 2.5, "under"), "lost")
        self.assertEqual(prop_result(2, 2.5, "under"), "won")
        self.assertEqual(prop_result(8, 7.5, "over"), "won")
        self.assertEqual(prop_result(7, 7.5, "over"), "lost")
        self.assertEqual(prop_result(3, 3.0, "over"), "void")

    def test_future_game_not_closed(self):
        self._alert(created_at="2026-12-15T10:57:26+00:00",
                    event="Cleveland Cavaliers vs San Antonio Spurs",
                    outcome="Más de 7,5 rebotes", player="Jarrett Allen",
                    line=7.5, side="over", candidate_odds=1.92,
                    start_time="2026-12-16T01:00:00+00:00")
        ctx = _FakeContext({"Jarrett Allen": "1"}, {"1": [
            _game("2026-12-13T00:00:00+00:00", "Boston Celtics",
                  rebounds=9.0)]})
        stats = close_nba_player_alerts(self.conn, ctx, now=NOW)
        self.assertEqual(stats["closed"], 0)
        self.assertEqual(stats["not_finished"], 1)

    def test_unmatched_player_stays_pending(self):
        self._alert(player="Nadie Conocido")
        stats = close_nba_player_alerts(self.conn, self._context(),
                                        now=NOW)
        self.assertEqual(stats["closed"], 0)
        self.assertEqual(stats["unmatched"], 1)
        row = self.conn.execute(
            "SELECT result FROM alerts").fetchone()
        self.assertIsNone(row["result"])

    def test_manual_close_result_without_closing_odds(self):
        alert_id = self._alert()
        clv = update_closing(self.conn, alert_id, None, "won")
        self.assertIsNone(clv)
        row = self.conn.execute(
            "SELECT result, closing_odds, clv FROM alerts WHERE id = ?",
            (alert_id,)).fetchone()
        self.assertEqual(tuple(row), ("won", None, None))

    def test_parse_gamelog_carries_opponent_and_score(self):
        payload = {
            "names": ["minutes", "points", "totalRebounds", "assists",
                      "threePointFieldGoalsMade-"
                      "threePointFieldGoalsAttempted"],
            "events": {"401910105": {
                "gameDate": "2026-12-15T00:00:00.000+00:00",
                "score": "108-106", "homeTeamScore": "106",
                "awayTeamScore": "108", "gameResult": "W",
                "opponent": {"displayName": "Detroit Pistons",
                             "abbreviation": "DET"},
                "team": {"abbreviation": "BKN"}}},
            "seasonTypes": [{"displayName": "Regular Season",
                             "categories": [{"events": [{
                                 "eventId": "401910105",
                                 "stats": ["31", "22", "2", "8", "3-7"],
                             }]}]}],
        }
        games = parse_gamelog(payload)
        self.assertEqual(games[0]["player_rebounds"], 2.0)
        self.assertEqual(games[0]["opponent"], "Detroit Pistons")
        self.assertEqual(games[0]["home_score"], 106.0)
        self.assertEqual(games[0]["away_score"], 108.0)


if __name__ == "__main__":
    unittest.main()
