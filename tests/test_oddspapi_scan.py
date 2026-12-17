"""Tests del escaneo OddsPapi con respuestas simuladas (sin red ni clave)."""
import sqlite3
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path

from bot.hit_rate import HitRate
from bot.oddspapi import OddsPapiBudget, OddsPapiError
from bot.oddspapi_scan import OddsPapiScanner, pacing_cap

NOW = datetime(2026, 12, 13, 12, 0, tzinfo=timezone.utc)

TOURNAMENTS = {
    10: [
        {"tournamentId": 8, "tournamentSlug": "laliga",
         "tournamentName": "LaLiga", "categorySlug": "spain"},
        {"tournamentId": 17, "tournamentSlug": "premier-league",
         "tournamentName": "Premier League", "categorySlug": "england"},
        {"tournamentId": 35, "tournamentSlug": "bundesliga",
         "tournamentName": "Bundesliga", "categorySlug": "germany"},
        {"tournamentId": 23, "tournamentSlug": "serie-a",
         "tournamentName": "Serie A", "categorySlug": "italy"},
        {"tournamentId": 34, "tournamentSlug": "ligue-1",
         "tournamentName": "Ligue 1", "categorySlug": "france"},
        # Mismo slug, otro país: no debe colarse como Bundesliga.
        {"tournamentId": 45, "tournamentSlug": "bundesliga",
         "tournamentName": "Bundesliga", "categorySlug": "austria"},
    ],
    11: [{"tournamentId": 132, "tournamentSlug": "nba",
          "tournamentName": "NBA", "categorySlug": "usa"}],
}

MARKETS = [
    {"marketId": 101, "marketName": "Full Time Result", "playerProp": False,
     "sportId": 10, "handicap": 0.0, "period": "fulltime",
     "marketType": "1x2", "outcomes": [
         {"outcomeId": 101, "outcomeName": "1"},
         {"outcomeId": 102, "outcomeName": "X"},
         {"outcomeId": 103, "outcomeName": "2"}]},
    {"marketId": 111, "marketName": "Winner (incl. overtime)",
     "playerProp": False, "sportId": 11, "handicap": 0.0,
     "period": "result", "marketType": "moneyline", "outcomes": [
         {"outcomeId": 111, "outcomeName": "1"},
         {"outcomeId": 112, "outcomeName": "2"}]},
    {"marketId": 11482, "marketName": "Handicap (incl. overtime)",
     "playerProp": False, "sportId": 11, "handicap": 6.5,
     "period": "result", "marketType": "spreads", "outcomes": [
         {"outcomeId": 11482, "outcomeName": "1"},
         {"outcomeId": 11483, "outcomeName": "2"}]},
    {"marketId": 111900, "marketName": "Over Under Player Points",
     "playerProp": True, "sportId": 11, "handicap": 24.5,
     "period": "result", "marketType": "playertotals-points", "outcomes": [
         {"outcomeId": 111900, "outcomeName": "Over"},
         {"outcomeId": 111901, "outcomeName": "Under"}]},
    # Mercado irrelevante: no debe entrar en la caché.
    {"marketId": 999, "marketName": "Corner Result", "playerProp": False,
     "sportId": 10, "handicap": 0.0, "period": "fulltime",
     "marketType": "corners", "outcomes": []},
]


def book(markets, active=True, suspended=False):
    return {"bookmakerIsActive": active, "suspended": suspended,
            "markets": markets}


def market(outcomes, active=True):
    """outcomes: {outcomeId: {playerId: (precio, activo, mainLine, nombre)}}"""
    return {"marketActive": active, "outcomes": {
        str(oid): {"players": {
            str(pid): {"price": price, "active": act, "mainLine": main,
                       "playerName": name}
            for pid, (price, act, main, name) in players.items()}}
        for oid, players in outcomes.items()}}


def simple_market(prices, main=True):
    return market({oid: {"0": (price, True, main, None)}
                   for oid, price in prices.items()})


NBA_FIXTURE = {
    "fixtureId": "fx1", "participant1Name": "Utah Jazz",
    "participant2Name": "Denver Nuggets", "statusName": "Upcoming",
    "hasOdds": True, "startTime": "2026-12-14T02:30:00.000Z",
    "tournamentId": 132, "sportId": 11,
}
LIVE_FIXTURE = dict(NBA_FIXTURE, fixtureId="fx-live", statusName="Live",
                    startTime="2026-12-13T11:00:00.000Z")
# Otra competición de baloncesto: debe filtrarse por tournamentId.
OTHER_BB_FIXTURE = dict(NBA_FIXTURE, fixtureId="fx-other", tournamentId=999,
                        participant1Name="Equipo X", participant2Name="Equipo Y")
