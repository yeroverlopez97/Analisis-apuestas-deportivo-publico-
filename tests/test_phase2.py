"""Fase 2: reparto entre competiciones y cobertura de props.

Sin red ni gasto OddsPapi: payloads simulados y datos guardados.
"""
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

from bot.estudio import format_estudio
from bot.nba_close import close_nba_player_alerts
from bot.oddspapi_scan import (
    COMPETITIONS, OddsPapiScanner, _balanced_fixtures,
    format_prop_coverage,
)
from bot.performance import build_performance
from bot.storage import connect, record_evaluations, record_prop_coverage
try:
    from test_oddspapi_scan import (
        NOW, FakeClient, FakePropContext, book, market, simple_market,
    )
except ImportError:  # ejecución como paquete tests.*
    from tests.test_oddspapi_scan import (
        NOW, FakeClient, FakePropContext, book, market, simple_market,
    )

COMP_IDS = list(COMPETITIONS)


def _fixture(comp_id, hours, suffix=""):
    return {"_competition_id": comp_id,
            "_start": NOW + timedelta(hours=hours),
            "fixtureId": f"{comp_id}{suffix}"}


class BalancedFixturesTest(unittest.TestCase):
    def test_one_per_competition_before_repeating(self):
        fixtures = []
        for comp_id in COMP_IDS:
            fixtures.append(_fixture(comp_id, 30))
            fixtures.append(_fixture(comp_id, 31, "-2"))
        chosen = _balanced_fixtures(fixtures, len(COMP_IDS), NOW)
        self.assertEqual(
            {f["_competition_id"] for f in chosen}, set(COMP_IDS))
        chosen12 = _balanced_fixtures(fixtures, 2 * len(COMP_IDS), NOW)
        for comp_id in COMP_IDS:
            self.assertEqual(
                sum(f["_competition_id"] == comp_id
                    for f in chosen12), 2)

    def test_rotation_covers_all_competitions_over_slots(self):
        # Tope 4 < 6 competiciones, todo lejos: la rotación por
        # tramo hace que en 3 tramos todas hayan entrado alguna vez.
        seen = set()
        for slot in range(9):
            now = NOW + timedelta(hours=12 * slot)
            fixtures = [{**_fixture(comp_id, 40),
                         "_start": now + timedelta(hours=40)}
                        for comp_id in COMP_IDS]
            chosen = _balanced_fixtures(fixtures, 4, now)
            self.assertEqual(len(chosen), 4)
            seen |= {f["_competition_id"] for f in chosen}
        self.assertEqual(seen, set(COMP_IDS))

    def test_imminent_fixture_not_taped_by_rotation(self):
        # Todo lejos salvo un partido en 1 h de la competición que
        # la rotación dejaría fuera: con 1 hueco entra el inminente.
        fixtures = [_fixture(comp_id, 40) for comp_id in COMP_IDS]
        fixtures.append(_fixture("ligue_1", 1, "-soon"))
        chosen = _balanced_fixtures(fixtures, 1, NOW)
        self.assertEqual(chosen[0]["fixtureId"], "ligue_1-soon")

    def test_imminent_same_competition_before_far_fixtures(self):
        fixtures = [_fixture(comp_id, 40) for comp_id in COMP_IDS]
        fixtures.append(_fixture("nba", 2, "-a"))
        fixtures.append(_fixture("nba", 3, "-b"))
        chosen = _balanced_fixtures(fixtures, 3, NOW)
        self.assertEqual(
            [f["fixtureId"] for f in chosen[:2]], ["nba-a", "nba-b"])
        # El tercer hueco va a otra competición, no a repetir NBA.
        self.assertNotEqual(chosen[2]["_competition_id"], "nba")

    def test_last_chance_competition_before_far_one(self):
        # Una liga empieza en 10 h (no habrá otro escaneo antes) y
        # otra en 40 h: con 1 hueco y sin inminentes manda la de
        # última oportunidad aunque la rotación favorezca a la otra.
        fixtures = [_fixture("laliga", 40), _fixture("bundesliga", 10)]
        chosen = _balanced_fixtures(fixtures, 1, NOW)
        self.assertEqual(chosen[0]["_competition_id"], "bundesliga")


# -- payload con los cinco mercados acordados + tapones -------------

PROP_MARKETS = [
    # (marketId, marketType, línea, cuota más, cuota menos)
    (111900, "playertotals-points", 24.5, 1.75, 2.00),
    (111910, "playertotals-rebounds", 9.5, 1.75, 2.00),
    (111920, "playertotals-assists", 6.5, 1.75, 2.00),
    (111930, "playertotals-3pointers", 0.5, 1.60, 2.20),
    (111940, "playertotals-ptsassreb", 44.5, 1.90, 1.85),
    (111950, "playertotals-blocks", 0.5, 1.80, 1.90),
]
FIVE_STATS = {
    "player_points", "player_rebounds", "player_assists",
    "player_threes", "player_points_rebounds_assists",
}


