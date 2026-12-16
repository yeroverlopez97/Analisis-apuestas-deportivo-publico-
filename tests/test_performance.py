"""Precisión medible: cierre total, CLV honesto y rendimiento."""
import sqlite3
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path

from bot.core import devig
from bot.nba_close import close_nba_game_evaluations, \
    close_nba_player_alerts
from bot.performance import apply_closing_snapshots, \
    build_performance
from bot.storage import close_football_evaluations, connect

NOW = datetime(2026, 12, 16, 15, 0, tzinfo=timezone.utc)


class _FakeEspn:
    def __init__(self, gamelogs):
        self.gamelogs = gamelogs

    def player_gamelog(self, athlete_id):
        return self.gamelogs[athlete_id]


class _FakeContext:
    def __init__(self, players, gamelogs):
        self.players = players
        self.espn = _FakeEspn(gamelogs)

    def player_stats(self, name):
        athlete_id = self.players.get(name)
        return {"player": name, "player_id": athlete_id} \
            if athlete_id else None


def _eval(conn, **kw):
    cols = dict(
        created_at="2026-12-14T21:15:00+00:00", source="scan",
        fixture_id="f1", competition="NBA", competition_id="nba",
        sport="basketball",
        event="Detroit Pistons vs Brooklyn Nets",
        start_time="2026-12-15T00:00:00+00:00",
        market="Rebotes del jugador",
        market_family="prop:player_rebounds",
        outcome="Mikel Brown · Menos de 2,5 rebotes",
        bookmaker="Winamax ES", candidate_odds=1.74,
        fair_probability=0.62, ev=0.08, status="sin valor",
        confidence="baja", window_bucket="1-3h",
        dedupe_key=f"key-{id(kw)}-{kw.get('outcome', '')}",
        player="Mikel Brown", line=2.5, side="under")
    cols.update(kw)
    names = ",".join(cols)
    marks = ",".join("?" * len(cols))
    cur = conn.execute(
        f"INSERT INTO evaluations ({names}) VALUES ({marks})",
        list(cols.values()))
    conn.commit()
    return cur.lastrowid