LALIGA_FIXTURE = {
    "fixtureId": "fx-laliga", "participant1Name": "Sevilla",
    "participant2Name": "Betis", "statusName": "Upcoming",
    "hasOdds": True, "startTime": "2026-12-13T20:00:00.000Z",
    "tournamentId": 8, "sportId": 10,
}
OTHER_FB_FIXTURE = dict(LALIGA_FIXTURE, fixtureId="fx-fb-other",
                        tournamentId=777)


def nba_odds(prop_active=True):
    return {"fixtureId": "fx1", "bookmakerOdds": {
        "winamax.es": book({
            # Ganador: Winamax paga 3.20 al local; Pinnacle 2.81/1.50
            # -> prob. justa ~34,8 % -> EV ~+11 %: debe alertar.
            "111": simple_market({111: 3.20, 112: 1.36}),
            "11482": simple_market({11482: 1.82, 11483: 1.92}),
            # Prop de puntos activa (o inactiva según el test).
            "111900": market({
                111900: {"607468": (1.75, prop_active, False, "Jokic, Nikola")},
                111901: {"607468": (2.00, prop_active, False, "Jokic, Nikola")},
            }),
        }),
        "pinnacle": book({
            "111": simple_market({111: 2.81, 112: 1.502}),
            "11482": simple_market({11482: 1.819, 11483: 2.09}),
        }),
        # Polymarket: segunda referencia sharp (solo informativa).
        "polymarket": book({
            "111": simple_market({111: 2.941, 112: 1.493}),
            "11482": simple_market({11482: 1.85, 11483: 2.0}),
        }),
        # Stake trae props: nunca deben tratarse como de Winamax.
        "stake": book({"111900": market({
            111900: {"1": (5.0, True, False, "Otro, Jugador")},
            111901: {"1": (1.1, True, False, "Otro, Jugador")},
        })}),
    }}


class FakeClient:
    def __init__(self, budget=None, odds_payload=None, odds_error=None):
        self.budget = budget
        self.calls = []
        self.odds_payload = odds_payload if odds_payload is not None else nba_odds()
        self.odds_error = odds_error

    def _count(self, name):
        self.calls.append(name)
        if self.budget is not None:
            self.budget.reserve()

    def tournaments(self, sport_id):
        self._count(f"tournaments:{sport_id}")
        return TOURNAMENTS[sport_id]

    def markets(self):
        self._count("markets")
        return MARKETS

    def fixtures(self, **params):
        self._count(f"fixtures:{params.get('sportId')}")
        if params.get("sportId") == 11:
            return [LIVE_FIXTURE, OTHER_BB_FIXTURE, NBA_FIXTURE]
        if params.get("sportId") == 10:
            return [OTHER_FB_FIXTURE, LALIGA_FIXTURE]
        return []

    def odds(self, fixture_id, **params):
        self._count("odds")
        if self.odds_error:
            raise self.odds_error
        return self.odds_payload


class FakePropContext:
    def player_stats(self, name):
        if name == "Nikola Jokic":
            return {"player": "Nikola Jokic", "player_id": "3112335",
                    "team": "DEN", "minutes": 35.0, "points": 28.0,
                    "rebounds": 12.0, "assists": 9.0, "threes": 1.5}
        return None

    def hit_rate_data(self, row, stat, line):
        return HitRate(stat=stat, line=line, windows={
            5: (4, 1, 0, 5), 10: (8, 2, 0, 10), 20: (15, 5, 0, 20)})

    def hit_rate_text(self, row, stat, line, side):
        return "Superó 24,5 puntos en 15 de 20 de sus últimos 20 partidos"


