import sqlite3
import unittest

from bot.budget import (
    CreditGuard,
    estimate_credits,
    min_interval_seconds_for_budget,
    projected_monthly_credits,
)
from bot.config import load_config
from bot.core import closing_line_value, devig, evaluate_market, expected_value
from bot.odds_api import demo_alerts, parse_events
from bot.storage import connect, insert_alert, list_alerts, update_closing


class TestCore(unittest.TestCase):
    def test_devig_sums_to_one_and_removes_margin(self):
        probs = devig({"A": 1.91, "B": 1.91})
        self.assertAlmostEqual(sum(probs.values()), 1.0)
        self.assertAlmostEqual(probs["A"], 0.5)

    def test_devig_football_1x2(self):
        probs = devig({"1": 2.0, "X": 3.4, "2": 3.8})
        self.assertAlmostEqual(sum(probs.values()), 1.0)
        self.assertGreater(probs["1"], probs["X"])
        self.assertGreater(probs["X"], probs["2"])

    def test_expected_value(self):
        self.assertAlmostEqual(expected_value(0.5, 2.10), 0.05)
        self.assertAlmostEqual(expected_value(0.5, 1.90), -0.05)

    def test_alert_only_above_threshold(self):
        alerts = evaluate_market(
            competition="NBA", event="A vs B", market="Ganador",
            reference_odds={"A": 1.91, "B": 1.91},
            candidate_odds_by_bookmaker={
                "Casa buena": {"A": 2.10, "B": 1.80},   # EV +5 % -> alerta
                "Casa justa": {"A": 1.95, "B": 1.95},   # EV -2.5 % -> no
                "Casa límite": {"A": 2.04, "B": 1.80},  # EV +2 % -> no llega a +3 %
            },
            ev_threshold=0.03,
        )
        self.assertEqual(len(alerts), 1)
        self.assertEqual(alerts[0].bookmaker, "Casa buena")
        self.assertAlmostEqual(alerts[0].ev, 0.05)

    def test_live_alert_keeps_minute_and_score(self):
        alerts = evaluate_market(
            competition="Premier League", event="C vs D", market="1X2",
            reference_odds={"C": 1.60, "X": 4.20, "D": 6.00},
            candidate_odds_by_bookmaker={"Casa": {"C": 1.75}},
            phase="live", event_minute=67, score="1-0",
        )
        self.assertEqual(len(alerts), 1)
        self.assertEqual(alerts[0].phase, "live")
        self.assertEqual(alerts[0].event_minute, 67)
        self.assertIn("EN DIRECTO", alerts[0].describe_es())

    def test_invalid_odds_rejected(self):
        with self.assertRaises(ValueError):
            devig({"A": 1.0, "B": 2.0})
        with self.assertRaises(ValueError):
            expected_value(0.5, 0.95)

    def test_clv(self):
        self.assertAlmostEqual(closing_line_value(2.10, 2.00), 0.05)
        self.assertAlmostEqual(closing_line_value(1.90, 2.00), -0.05)


class TestStorage(unittest.TestCase):
    def test_insert_and_close_alert(self):
        conn = connect(":memory:")
        alert = demo_alerts()[0]
        alert_id = insert_alert(conn, alert)
        self.assertGreater(alert_id, 0)
        rows = list_alerts(conn)
        self.assertEqual(rows[0]["is_demo"], 1)
        clv = update_closing(conn, alert_id, closing_odds=2.00, result="won")
        self.assertAlmostEqual(clv, alert.candidate_odds / 2.00 - 1)
        row = list_alerts(conn)[0]
        self.assertEqual(row["result"], "won")
        self.assertIsNotNone(row["clv"])