def all_props_markets():
    markets = [{
        "marketId": 111, "marketName": "Winner", "playerProp": False,
        "sportId": 11, "handicap": 0.0, "period": "result",
        "marketType": "moneyline", "outcomes": [
            {"outcomeId": 111, "outcomeName": "1"},
            {"outcomeId": 112, "outcomeName": "2"}]}]
    for market_id, market_type, line, _over, _under in PROP_MARKETS:
        markets.append({
            "marketId": market_id, "marketName": market_type,
            "playerProp": True, "sportId": 11, "handicap": line,
            "period": "result", "marketType": market_type,
            "outcomes": [
                {"outcomeId": market_id, "outcomeName": "Over"},
                {"outcomeId": market_id + 1, "outcomeName": "Under"}]})
    return markets


def all_props_odds():
    winamax = {"111": simple_market({111: 3.20, 112: 1.36})}
    for market_id, _type, _line, over, under in PROP_MARKETS:
        winamax[str(market_id)] = market({
            market_id: {"607468": (over, True, False, "Jokic, Nikola")},
            market_id + 1: {
                "607468": (under, True, False, "Jokic, Nikola")},
        })
    return {"fixtureId": "fx1", "bookmakerOdds": {
        "winamax.es": book(winamax),
        "pinnacle": book({"111": simple_market({111: 2.81, 112: 1.502})}),
        "polymarket": book(
            {"111": simple_market({111: 2.941, 112: 1.493})}),
    }}


class AllPropsClient(FakeClient):
    def markets(self):
        self._count("markets")
        return all_props_markets()

    def odds(self, fixture_id, **params):
        self._count("odds")
        return all_props_odds()


class _CloseContext(FakePropContext):
    class _Espn:
        def player_gamelog(self, athlete_id):
            return [{
                "date": "2026-12-14T02:30:00+00:00",
                "event_id": "g1", "opponent": "Utah Jazz",
                "minutes": 35.0,
                "player_points": 30.0, "player_rebounds": 12.0,
                "player_assists": 9.0, "player_threes": 2.0,
                "player_points_rebounds_assists": 51.0,
                "home_score": 110.0, "away_score": 115.0,
                "score": None,
            }]

    def __init__(self):
        self.espn = self._Espn()