class TestOddsPapiScan(unittest.TestCase):
    def make_scanner(self, tmp, client):
        return OddsPapiScanner(
            client, cache_path=Path(tmp) / "catalog.json",
            prop_context=FakePropContext(), now=NOW)

    def test_scan_alerts_value_and_prop_with_hit_rate(self):
        with tempfile.TemporaryDirectory() as tmp:
            conn = sqlite3.connect(":memory:")
            client = FakeClient(budget=OddsPapiBudget(conn))
            result = self.make_scanner(tmp, client).scan(
                competition_ids=["nba"], max_fixtures=3, max_requests=20)
        self.assertEqual(result.fixtures_seen, 1)  # el directo se excluye
        self.assertEqual(result.fixtures_scanned, 1)
        # descubrimiento (2 torneos + mercados) + fixtures + odds
        self.assertEqual(result.requests_used, 5)
        self.assertEqual(result.budget_after, 5)
        match = [a for a in result.alerts if a.market == "Ganador"]
        self.assertEqual(len(match), 1)
        self.assertEqual(match[0].outcome, "Utah Jazz")
        self.assertEqual(match[0].bookmaker, "Winamax ES")
        # Referencia combinada Pinnacle + Polymarket, indicada en la alerta.
        self.assertEqual(match[0].reference,
                         "Pinnacle 70% + Polymarket 30% (solo referencia)")
        self.assertFalse(match[0].is_demo)
        self.assertGreaterEqual(match[0].ev, 0.03)
        # Sin doble conteo frecuencia->modelo, esta prop queda en
        # observación: la frecuencia confirma, el modelo no basta.
        props = [e for e in result.evaluations
                 if getattr(e, "player", None)]
        self.assertEqual(len([e for e in props if e.side == "over"]), 1)
        self.assertIn("15 de 20", props[0].hit_rate)
        self.assertEqual(result.winamax_props_seen, 1)
        self.assertEqual(result.props_evaluated, 1)

    def test_catalog_cache_avoids_rediscovery(self):
        with tempfile.TemporaryDirectory() as tmp:
            client = FakeClient()
            scanner = self.make_scanner(tmp, client)
            scanner.scan(competition_ids=["nba"])
            calls_after_first = list(client.calls)
            scanner2 = self.make_scanner(tmp, client)
            result = scanner2.scan(competition_ids=["nba"])
        self.assertEqual(calls_after_first.count("markets"), 1)
        self.assertEqual(client.calls.count("markets"), 1)  # caché
        self.assertEqual(client.calls.count("tournaments:10"), 1)
        # Fixtures desde caché (TTL 6 h): solo se gasta en odds.
        self.assertEqual(result.requests_used, 1)
        self.assertEqual(client.calls.count("fixtures:11"), 1)

    def test_inactive_winamax_props_not_evaluated(self):
        with tempfile.TemporaryDirectory() as tmp:
            client = FakeClient(odds_payload=nba_odds(prop_active=False))
            result = self.make_scanner(tmp, client).scan(
                competition_ids=["nba"])
        self.assertEqual(result.winamax_props_seen, 0)
        self.assertEqual([a for a in result.alerts if a.player], [])
        self.assertTrue(any("no trae props" in n for n in result.notes))

    def test_403_live_not_included_is_noted_not_retried(self):
        with tempfile.TemporaryDirectory() as tmp:
            client = FakeClient(
                odds_error=OddsPapiError("OddsPapi devolvió HTTP 403 en /odds"))
            result = self.make_scanner(tmp, client).scan(
                competition_ids=["nba"])
        self.assertEqual(result.fixtures_scanned, 0)
        self.assertEqual(client.calls.count("odds"), 1)
        self.assertTrue(any("403" in n and "directo" in n
                            for n in result.notes))

    def test_missing_one_reference_evaluates_but_never_alerts(self):
        # Sesión departamento 2026-12-14: con una sola referencia la
        # selección se evalúa y se registra, pero nunca es ALERTA.
        for missing, expected in (("polymarket", "Pinnacle"),
                                  ("pinnacle", "Polymarket (solo referencia)")):
            payload = nba_odds()
            del payload["bookmakerOdds"][missing]
            with tempfile.TemporaryDirectory() as tmp:
                client = FakeClient(odds_payload=payload)
                result = self.make_scanner(tmp, client).scan(
                    competition_ids=["nba"])
            match = [a for a in result.alerts if a.market == "Ganador"]
            self.assertEqual(match, [], missing)
            evaluated = [sel for sel in result.selections
                         if sel.market == "Ganador"
                         and sel.outcome == "Utah Jazz"]
            self.assertEqual(len(evaluated), 1, missing)
            self.assertEqual(evaluated[0].reference, expected)
            self.assertEqual(evaluated[0].status, "cerca")

    def test_no_references_no_comparison(self):
        payload = nba_odds()
        del payload["bookmakerOdds"]["pinnacle"]
        del payload["bookmakerOdds"]["polymarket"]
        with tempfile.TemporaryDirectory() as tmp:
            client = FakeClient(odds_payload=payload)
            result = self.make_scanner(tmp, client).scan(
                competition_ids=["nba"])
        self.assertEqual([a for a in result.alerts if a.market == "Ganador"],
                         [])
        self.assertTrue(any("sin referencias" in n for n in result.notes))

    def test_max_requests_per_scan_stops_spending(self):
        with tempfile.TemporaryDirectory() as tmp:
            client = FakeClient()
            result = self.make_scanner(tmp, client).scan(
                competition_ids=["nba"], max_requests=3)
        # Descubrimiento consume 3; fixtures ya no sale.
        self.assertEqual(result.requests_used, 3)
        self.assertNotIn("fixtures:11", client.calls)
        self.assertTrue(any("Límite de peticiones" in n
                            for n in result.notes))

    def test_fixtures_by_sport_two_calls_for_six_competitions(self):
        with tempfile.TemporaryDirectory() as tmp:
            client = FakeClient()
            # Catálogo ya cacheado tras una primera pasada NBA.
            self.make_scanner(tmp, client).scan(competition_ids=["nba"])
            client.calls.clear()
            result = self.make_scanner(tmp, client).scan(
                apply_pacing=False)
        # 1 llamada de fixtures de fútbol (la de NBA sale de caché)
        # + odds de LaLiga y NBA; otras competiciones filtradas.
        self.assertEqual(client.calls.count("fixtures:10"), 1)
        self.assertEqual(client.calls.count("fixtures:11"), 0)
        self.assertEqual(result.fixtures_seen, 2)
        self.assertLessEqual(result.requests_used, 6)

    def test_fixtures_cache_expires_after_ttl(self):
        with tempfile.TemporaryDirectory() as tmp:
            client = FakeClient()
            self.make_scanner(tmp, client).scan(competition_ids=["nba"])
            later = OddsPapiScanner(
                client, cache_path=Path(tmp) / "catalog.json",
                prop_context=FakePropContext(),
                now=NOW.replace(hour=19))  # +7 h > TTL 6 h
            result = later.scan(competition_ids=["nba"])
        self.assertEqual(client.calls.count("fixtures:11"), 2)
        self.assertEqual(result.requests_used, 2)  # fixtures + odds

    def test_legacy_fixtures_cache_without_competitions_is_reused(self):
        # Caché antigua sin campo competitions: si los fixtures que
        # trae cubren lo pedido, no se gasta petición en redescubrir.
        import json
        with tempfile.TemporaryDirectory() as tmp:
            client = FakeClient()
            self.make_scanner(tmp, client).scan(competition_ids=["nba"])
            cache = Path(tmp) / "fixtures.json"
            data = json.loads(cache.read_text(encoding="utf-8"))
            for entry in data.values():
                entry.pop("competitions", None)
            cache.write_text(json.dumps(data), encoding="utf-8")
            client.calls.clear()
            result = self.make_scanner(tmp, client).scan(
                competition_ids=["nba"])
        self.assertEqual(client.calls.count("fixtures:11"), 0)
        self.assertEqual(result.requests_used, 1)  # solo odds

    def test_pacing_cap_math(self):
        from datetime import date
        # Mes completo: 250/60 escaneos = 4 por escaneo.
        self.assertEqual(pacing_cap(250, date(2026, 12, 1), 2, 6), 4)
        # A mitad de mes con presupuesto casi intacto: 219/38 = 5,76,
        # redondea a 6 (con suelo los huecos de 6 quedaban al final).
        self.assertEqual(pacing_cap(219, date(2026, 12, 13), 2, 6), 6)
        # Caso real 2026-12-17: quedan 138 para 30 huecos = 4,6 -> 5
        # esta noche, sin gastar más en el total del mes.
        self.assertEqual(pacing_cap(138, date(2026, 12, 17), 2, 6), 5)
        self.assertEqual(pacing_cap(240, date(2026, 12, 20), 2, 6), 6)
        # Presupuesto justo: degrada; agotado: 0.
        self.assertEqual(pacing_cap(38, date(2026, 12, 13), 2, 6), 1)
        self.assertEqual(pacing_cap(0, date(2026, 12, 13), 2, 6), 0)

    def test_pacing_degrades_scan_when_budget_tight(self):
        with tempfile.TemporaryDirectory() as tmp:
            conn = sqlite3.connect(":memory:")
            budget = OddsPapiBudget(conn, monthly_limit=250)
            for _ in range(212):  # quedan 38 -> tope 1/escaneo
                budget.reserve()
            client = FakeClient(budget=budget)
            # Catálogo cacheado sin gastar: primera pasada con tope manual
            # alto pero sin presupuesto real... se siembra la caché a mano
            # usando un cliente sin presupuesto.
            seed = FakeClient()
            self.make_scanner(tmp, seed).scan(competition_ids=["nba"])
            result = self.make_scanner(tmp, client).scan(
                competition_ids=["nba"])
        self.assertEqual(result.effective_max_requests, 1)
        self.assertLessEqual(result.requests_used, 1)
        self.assertTrue(any("Tope por presupuesto" in n
                            for n in result.notes))


if __name__ == "__main__":
    unittest.main()