class TestBudget(unittest.TestCase):
    def test_estimate_and_projection(self):
        self.assertEqual(estimate_credits(6, 1, 1), 6)
        self.assertEqual(estimate_credits(6, 3, 1), 18)
        # Cada 5 min, 2 h/día, 1 crédito: 24/día -> 720/mes > 500.
        projected = projected_monthly_credits(
            poll_interval_seconds=300, live_hours_per_day=2, credits_per_poll=1
        )
        self.assertAlmostEqual(projected, 720)

    def test_min_interval_for_free_budget(self):
        interval = min_interval_seconds_for_budget(
            monthly_credits=500, live_hours_per_day=6, credits_per_poll=1
        )
        projected = projected_monthly_credits(
            poll_interval_seconds=interval, live_hours_per_day=6, credits_per_poll=1
        )
        self.assertLessEqual(projected, 500.01)

    def test_guard_blocks_over_daily_cap(self):
        conn = sqlite3.connect(":memory:")
        guard = CreditGuard(conn, monthly_credits=500, daily_credit_cap=16)
        guard.spend(16)
        ok, _ = guard.can_spend(1)
        self.assertFalse(ok)
        with self.assertRaises(RuntimeError):
            guard.spend(1)


class TestConfigAndDemo(unittest.TestCase):
    def test_config_competitions_and_live(self):
        config = load_config()
        names = [c["name"] for c in config["competitions"]]
        self.assertEqual(
            names,
            ["LaLiga", "Premier League", "Bundesliga", "Serie A", "Ligue 1", "Champions League", "Europa League", "Conference League", "NBA"],
        )
        self.assertFalse(config["auto_betting"])
        self.assertEqual(config["timing"], "pre_match_and_live")
        self.assertTrue(config["live"]["enabled"])
        self.assertGreater(config["live"]["poll_interval_seconds"], 0)
        self.assertEqual(config["live"]["credit_budget"]["monthly_credits"], 500)
        self.assertAlmostEqual(config["ev_threshold"], 0.03)
        for comp in config["competitions"]:
            self.assertTrue(comp["odds_api_sport_key"])
            self.assertTrue(comp["markets"])

    def test_demo_alerts_are_labelled_fictitious(self):
        alerts = demo_alerts()
        self.assertTrue(alerts)
        self.assertTrue(all(a.is_demo and a.source == "demo" for a in alerts))
        self.assertTrue(all("DEMO" in a.describe_es() for a in alerts))
        self.assertTrue(any(a.phase == "live" for a in alerts))

    def test_parse_odds_api_payload(self):
        payload = [{
            "home_team": "Local", "away_team": "Visitante",
            "commence_time": "2099-01-01T20:00:00Z",
            "bookmakers": [
                {"title": "Casa 1", "markets": [{"key": "h2h", "outcomes": [
                    {"name": "Local", "price": 2.20},
                    {"name": "Empate", "price": 3.30},
                    {"name": "Visitante", "price": 3.40}]}]},
                {"title": "Casa 2", "markets": [{"key": "h2h", "outcomes": [
                    {"name": "Local", "price": 2.00},
                    {"name": "Empate", "price": 3.40},
                    {"name": "Visitante", "price": 3.80}]}]},
                {"title": "Casa 3", "markets": [{"key": "h2h", "outcomes": [
                    {"name": "Local", "price": 2.00},
                    {"name": "Empate", "price": 3.40},
                    {"name": "Visitante", "price": 3.80}]}]},
            ],
        }]
        alerts = parse_events(payload, competition="LaLiga", market_label="1X2")
        self.assertTrue(alerts)
        self.assertEqual(alerts[0].bookmaker, "Casa 1")
        self.assertEqual(alerts[0].phase, "pre_match")
        self.assertFalse(alerts[0].is_demo)


if __name__ == "__main__":
    unittest.main()