class PerformanceTest(unittest.TestCase):
    def setUp(self):
        self.conn = connect(":memory:")

    def test_non_alert_prop_closes_and_is_idempotent(self):
        eval_id = _eval(self.conn, status="cerca")
        games = [{"date": "2026-12-15T00:00:00+00:00",
                  "event_id": "1", "opponent": "Detroit Pistons",
                  "minutes": 31.0, "player_rebounds": 2.0,
                  "home_score": 106.0, "away_score": 108.0,
                  "score": None}]
        ctx = _FakeContext({"Mikel Brown": "5101761"},
                           {"5101761": games})
        stats = close_nba_player_alerts(self.conn, ctx, now=NOW)
        self.assertEqual(stats["closed"], 1)
        self.assertEqual(stats["closed_alerts"], 0)
        row = self.conn.execute(
            "SELECT result, close_note FROM evaluations WHERE id = ?",
            (eval_id,)).fetchone()
        self.assertEqual(tuple(row), ("won", None))
        again = close_nba_player_alerts(self.conn, ctx, now=NOW)
        self.assertEqual(again["closed"], 0)
        self.assertEqual(again["pending"], 0)

    def test_prop_integer_line_push_is_void(self):
        _eval(self.conn, line=2.0,
              outcome="Mikel Brown · Menos de 2 rebotes")
        games = [{"date": "2026-12-15T00:00:00+00:00",
                  "event_id": "1", "opponent": "Detroit Pistons",
                  "minutes": 31.0, "player_rebounds": 2.0,
                  "home_score": 106.0, "away_score": 108.0,
                  "score": None}]
        ctx = _FakeContext({"Mikel Brown": "5101761"},
                           {"5101761": games})
        stats = close_nba_player_alerts(self.conn, ctx, now=NOW)
        self.assertEqual(stats["void"], 1)
        self.assertEqual(self.conn.execute(
            "SELECT result FROM evaluations").fetchone()[0], "void")

    def test_nba_game_markets_close_with_push(self):
        base = dict(player=None, line=None, side=None)
        _eval(self.conn, **base, market="Ganador",
              market_family="moneyline", outcome="Brooklyn Nets",
              dedupe_key="g1")
        _eval(self.conn, **base, market="Hándicap de puntos",
              market_family="spreads", outcome="Brooklyn Nets -2",
              dedupe_key="g2")
        _eval(self.conn, **base, market="Total de puntos",
              market_family="totals", outcome="Más de 214 puntos",
              dedupe_key="g3")
        games = [{
            "game_id": "1", "state": "post", "status_name": "STATUS_FINAL",
            "status": "Final", "start_utc": "2026-12-15T00:00:00Z",
            "home": {"team": "DET", "team_name": "Detroit Pistons",
                     "score": 106},
            "away": {"team": "BKN", "team_name": "Brooklyn Nets",
                     "score": 108}}]
        stats = close_nba_game_evaluations(self.conn, games, now=NOW)
        self.assertEqual(stats["closed"], 3)
        self.assertEqual(stats["void"], 2)  # hándicap -2 y total 214
        results = [r[0] for r in self.conn.execute(
            "SELECT result FROM evaluations ORDER BY id")]
        self.assertEqual(results, ["won", "void", "void"])
        again = close_nba_game_evaluations(self.conn, games, now=NOW)
        self.assertEqual(again["closed"], 0)

    def test_football_close_void_and_postponed(self):
        base = dict(sport="football", competition="LaLiga",
                    competition_id="laliga",
                    event="Espanyol Barcelona vs RC Celta de Vigo",
                    start_time="2026-12-14T20:00:00+00:00",
                    player=None, line=None, side=None)
        _eval(self.conn, **base, market="Más/menos 2 goles",
              market_family="totals", outcome="Más de 2 goles",
              dedupe_key="f1")
        _eval(self.conn, **base, market="1X2", market_family="1x2",
              outcome="Empate", dedupe_key="f2")
        postponed = _eval(
            self.conn, **{**base, "event": "Real Madrid vs Sevilla",
                          "start_time": "2026-12-14T20:00:00+00:00"},
            market="1X2", market_family="1x2", outcome="Real Madrid",
            dedupe_key="f3")
        matches = [
            {"event_id": "m1", "competition_id": "laliga",
             "start_utc": "2026-12-14T20:00:00Z", "state": "post",
             "status_name": "STATUS_FULL_TIME", "status": "FT",
             "home": {"team": "Espanyol", "score": 1},
             "away": {"team": "Celta de Vigo", "score": 1}},
            {"event_id": "m2", "competition_id": "laliga",
             "start_utc": "2026-12-14T20:00:00Z", "state": "pre",
             "status_name": "STATUS_POSTPONED", "status": "Postponed",
             "home": {"team": "Real Madrid", "score": None},
             "away": {"team": "Sevilla", "score": None}},
        ]
        stats = close_football_evaluations(self.conn, matches, now=NOW)
        self.assertEqual(stats["closed"], 2)
        self.assertEqual(stats["void"], 1)
        self.assertEqual(stats["postponed"], 1)
        row = self.conn.execute(
            "SELECT result, close_note FROM evaluations WHERE id = ?",
            (postponed,)).fetchone()
        self.assertIsNone(row["result"])
        self.assertIn("aplazado", row["close_note"])

    def test_clv_only_with_snapshot_within_60_minutes(self):
        early = _eval(
            self.conn, created_at="2026-12-14T12:00:00+00:00",
            candidate_odds=2.00, dedupe_key="clv-early",
            window_bucket="12-24h")
        _eval(self.conn, created_at="2026-12-14T23:30:00+00:00",
              candidate_odds=1.80, dedupe_key="clv-late",
              window_bucket="<1h")
        # Lado contrario de la misma foto de cierre: sin él no hay
        # probabilidad justa (de-vig del par) y el CLV queda nulo.
        _eval(self.conn, created_at="2026-12-14T23:30:00+00:00",
              candidate_odds=2.00, dedupe_key="clv-late-over",
              window_bucket="<1h", side="over",
              outcome="Mikel Brown · Más de 2,5 rebotes")
        far = _eval(
            self.conn, fixture_id="f2",
            event="Charlotte Hornets vs Toronto Raptors",
            outcome="Otro · Más de 1,5 triples", player="Otro",
            created_at="2026-12-14T12:00:00+00:00",
            candidate_odds=2.00, dedupe_key="clv-far-early",
            window_bucket="12-24h")
        _eval(self.conn, fixture_id="f2",
              event="Charlotte Hornets vs Toronto Raptors",
              outcome="Otro · Más de 1,5 triples", player="Otro",
              created_at="2026-12-14T20:00:00+00:00",
              candidate_odds=1.80, dedupe_key="clv-far-late",
              window_bucket="3-6h")
        stats = apply_closing_snapshots(self.conn)
        self.assertEqual(stats["evaluations_updated"], 1)
        row = self.conn.execute(
            "SELECT closing_odds, clv, closing_source, "
            "closing_minutes_to_start FROM evaluations WHERE id = ?",
            (early,)).fetchone()
        self.assertEqual(row["closing_odds"], 1.80)
        # CLV justo sin margen, no el ratio crudo 2,00/1,80-1
        # (+11,1 %): el par de cierre 1,80/2,00 de-vigado da una
        # probabilidad justa del menos de ~52,8 %.
        fair_under = devig({"under": 1.80, "over": 2.00},
                           method="shin")["under"]
        self.assertAlmostEqual(row["clv"], 2.00 * fair_under - 1)
        self.assertLess(row["clv"], 2.00 / 1.80 - 1)
        self.assertEqual(row["closing_source"],
                         "evaluations_snapshot")
        self.assertEqual(row["closing_minutes_to_start"], 30.0)
        far_row = self.conn.execute(
            "SELECT closing_odds, clv FROM evaluations WHERE id = ?",
            (far,)).fetchone()
        self.assertEqual(tuple(far_row), (None, None))
        # Idempotente: segunda pasada no reescribe.
        self.assertEqual(
            apply_closing_snapshots(self.conn)["evaluations_updated"],
            0)

    def test_aggregates_dedupe_segments_and_small_sample(self):
        _eval(self.conn, result="won", candidate_odds=2.0,
              dedupe_key="a1", status="alerta", confidence="alta")
        # Misma selección reevaluada: no debe inflar n.
        _eval(self.conn, result="won", candidate_odds=1.80,
              dedupe_key="a2", status="alerta", confidence="alta",
              created_at="2026-12-14T23:30:00+00:00",
              window_bucket="<1h")
        _eval(self.conn, fixture_id="f2", result="lost",
              candidate_odds=1.50, dedupe_key="a3",
              outcome="Otro · Más de 1,5 triples", player="Otro",
              market="Triples del jugador",
              market_family="prop:player_threes")
        _eval(self.conn, fixture_id="f3", result="void",
              candidate_odds=1.90, dedupe_key="a4",
              outcome="Otro · Más de 2 rebotes", player="Otro",
              line=2.0)
        _eval(self.conn, fixture_id="f4", result=None,
              dedupe_key="a5", outcome="Futuro · Más de 1,5 triples",
              player="Futuro", market="Triples del jugador",
              market_family="prop:player_threes",
              start_time="2026-12-20T00:00:00+00:00")
        payload = build_performance(self.conn, now=NOW)
        coverage = payload["coverage"]
        self.assertEqual(coverage["evaluations_raw_total"], 5)
        self.assertEqual(coverage["evaluations_deduped_total"], 4)
        self.assertEqual(coverage["evaluations_deduped_closed"], 3)
        self.assertEqual(
            coverage["pending_reasons"]["partido aún no jugado"], 1)
        overall = payload["evaluations"]["overall"]
        self.assertEqual(
            (overall["n"], overall["won"], overall["lost"],
             overall["push"]), (3, 1, 1, 1))
        self.assertEqual(overall["hit_rate"], 0.5)
        self.assertAlmostEqual(overall["roi_flat"], 0.0)
        self.assertTrue(overall["small_sample"])
        self.assertIn("muestra pequeña",
                      overall["small_sample_warning"])
        self.assertEqual(
            payload["evaluations"]["by_status"]["alerta"]["n"], 1)
        self.assertEqual(
            payload["evaluations"]["by_market"]
            ["Triples del jugador"]["n"], 1)
        self.assertTrue(payload["generated_at"].endswith("+00:00")
                        or payload["generated_at"].endswith("+01:00"))

    def test_prop_dnp_con_evidencia_cierra_void(self):
        # Auditoría 2026-12-16: sin fila en el gamelog esa fecha
        # pero jugó después -> no jugó -> void, no pendiente eterno.
        eval_id = _eval(self.conn, status="alerta")
        games = [{"date": "2026-12-16T00:00:00+00:00",
                  "event_id": "2", "opponent": "Boston Celtics",
                  "minutes": 28.0, "player_rebounds": 5.0,
                  "home_score": 100.0, "away_score": 99.0,
                  "score": None}]
        ctx = _FakeContext({"Mikel Brown": "5101761"},
                           {"5101761": games})
        stats = close_nba_player_alerts(self.conn, ctx, now=NOW)
        self.assertEqual((stats["closed"], stats["void"],
                          stats["dnp_void"]), (1, 1, 1))
        row = self.conn.execute(
            "SELECT result, result_detail FROM evaluations "
            "WHERE id = ?", (eval_id,)).fetchone()
        self.assertEqual(row["result"], "void")
        self.assertIn("No jugó", row["result_detail"])
        # Idempotente.
        self.assertEqual(
            close_nba_player_alerts(self.conn, ctx, now=NOW)["closed"],
            0)

    def test_prop_sin_evidencia_dnp_sigue_pendiente(self):
        # Sin partido posterior (lesión larga / gamelog sin
        # actualizar) no se inventa el void.
        _eval(self.conn)
        games = [{"date": "2026-12-12T00:00:00+00:00",
                  "event_id": "0", "opponent": "Boston Celtics",
                  "minutes": 28.0, "player_rebounds": 5.0,
                  "home_score": 100.0, "away_score": 99.0,
                  "score": None}]
        ctx = _FakeContext({"Mikel Brown": "5101761"},
                           {"5101761": games})
        stats = close_nba_player_alerts(self.conn, ctx, now=NOW)
        self.assertEqual((stats["closed"], stats["unmatched"]), (0, 1))
        self.assertIsNone(self.conn.execute(
            "SELECT result FROM evaluations").fetchone()[0])

    def test_clv_justo_partido_y_sin_par_prop_nulo(self):
        # Partido: la foto guarda la prob. justa de referencias.
        early = _eval(
            self.conn, player=None, line=None, side=None,
            market="Ganador", market_family="moneyline",
            outcome="Brooklyn Nets", candidate_odds=2.00,
            fair_probability=0.52, dedupe_key="clv-game-early",
            created_at="2026-12-14T12:00:00+00:00",
            window_bucket="12-24h")
        _eval(self.conn, player=None, line=None, side=None,
              market="Ganador", market_family="moneyline",
              outcome="Brooklyn Nets", candidate_odds=1.90,
              fair_probability=0.50, dedupe_key="clv-game-late",
              created_at="2026-12-14T23:30:00+00:00",
              window_bucket="<1h")
        # Prop sin lado contrario en la foto: closing_odds sí,
        # CLV nulo (el ratio crudo inflaría por el margen).
        prop = _eval(self.conn, fixture_id="f9",
                     candidate_odds=2.00, dedupe_key="clv-prop-early",
                     created_at="2026-12-14T12:00:00+00:00",
                     window_bucket="12-24h")
        _eval(self.conn, fixture_id="f9", candidate_odds=1.90,
              dedupe_key="clv-prop-late",
              created_at="2026-12-14T23:30:00+00:00",
              window_bucket="<1h")
        apply_closing_snapshots(self.conn)
        row = self.conn.execute(
            "SELECT closing_odds, clv FROM evaluations WHERE id = ?",
            (early,)).fetchone()
        # Tomar 2,00 y cerrar justo al 50 % = CLV 0, no +5,3 %.
        self.assertEqual(row["closing_odds"], 1.90)
        self.assertAlmostEqual(row["clv"], 0.0)
        prop_row = self.conn.execute(
            "SELECT closing_odds, clv FROM evaluations WHERE id = ?",
            (prop,)).fetchone()
        self.assertEqual(tuple(prop_row), (1.90, None))

    def test_clv_no_usa_la_revancha(self):
        # Mismo cruce otra jornada (fixture de reserva igual):
        # la foto tardía es de otro partido, no cierre de este.
        early = _eval(
            self.conn, fixture_id="NBA|Detroit Pistons vs Brooklyn Nets",
            candidate_odds=2.00, dedupe_key="clv-rematch-early",
            created_at="2026-12-14T12:00:00+00:00",
            window_bucket="12-24h")
        _eval(self.conn,
              fixture_id="NBA|Detroit Pistons vs Brooklyn Nets",
              candidate_odds=1.80, dedupe_key="clv-rematch-late",
              created_at="2026-12-21T23:30:00+00:00",
              start_time="2026-12-22T00:00:00+00:00",
              window_bucket="<1h")
        stats = apply_closing_snapshots(self.conn)
        self.assertEqual(stats["evaluations_updated"], 0)
        self.assertEqual(tuple(self.conn.execute(
            "SELECT closing_odds, clv FROM evaluations WHERE id = ?",
            (early,)).fetchone()), (None, None))

    def test_schema_migration_adds_closing_columns(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "old.sqlite"
            old = sqlite3.connect(path)
            old.execute(
                "CREATE TABLE alerts (id INTEGER PRIMARY KEY, "
                "created_at TEXT, competition TEXT, event TEXT, "
                "market TEXT, outcome TEXT, bookmaker TEXT, "
                "candidate_odds REAL, fair_probability REAL, "
                "fair_odds REAL, ev REAL, threshold REAL, source TEXT, "
                "is_demo INTEGER, closing_odds REAL, clv REAL, "
                "result TEXT, phase TEXT, event_minute INTEGER, "
                "score TEXT)")
            old.execute(
                "CREATE TABLE evaluations (id INTEGER PRIMARY KEY, "
                "created_at TEXT, source TEXT, fixture_id TEXT, "
                "competition TEXT, competition_id TEXT, sport TEXT, "
                "event TEXT, start_time TEXT, market TEXT, "
                "market_family TEXT, outcome TEXT, bookmaker TEXT, "
                "candidate_odds REAL, reference_odds TEXT, "
                "reference_label TEXT, fair_probability REAL, ev REAL, "
                "threshold REAL, status TEXT, confidence TEXT, "
                "reason TEXT, quality REAL, minutes_to_start REAL, "
                "window_bucket TEXT, dedupe_key TEXT UNIQUE, "
                "player TEXT, line REAL, side TEXT, "
                "closing_odds REAL, clv REAL, result TEXT)")
            old.commit()
            old.close()
            conn = connect(path)
            for table in ("alerts", "evaluations"):
                columns = {r[1] for r in conn.execute(
                    f"PRAGMA table_info({table})")}
                self.assertTrue(
                    {"closing_source", "closing_snapshot_at",
                     "closing_minutes_to_start", "close_note"}
                    <= columns)
            conn.close()


if __name__ == "__main__":
    unittest.main()