class PropCoverageTest(unittest.TestCase):
    def make_scanner(self, tmp, client):
        return OddsPapiScanner(
            client, cache_path=Path(tmp) / "catalog.json",
            prop_context=FakePropContext(), now=NOW,
            max_alerts_per_fixture=10)

    def test_five_markets_evaluated_alert_and_coverage(self):
        with tempfile.TemporaryDirectory() as tmp:
            result = self.make_scanner(tmp, AllPropsClient()).scan(
                competition_ids=["nba"], apply_pacing=False,
                max_requests=20)
        # Cobertura: cinco acordados evaluados; tapones solo contados.
        for stat in FIVE_STATS:
            entry = result.prop_coverage[stat]
            self.assertEqual(
                (entry["seen_lines"], entry["active_lines"],
                 entry["evaluated_lines"], entry["evaluated_sides"]),
                (1, 1, 1, 2), stat)
        blocks = result.prop_coverage["playertotals-blocks"]
        self.assertEqual(
            (blocks["seen_lines"], blocks["active_lines"],
             blocks["evaluated_lines"], blocks["in_scope"]),
            (1, 1, 0, False))
        # Las cinco se evalúan; sin doble conteo de frecuencia solo
        # alertan las que el modelo también confirma.
        evaluated = [e for e in result.evaluations
                     if hasattr(e, "stat")]
        self.assertEqual({e.stat for e in evaluated}, FIVE_STATS)
        alert_stats = {e.stat for e in evaluated
                       if e.side == "over" and e.status == "alerta"}
        # Modelo v2 calibrado: asistencias del fixture baja a
        # cerca (probabilidad menos extrema), no se baja el listón.
        self.assertEqual(alert_stats, {"player_threes"})
        self.assertTrue(any("Cobertura de props" in n
                            and "tapones 1 activas" in n
                            for n in result.notes))
        self.assertEqual(
            result.fixtures_by_competition_selected, {"nba": 1})

    def test_five_markets_close_and_performance_by_market(self):
        with tempfile.TemporaryDirectory() as tmp:
            result = self.make_scanner(tmp, AllPropsClient()).scan(
                competition_ids=["nba"], apply_pacing=False,
                max_requests=20)
        conn = connect(":memory:")
        record_evaluations(conn, result.evaluations, source="scan",
                           created_at=NOW.isoformat())
        record_prop_coverage(
            conn, result.prop_coverage, source="scan",
            basketball_fixtures_observed=(
                result.basketball_fixtures_scanned),
            observed_at=NOW.isoformat())
        stats = close_nba_player_alerts(
            conn, _CloseContext(),
            now=datetime(2026, 12, 15, tzinfo=timezone.utc))
        self.assertEqual(stats["closed"], 10)  # 5 mercados x 2 lados
        payload = build_performance(conn, now=NOW)
        by_market = payload["evaluations"]["by_market"]
        for label in ("Puntos del jugador", "Rebotes del jugador",
                      "Asistencias del jugador",
                      "Triples del jugador",
                      "Puntos + rebotes + asistencias del jugador"):
            self.assertEqual(by_market[label]["n"], 2, label)
            self.assertEqual(by_market[label]["won"], 1, label)
        coverage = payload["market_coverage"]
        self.assertIsNotNone(coverage["latest_feed_observation"])
        for stat in FIVE_STATS:
            entry = coverage["prop_markets"][stat]
            self.assertEqual(entry["evaluated_lines"], 1, stat)
            self.assertEqual(entry["closed_sides"], 2, stat)
            self.assertIn("con línea activa", entry["feed_status"])
        blocks = coverage["prop_markets"]["playertotals-blocks"]
        self.assertEqual(blocks["evaluated_lines"], 0)
        self.assertFalse(blocks["in_scope"])

    def test_coverage_format_says_no_active_line(self):
        text = format_prop_coverage({
            stat: {"stat": stat, "label": label, "in_scope": True,
                   "seen_lines": 0, "active_lines": 0,
                   "inactive_or_incomplete_lines": 0,
                   "evaluated_lines": 0, "evaluated_sides": 0}
            for stat, label in (
                ("player_points", "puntos"),
                ("player_rebounds", "rebotes"))})
        self.assertIn("puntos 0 activas/0 vistas", text)
        self.assertIn("sin línea activa en el feed", text)

    def test_study_reports_coverage(self):
        with tempfile.TemporaryDirectory() as tmp:
            result = self.make_scanner(tmp, AllPropsClient()).study(
                competition_ids=["nba"], window_hours=48)
        self.assertEqual(result.basketball_fixtures_observed, 1)
        text = format_estudio(result, generated_at=NOW, window_hours=48)
        self.assertIn("## Cobertura de props NBA", text)
        self.assertIn("puntos 1 activas/1 vistas, 1 evaluadas", text)
        self.assertIn("tapones 1 activas/1 vistas, 0 evaluadas", text)


class PerformanceByLeagueTest(unittest.TestCase):
    def test_football_by_competition_always_eight_competitions(self):
        conn = connect(":memory:")
        base = dict(
            created_at="2026-12-14T12:00:00+00:00", source="scan",
            sport="football", event="A vs B",
            start_time="2026-12-14T20:00:00+00:00", market="1X2",
            market_family="1x2", outcome="A", bookmaker="Winamax ES",
            candidate_odds=2.0, fair_probability=0.55, ev=0.10,
            status="cerca", confidence="baja",
            window_bucket="6-12h", result="won")
        for index, (league, comp_id) in enumerate((
                ("LaLiga", "laliga"), ("Bundesliga", "bundesliga"))):
            cols = {**base, "fixture_id": f"f{index}",
                    "competition": league, "competition_id": comp_id,
                    "dedupe_key": f"league-{index}"}
            names = ",".join(cols)
            marks = ",".join("?" * len(cols))
            conn.execute(
                f"INSERT INTO evaluations ({names}) VALUES ({marks})",
                list(cols.values()))
        conn.commit()
        payload = build_performance(conn, now=NOW)
        by_league = payload["football_by_competition"]
        self.assertEqual(
            set(by_league),
            {"LaLiga", "Premier League", "Bundesliga", "Serie A",
             "Ligue 1", "Champions League", "Europa League",
             "Conference League"})
        self.assertEqual(by_league["LaLiga"]["n"], 1)
        self.assertEqual(by_league["Bundesliga"]["n"], 1)
        # Sin evaluaciones: cero explícito, no desaparición.
        self.assertEqual(by_league["Ligue 1"]["n"], 0)
        self.assertEqual(by_league["Ligue 1"]["n_total"], 0)
        self.assertEqual(
            payload["evaluations"]["by_competition"]["LaLiga"]["n"], 1)
        # Sin foto del feed: no se afirma que falten líneas.
        coverage = payload["market_coverage"]
        self.assertIsNone(coverage["latest_feed_observation"])
        self.assertIn(
            "sin observación",
            coverage["prop_markets"]["player_points"]["feed_status"])


if __name__ == "__main__":
    unittest.main()