class TestBookmakersAndProviders(unittest.TestCase):
    def test_bookmakers_es_in_config(self):
        from bot.providers import bookmaker_aliases
        config = load_config()
        names = [b["name"] for b in config["bookmakers"]]
        self.assertEqual(names, ["Winamax", "DAZN Bet", "YoSports"])
        self.assertEqual(config["bookmakers"][0]["role"], "principal")
        aliases = bookmaker_aliases(config)
        self.assertIn("Winamax ES", aliases)
        self.assertNotIn("Winamax DE", aliases)

    def test_alias_es_does_not_match_other_country(self):
        payload = [{
            "home_team": "Local", "away_team": "Visitante",
            "commence_time": "2099-01-01T20:00:00Z",
            "bookmakers": [
                {"title": "Winamax DE", "markets": [{"key": "h2h", "outcomes": [
                    {"name": "Local", "price": 2.40},
                    {"name": "Empate", "price": 3.30},
                    {"name": "Visitante", "price": 3.40}]}]},
                {"title": "Casa 2", "markets": [{"key": "h2h", "outcomes": [
                    {"name": "Local", "price": 2.00},
                    {"name": "Empate", "price": 3.40},
                    {"name": "Visitante", "price": 3.80}]}]},
                {"title": "Casa 3", "markets": [{"key": "h2h", "outcomes": [
                    {"name": "Local", "price": 2.00},
                    {"name": "Empate", "price": 3.40},
                    {"name": "Visitante", "price": 3.80}]}]},
            ],
        }]
        # Winamax DE no es Winamax ES: sin candidatas .es, sin alertas.
        self.assertEqual(
            parse_events(payload, competition="LaLiga",
                         allowed_bookmakers=["Winamax ES"]), []
        )
        # Y si la casa .es sí viene, alerta usando el consenso de todas.
        payload[0]["bookmakers"][0]["title"] = "Winamax ES"
        alerts = parse_events(payload, competition="LaLiga",
                              allowed_bookmakers=["Winamax ES"])
        self.assertTrue(alerts)
        self.assertEqual(alerts[0].bookmaker, "Winamax ES")

    def test_provider_selection(self):
        from bot.providers import DemoProvider, OddsApiIoProvider, get_provider
        config = load_config()
        self.assertIsInstance(get_provider(config, None), DemoProvider)
        config["data_provider"]["selected"] = "odds_api_io"
        provider = get_provider(config, "clave-de-prueba")
        self.assertIsInstance(provider, OddsApiIoProvider)
        with self.assertRaises(NotImplementedError):
            provider.fetch_alerts(config)


class TestTelegram(unittest.TestCase):
    def _alert(self):
        from bot.core import Alert
        return Alert(
            competition="Premier League", event="C vs D", market="1X2",
            outcome="C", bookmaker="Winamax ES", candidate_odds=1.75,
            fair_probability=0.607, ev=0.062, threshold=0.03,
            source="odds_api", is_demo=False, phase="live",
            event_minute=67, score="1-0",
            created_at="2026-07-01T19:00:00+00:00",  # verano: Canarias = UTC+1
        )

    def test_format_es_with_canary_time(self):
        from bot.telegram import format_alert_es
        text = format_alert_es(self._alert())
        for fragment in ("Premier League", "C vs D", "1X2", "Winamax ES",
                         "1.75", "60.7%", "+6.2%", "En directo", "min 67",
                         "1-0", "01/07/2026 20:00"):
            self.assertIn(fragment, text)

    def test_dry_run_without_token_sends_nothing(self):
        from bot.telegram import TelegramNotifier
        calls = []
        notifier = TelegramNotifier(token=None, chat_id=None,
                                    opener=lambda *a, **k: calls.append(a))
        self.assertTrue(notifier.dry_run)
        self.assertFalse(notifier.send_alert(self._alert()))
        self.assertEqual(calls, [])

    def test_send_with_fake_opener(self):
        import io, json as _json
        from bot.telegram import TelegramNotifier
        captured = {}

        class FakeResponse(io.BytesIO):
            def __enter__(self): return self
            def __exit__(self, *a): return False

        def fake_opener(request, timeout=None):
            captured["url"] = request.full_url
            captured["payload"] = _json.loads(request.data.decode())
            return FakeResponse(b'{"ok": true}')

        notifier = TelegramNotifier(token="TOKEN-DE-PRUEBA", chat_id="12345",
                                    opener=fake_opener)
        self.assertTrue(notifier.send_alert(self._alert()))
        self.assertIn("/sendMessage", captured["url"])
        self.assertEqual(captured["payload"]["chat_id"], "12345")
        self.assertIn("Winamax ES", captured["payload"]["text"])

    def test_parse_chat_ids_and_token_not_in_config(self):
        from bot.telegram import parse_chat_ids
        payload = {"result": [{"message": {"chat": {
            "id": 999, "first_name": "el usuario"}}}]}
        self.assertEqual(parse_chat_ids(payload),
                         [{"chat_id": "999", "name": "el usuario"}])
        config = load_config()
        self.assertEqual(config["alert_channel"], "telegram")
        self.assertNotIn("token", {k for k in config["telegram"]
                                   if k != "token_env"})
