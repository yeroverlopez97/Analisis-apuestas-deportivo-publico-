import unittest
from datetime import datetime, timedelta, timezone

from bot.oddspapi_scan import OddsPapiScanner
from bot.pulsescore_shadow import PulseScorePropFeed, summarize

NOW = datetime(2026, 12, 18, 16, 0, tzinfo=timezone.utc)
START = NOW + timedelta(hours=8)


def _events():
    markets = []
    for canonical, line in [
            ("PLAYER_POINTS", 24.5), ("PLAYER_REBOUNDS", 7.5),
            ("PLAYER_ASSISTS", 6.5), ("PLAYER_THREES_MADE", 2.5),
            ("PLAYER_POINTS_REBOUNDS_ASSISTS", 38.5)]:
        markets.append({
            "canonicalMarket": canonical,
            "rawName": "Total - Estrella Uno", "isActive": True,
            "selections": [
                {"canonicalOutcome": "OVER", "line": line,
                 "odds": 1.75, "isActive": True},
                {"canonicalOutcome": "UNDER", "line": line,
                 "odds": 1.95, "isActive": True}]})
    # Milestone asistencias tipo Edgecombe: solo «más de».
    markets.append({
        "canonicalMarket": "PLAYER_ASSISTS",
        "rawName": "Asistencias (logros) - Estrella Uno",
        "isActive": True,
        "selections": [{"canonicalOutcome": "OVER", "line": 2.5,
                        "odds": 1.45, "isActive": True}]})
    return [{"home": "Equipo A", "away": "Equipo B",
             "startTime": START.isoformat(), "markets": markets}]


class _Context:
    def player_stats(self, name):
        return {"player": name, "team": "Equipo A", "minutes": 34.0,
                "points": 28.0, "rebounds": 9.0, "assists": 8.0,
                "threes": 3.0, "player_id": "1"}

    def recent_values(self, row, stat):
        base = {"player_points": 28, "player_rebounds": 9,
                "player_assists": 8, "player_threes": 3,
                "player_points_rebounds_assists": 45}[stat]
        low = {"player_points": 20, "player_rebounds": 5,
               "player_assists": 4, "player_threes": 1,
               "player_points_rebounds_assists": 32}[stat]
        return ([{stat: low, "minutes": 34.0} for _ in range(6)]
                + [{stat: base, "minutes": 34.0} for _ in range(14)])

    def hit_rate_data(self, row, stat, line):
        from bot.hit_rate import hit_rate
        base = {"player_points": 28, "player_rebounds": 9,
                "player_assists": 8, "player_threes": 3,
                "player_points_rebounds_assists": 45}[stat]
        low = {"player_points": 20, "player_rebounds": 5,
               "player_assists": 4, "player_threes": 1,
               "player_points_rebounds_assists": 32}[stat]
        games = ([{stat: low, "minutes": 34.0} for _ in range(6)]
                 + [{stat: base, "minutes": 34.0} for _ in range(14)])
        return hit_rate(games, stat, line)

    def injury_status(self, name):
        return None


class PulseScoreTest(unittest.TestCase):
    def test_five_markets(self):
        events = [{"home": "A", "away": "B",
                   "startTime": "2026-12-19T00:00:00Z", "markets": [
            {"canonicalMarket": c, "rawName": "X - Jugador",
             "isActive": True,
             "selections": [{"canonicalOutcome": "OVER", "line": 2.5,
                             "odds": 1.5, "isActive": True}]}
            for c in ["PLAYER_POINTS", "PLAYER_REBOUNDS",
                      "PLAYER_ASSISTS", "PLAYER_THREES_MADE",
                      "PLAYER_POINTS_REBOUNDS_ASSISTS"]]}]
        cov, lines = summarize(events)
        self.assertEqual(cov, {"points": 1, "rebounds": 1,
                               "assists": 1, "threes": 1, "pra": 1})
        self.assertEqual(len(lines), 5)
        self.assertEqual(lines[0]["home"], "A")

    def _feed(self, tmp):
        feed = PulseScorePropFeed(tmp, caller=_events)
        feed.load(now=NOW)
        return feed

    def test_props_all_five_plus_milestone(self):
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            feed = self._feed(tmp)
            props, coverage = feed.props_for_fixture(
                "Equipo A", "Equipo B", START, now=NOW)
            stats = {p["stat"] for p in props}
            self.assertEqual(stats, {
                "player_points", "player_rebounds", "player_assists",
                "player_threes", "player_points_rebounds_assists"})
            milestones = [p for p in props if p["milestone"]]
            self.assertEqual(len(milestones), 1)
            self.assertEqual(set(milestones[0]["odds"]), {"over"})
            for stat in stats:
                self.assertGreater(coverage[stat]["active_lines"], 0)
            # Betfair referencia: mismo fake -> líneas casadas y
            # cuota de comparación adjunta, sin crear alertas.
            summary = feed.comparison_summary()
            self.assertGreater(summary["matched"], 0)
            self.assertTrue(any(p.get("betfair_odds") for p in props))

    def test_scanner_evaluates_pulse_only_fixture(self):
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            feed = self._feed(tmp)
            scanner = OddsPapiScanner(
                client=type("C", (), {"budget": None})(),
                cache_path=f"{tmp}/catalog.json",
                prop_context=_Context(), pulsescore_feed=feed, now=NOW)
            from bot.oddspapi_scan import COMPETITIONS, ScanResult
            result = ScanResult()
            fixture = scanner._pulse_only_fixtures(36, None)[0]
            alerts = scanner._prop_alerts(
                None, fixture, COMPETITIONS["nba"],
                "Equipo A vs Equipo B", {}, result)
            evaluated_stats = {p.stat for p in result.evaluations}
            self.assertEqual(len(evaluated_stats), 5)
            self.assertTrue(all(
                p.odds_source == "pulsescore"
                for p in result.evaluations))
            # Doble confirmación intacta: frecuencia 20/20 y modelo
            # deben producir alguna alerta, sin duplicar jugador+stat.
            self.assertTrue(alerts)
            keys = [(a.player, a.market) for a in alerts]
            self.assertEqual(len(keys), len(set(keys)))
            self.assertTrue(all(a.source == "pulsescore" for a in alerts))


if __name__ == "__main__":
    unittest.main()
