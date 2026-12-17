"""Precisión medible: cierre total, CLV honesto y rendimiento.

Fase 1 aprobada por el usuario (2026-12-16). La app solo puede decir
si precisa si cierra también lo que NO alertó: cerrar solo alertas
esconde el sesgo de selección. Este módulo:

1. Cierra todas las evaluaciones pasadas cerrables con ESPN
   gratuito (props NBA por gamelog, partidos NBA y fútbol por
   marcador), en los mismos hooks donde ya corría el cierre NBA
   al empezar --scan/--estudio. Idempotente; futuro, aplazado o
   sin casar queda pendiente con `close_note`.
2. CLV solo con foto tardía real: una reevaluación posterior de la
   misma selección, en la misma casa, registrada como máximo
   60 minutos antes del inicio. Si la última foto está más lejos,
   NO es cuota de cierre y closing_odds/clv quedan NULL. Nunca se
   inventa una cuota ni se gasta OddsPapi para buscarla. El CLV es
   JUSTO (sin margen): cuota tomada × probabilidad justa de cierre
   − 1, no cuota tomada / cuota de cierre cruda − 1. La cuota cruda
   de Winamax lleva su margen: tomar 2,00 y cerrar 1,90/1,90 no es
   +5,3 % de ventaja, es 0 % contra el 50 % justo. En partidos la
   probabilidad justa sale de la foto (referencias de-vig); en
   props, del de-vig Shin del par más/menos de la foto de cierre.
   Sin par completo de prop, closing_odds se anota y clv queda
   NULL: mejor sin CLV que con un CLV inflado por el margen.
3. Exporta data/panel-rendimiento.json para el panel: cobertura y
   agregados de alertas y evaluaciones por deporte, competición
   (con las cinco ligas de fútbol siempre presentes, también a
   cero), mercado, confianza y estado, con aviso de muestra
   pequeña (n<50), más la cobertura de props por tipo: evaluado
   histórico y última observación real del feed, para poder decir
   «sin línea Winamax en el feed» sin inventarla.

Deduplicación de evaluaciones para agregados: una fila por
fixture+mercado+selección, la PRIMERA registrada (la foto con la
que el sistema vio la selección por primera vez). Reescanear la
misma selección en otra ventana no infla n ni el ROI. La cobertura
bruta (filas totales) se exporta aparte de la deduplicada.

ROI plano hipotético: 1 unidad por selección cerrada, push/void
devuelve la unidad (profit 0 y cuenta en el denominador). No es
bankroll ni dinero real: ninguna alerta consta apostada sin
confirmación de el usuario.
"""
from __future__ import annotations

import json
import sqlite3
from collections import Counter, defaultdict
from datetime import datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

from .core import devig
from .nba_close import close_nba_game_evaluations, close_nba_player_alerts
from .panel_sync import collect_panel_alerts
from .player_props import STAT_LABELS_ES
from .storage import close_football_evaluations, latest_prop_coverage

CANARY = ZoneInfo("Atlantic/Canary")
# Criterio de cuota de cierre: foto posterior a la fila evaluada y
# registrada <=60 min antes del inicio. Más lejos = foto tardía,
# útil como contexto, pero no cierre ni CLV.
CLOSING_MAX_MINUTES_TO_START = 60.0
SMALL_SAMPLE_N = 50
RESULTS = ("won", "lost", "void")
FOOTBALL_LEAGUES = ("LaLiga", "Premier League", "Bundesliga",
                    "Serie A", "Ligue 1", "Champions League",
                    "Europa League", "Conference League")
PROP_MARKET_ORDER = (
    "player_points", "player_rebounds", "player_assists",
    "player_threes", "player_points_rebounds_assists",
)
PROP_MARKET_SHORT_LABELS = {
    "player_points": "puntos",
    "player_rebounds": "rebotes",
    "player_assists": "asistencias",
    "player_threes": "triples",
    "player_points_rebounds_assists": "puntos+rebotes+asistencias",
}


def _parse_time(text) -> datetime | None:
    if not text:
        return None
    try:
        parsed = datetime.fromisoformat(str(text).replace("Z", "+00:00"))
    except ValueError:
        return None
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)


def _normalise_outcome(outcome: str, player: str | None) -> str:
    if player and outcome.startswith(player + " · "):
        return outcome[len(player) + 3:]
    return outcome


# -- CLV desde fotos ya guardadas -------------------------------------------

def _snapshot_fair_probability(snap: dict,
                               evaluations: list[dict]) -> float | None:
    """Probabilidad justa de cierre de la foto, o None si no consta.

    Partido: la foto guarda la probabilidad justa combinada de las
    referencias (de-vig Shin ponderado). Prop: esa columna es la
    probabilidad del modelo, NO la del mercado, así que se de-viga
    el par más/menos de Winamax de la misma foto (lado contrario
    del mismo jugador/línea registrado a <=10 min, misma pasada).
    Línea entera de prop: hay empate posible y el de-vig binario
    repartiría la masa del empate entre ganar/perder; sin una
    estimación del empate no hay CLV justo -> None.
    """
    if not snap.get("player"):
        fair = snap.get("fair_probability")
        return float(fair) if fair is not None and 0.0 < fair < 1.0 \
            else None
    line, side = snap.get("line"), snap.get("side")
    if line is None or side not in ("over", "under"):
        return None
    if float(line).is_integer():
        return None
    snap_at = _parse_time(snap.get("created_at"))
    opposite = "under" if side == "over" else "over"
    best = None
    for row in evaluations:
        if (row.get("fixture_id") != snap.get("fixture_id")
                or row.get("market") != snap.get("market")
                or row.get("player") != snap.get("player")
                or row.get("line") != line
                or row.get("side") != opposite
                or row.get("bookmaker") != snap.get("bookmaker")):
            continue
        created = _parse_time(row.get("created_at"))
        if created is None or snap_at is None:
            continue
        gap = abs((created - snap_at).total_seconds())
        if gap > 10 * 60:
            continue
        if best is None or gap < best[0]:
            best = (gap, row)
    if best is None:
        return None
    try:
        fair = devig({side: float(snap["candidate_odds"]),
                      opposite: float(best[1]["candidate_odds"])},
                     method="shin")
    except (TypeError, ValueError):
        return None
    return fair[side]


def _fair_clv(candidate_odds: float, snap: dict,
              evaluations: list[dict]) -> float | None:
    """CLV justo: cuota tomada × prob. justa de cierre − 1."""
    fair = _snapshot_fair_probability(snap, evaluations)
    if fair is None or not candidate_odds or candidate_odds <= 1.0:
        return None
    return float(candidate_odds) * fair - 1.0


def apply_closing_snapshots(conn: sqlite3.Connection) -> dict:
    """Anota closing_odds/CLV desde reevaluaciones tardías guardadas.

    Para cada evaluación y alerta real sin cuota de cierre, busca la
    última foto posterior de la misma selección (fixture+mercado+
    selección en evaluaciones; evento+mercado+selección en alertas,
    misma casa) registrada entre 0 y 60 min antes del inicio. Sin
    foto así, no toca nada. Idempotente: no sobrescribe cierres ya
    anotados (manuales o de una pasada anterior).
    """
    stats = {"evaluations_updated": 0, "alerts_updated": 0,
             "criterion_max_minutes_to_start":
                 CLOSING_MAX_MINUTES_TO_START}
    evaluations = [dict(r) for r in conn.execute(
        "SELECT * FROM evaluations ORDER BY created_at, id")]
    by_identity: dict[tuple, list[dict]] = defaultdict(list)
    for row in evaluations:
        by_identity[(row["fixture_id"], row["market"], row["outcome"],
                     row["bookmaker"])].append(row)

    def late_snapshot(candidates, *, after: datetime | None,
                      start: datetime | None, exclude_id=None):
        best = None
        for cand in candidates:
            if exclude_id is not None and cand["id"] == exclude_id:
                continue
            created = _parse_time(cand["created_at"])
            cand_start = _parse_time(cand.get("start_time")) or start
            if created is None or cand_start is None:
                continue
            if after is not None and created <= after:
                continue
            # Misma cita, no la revancha: la foto debe ser del
            # mismo inicio (<=12 h de diferencia). Sin inicio en la
            # fila (alertas antiguas), la foto tiene que caer en
            # las 72 h siguientes a su registro (ventana de escaneo
            # 48 h + margen); si no, podría ser el mismo cruce de
            # otra jornada y el CLV sería de otro partido. El
            # fixture_id de reserva «competición|evento» también
            # colisiona entre jornadas, de ahí la guarda aquí.
            if start is not None and \
                    abs((cand_start - start).total_seconds()) > 12 * 3600:
                continue
            if start is None and after is not None and not (
                    0 <= (cand_start - after).total_seconds()
                    <= 72 * 3600):
                continue
            minutes = (cand_start - created).total_seconds() / 60.0
            if minutes < 0 or minutes > CLOSING_MAX_MINUTES_TO_START:
                continue
            if best is None or created > _parse_time(best["created_at"]):
                best = {**cand, "_minutes": minutes}
        return best

    for row in evaluations:
        if row.get("closing_odds") is not None:
            continue
        identity = (row["fixture_id"], row["market"], row["outcome"],
                    row["bookmaker"])
        snap = late_snapshot(
            by_identity[identity],
            after=_parse_time(row["created_at"]),
            start=_parse_time(row.get("start_time")),
            exclude_id=row["id"])
        if snap is None:
            continue
        clv = _fair_clv(row["candidate_odds"], snap, evaluations)
        conn.execute(
            "UPDATE evaluations SET closing_odds = ?, clv = ?, "
            "closing_source = 'evaluations_snapshot', "
            "closing_snapshot_at = ?, closing_minutes_to_start = ? "
            "WHERE id = ? AND closing_odds IS NULL",
            (snap["candidate_odds"], clv, snap["created_at"],
             snap["_minutes"], row["id"]))
        stats["evaluations_updated"] += 1

    # Alertas: la foto vive en evaluations; se casa por evento,
    # mercado y selección normalizada (sin el prefijo del jugador).
    eval_by_event: dict[tuple, list[dict]] = defaultdict(list)
    for row in evaluations:
        key = (row["event"], row["market"],
               _normalise_outcome(row["outcome"], row.get("player")),
               row["bookmaker"])
        eval_by_event[key].append(row)
    for alert in conn.execute(
            "SELECT * FROM alerts WHERE is_demo = 0 "
            "AND closing_odds IS NULL"):
        a = dict(alert)
        key = (a["event"], a["market"], a["outcome"], a["bookmaker"])
        snap = late_snapshot(
            eval_by_event.get(key, []),
            after=_parse_time(a["created_at"]),
            start=_parse_time(a.get("start_time")))
        if snap is None:
            continue
        clv = _fair_clv(a["candidate_odds"], snap, evaluations)
        conn.execute(
            "UPDATE alerts SET closing_odds = ?, clv = ?, "
            "closing_source = 'evaluations_snapshot', "
            "closing_snapshot_at = ?, closing_minutes_to_start = ? "
            "WHERE id = ? AND closing_odds IS NULL",
            (snap["candidate_odds"], clv, snap["created_at"],
             snap["_minutes"], a["id"]))
        stats["alerts_updated"] += 1
    conn.commit()
    return stats


# -- cierre total ------------------------------------------------------------

def _needed_dates(rows, *, days_before=1, days_after=0):
    dates = set()
    for row in rows:
        start = _parse_time(row.get("start_time"))
        if start is None:
            continue
        for delta in range(-days_before, days_after + 1):
            dates.add((start + timedelta(days=delta)).date())
    return sorted(dates)


def close_all_evaluations(conn: sqlite3.Connection, *,
                          prop_context=None, nba_client=None,
                          football_client=None,
                          now: datetime | None = None) -> dict:
    """Cierra todo lo pasado cerrable con ESPN gratuito.

    Cada fuente es opcional e independiente: si una falla, se anota
    en `errors` y las demás siguen (el escaneo no depende del
    cierre). Al final aplica CLV desde fotos guardadas. Devuelve
    contadores por bloque para el informe del escaneo.
    """
    now = now or datetime.now(timezone.utc)
    report: dict = {"errors": []}

    if prop_context is not None:
        try:
            report["nba_props"] = close_nba_player_alerts(
                conn, prop_context, now=now)
        except Exception as exc:  # cierre nunca tumba el escaneo
            report["errors"].append(f"props NBA: {exc}")

    if nba_client is not None:
        open_games = [dict(r) for r in conn.execute(
            "SELECT start_time FROM evaluations WHERE result IS NULL "
            "AND player IS NULL AND (sport = 'basketball' "
            "OR competition = 'NBA') AND start_time IS NOT NULL "
            "AND start_time <= ?", (now.isoformat(),))]
        games, seen = [], set()
        for day in _needed_dates(open_games):
            try:
                for game in nba_client.scoreboard(day):
                    key = game.get("game_id") or (
                        game.get("start_utc"),
                        (game.get("home") or {}).get("team_name"),
                        (game.get("away") or {}).get("team_name"))
                    if key not in seen:
                        seen.add(key)
                        games.append(game)
            except Exception as exc:
                report["errors"].append(f"marcador NBA {day}: {exc}")
        try:
            report["nba_games"] = close_nba_game_evaluations(
                conn, games, now=now)
        except Exception as exc:
            report["errors"].append(f"partidos NBA: {exc}")

    if football_client is not None:
        open_football = [dict(r) for r in conn.execute(
            "SELECT competition_id, start_time FROM evaluations "
            "WHERE result IS NULL AND sport = 'football' "
            "AND start_time IS NOT NULL AND start_time <= ?",
            (now.isoformat(),))]
        matches, seen = [], set()
        needed = {(r["competition_id"], day)
                  for r in open_football
                  for day in _needed_dates([r], days_before=1,
                                           days_after=1)
                  if r.get("competition_id")}
        for competition_id, day in sorted(needed):
            try:
                for match in football_client.scoreboard(
                        competition_id, day):
                    key = match.get("event_id") or (
                        competition_id, match.get("start_utc"),
                        (match.get("home") or {}).get("team"),
                        (match.get("away") or {}).get("team"))
                    if key not in seen:
                        seen.add(key)
                        matches.append(match)
            except Exception as exc:
                report["errors"].append(
                    f"marcador fútbol {competition_id} {day}: {exc}")
        try:
            report["football"] = close_football_evaluations(
                conn, matches, now=now)
        except Exception as exc:
            report["errors"].append(f"fútbol: {exc}")

    report["closing_snapshots"] = apply_closing_snapshots(conn)
    return report


# -- agregados ---------------------------------------------------------------

def _mean(values):
    values = [v for v in values if v is not None]
    return sum(values) / len(values) if values else None


def _aggregate(rows: list[dict]) -> dict:
    """Métricas de un segmento ya deduplicado."""
    closed = [r for r in rows if r.get("result") in RESULTS]
    decided = [r for r in closed if r["result"] in ("won", "lost")]
    won = sum(r["result"] == "won" for r in closed)
    lost = sum(r["result"] == "lost" for r in closed)
    push = sum(r["result"] == "void" for r in closed)
    profit = sum((r["odds"] - 1.0) if r["result"] == "won"
                 else (-1.0 if r["result"] == "lost" else 0.0)
                 for r in closed)
    clv_rows = [r for r in closed if r.get("clv") is not None]
    n = len(closed)
    return {
        "n": n,
        "n_total": len(rows),
        "n_pending": len(rows) - n,
        "won": won, "lost": lost, "push": push,
        "hit_rate": (won / len(decided)) if decided else None,
        "roi_flat": (profit / n) if n else None,
        "profit_units_flat": profit if n else None,
        "mean_odds": _mean([r.get("odds") for r in closed]),
        "mean_ev": _mean([r.get("ev") for r in closed]),
        "mean_fair_probability": _mean(
            [r.get("fair_probability") for r in decided]),
        "clv_mean": _mean([r.get("clv") for r in clv_rows]),
        "clv_n": len(clv_rows),
        "small_sample": n < SMALL_SAMPLE_N,
        "small_sample_warning": (
            f"muestra pequeña (n={n} < {SMALL_SAMPLE_N}): orienta, "
            "no demuestra ventaja" if n < SMALL_SAMPLE_N else None),
    }


def _segments(rows: list[dict], key: str) -> dict:
    grouped: dict[str, list[dict]] = defaultdict(list)
    for row in rows:
        grouped[str(row.get(key) or "sin dato")].append(row)
    return {name: _aggregate(group)
            for name, group in sorted(grouped.items())}


def _alert_rows(conn: sqlite3.Connection) -> list[dict]:
    """Alertas deduplicadas del panel, normalizadas para agregar."""
    rows = []
    for alert in collect_panel_alerts(conn):
        rows.append({
            "sport": ("basketball" if alert.get("competition") == "NBA"
                      else "football"),
            "competition": alert.get("competition"),
            "competition_id": alert.get("competition_id"),
            "fixture_id": alert.get("event"),
            "player": alert.get("player"),
            "line": alert.get("line"),
            "market": alert.get("market"),
            "confidence": alert.get("confidence"),
            "status": alert.get("status") or "alerta",
            "result": alert.get("result"),
            "odds": alert.get("odds"),
            "ev": alert.get("ev"),
            "fair_probability": alert.get("fair_probability"),
            "clv": alert.get("clv"),
            "closing_odds": alert.get("closing_odds"),
        })
    return rows


def _evaluation_rows(conn: sqlite3.Connection) -> tuple[list[dict], int]:
    """Evaluaciones deduplicadas (primera foto por selección)."""
    raw = [dict(r) for r in conn.execute(
        "SELECT * FROM evaluations ORDER BY created_at, id")]
    seen, rows = set(), []
    for row in raw:
        identity = (row["fixture_id"], row["market"], row["outcome"])
        if identity in seen:
            continue
        seen.add(identity)
        rows.append({
            "sport": row.get("sport") or (
                "basketball" if row.get("competition") == "NBA"
                else "football"),
            "competition": row.get("competition"),
            "competition_id": row.get("competition_id"),
            "fixture_id": row.get("fixture_id"),
            "player": row.get("player"),
            "line": row.get("line"),
            "market": row.get("market"),
            "confidence": row.get("confidence"),
            "status": row.get("status"),
            "result": row.get("result"),
            "odds": row.get("candidate_odds"),
            "ev": row.get("ev"),
            "fair_probability": row.get("fair_probability"),
            "clv": row.get("clv"),
            "closing_odds": row.get("closing_odds"),
        })
    return rows, len(raw)


def _football_by_competition(rows: list[dict]) -> dict:
    """Las cinco ligas siempre, también a cero si no hay datos."""
    return {
        league: _aggregate(
            [r for r in rows if r.get("competition") == league])
        for league in FOOTBALL_LEAGUES
    }


def _block(rows: list[dict]) -> dict:
    return {
        "overall": _aggregate(rows),
        "by_sport": _segments(rows, "sport"),
        "by_competition": _segments(rows, "competition"),
        "football_by_competition": _football_by_competition(rows),
        "by_market": _segments(rows, "market"),
        "by_confidence": _segments(rows, "confidence"),
        "by_status": _segments(rows, "status"),
    }


def _evaluated_lines(rows: list[dict]) -> int:
    return len({(r.get("fixture_id"), r.get("player"), r.get("line"))
                for r in rows})


def _market_coverage(conn, alerts: list[dict],
                     evaluations: list[dict]) -> dict:
    """Cobertura de props: histórico evaluado + última foto del feed.

    El histórico sale de evaluaciones deduplicadas; la foto del
    feed es la última observación real guardada en escaneo/estudio.
    Sin foto, el estado es «sin observación registrada», nunca
    «sin líneas»: no mirado no es lo mismo que no traído.
    """
    latest = latest_prop_coverage(conn)
    feed_coverage = (latest or {}).get("coverage") or {}
    prop_markets: dict[str, dict] = {}
    keys = list(PROP_MARKET_ORDER)
    keys += sorted(k for k in feed_coverage if k not in keys)
    for key in keys:
        label = STAT_LABELS_ES.get(key) or (
            feed_coverage.get(key) or {}).get("label") or key
        short_label = PROP_MARKET_SHORT_LABELS.get(key) or (
            feed_coverage.get(key) or {}).get("label") or key
        eval_rows = [r for r in evaluations
                     if r.get("market") == label]
        alert_rows = [r for r in alerts if r.get("market") == label]
        feed = feed_coverage.get(key)
        if latest is None:
            feed_status = ("sin observación del feed registrada "
                           "todavía")
        elif feed is None or not feed.get("seen_lines"):
            feed_status = ("sin línea Winamax en el feed en la "
                           "última observación")
        elif not feed.get("active_lines"):
            feed_status = ("sin línea activa en el feed en la "
                           "última observación (solo inactivas o "
                           "incompletas)")
        else:
            feed_status = ("con línea activa en la última "
                           "observación")
        prop_markets[key] = {
            "stat": key,
            "label": short_label,
            "market_label": label,
            "in_scope": key in PROP_MARKET_ORDER,
            "evaluated_lines": _evaluated_lines(eval_rows),
            "evaluated_sides": len(eval_rows),
            "closed_sides": sum(
                r.get("result") in RESULTS for r in eval_rows),
            "alerts": len(alert_rows),
            "alerts_closed": sum(
                r.get("result") in RESULTS for r in alert_rows),
            "feed": feed,
            "feed_status": feed_status,
        }
    return {
        "latest_feed_observation": (
            {k: latest[k] for k in (
                "observed_at", "source",
                "basketball_fixtures_observed")}
            if latest else None),
        "prop_markets": prop_markets,
        "note": (
            "evaluated_* es histórico deduplicado; feed es la "
            "última observación real de escaneo/estudio. Un mercado "
            "acordado con feed a cero se muestra como «sin línea "
            "Winamax en el feed», no desaparece."),
    }


def build_performance(conn: sqlite3.Connection, *,
                      now: datetime | None = None) -> dict:
    """Contrato panel-rendimiento.json (ver panel/README.md)."""
    now = now or datetime.now(timezone.utc)
    alerts = _alert_rows(conn)
    evaluations, raw_total = _evaluation_rows(conn)
    raw_closed = conn.execute(
        "SELECT COUNT(*) FROM evaluations WHERE result IS NOT NULL"
    ).fetchone()[0]
    raw_clv = conn.execute(
        "SELECT COUNT(*) FROM evaluations WHERE clv IS NOT NULL"
    ).fetchone()[0]
    pending_reasons = Counter()
    for row in conn.execute(
            "SELECT start_time, close_note FROM evaluations "
            "WHERE result IS NULL"):
        start = _parse_time(row["start_time"])
        if start is not None and start > now:
            pending_reasons["partido aún no jugado"] += 1
        elif row["close_note"]:
            pending_reasons[row["close_note"]] += 1
        else:
            pending_reasons["pasada sin cerrar todavía"] += 1
    alert_closed = sum(r["result"] in RESULTS for r in alerts)
    return {
        "generated_at": now.astimezone(CANARY).isoformat(
            timespec="seconds"),
        "timezone": "Atlantic/Canary",
        "method": {
            "evaluation_dedupe": (
                "una fila por fixture+mercado+selección, la primera "
                "registrada; reescaneos en otra ventana no inflan n"),
            "roi_flat": (
                "1 unidad hipotética por selección cerrada; "
                "push/void devuelve la unidad; no es bankroll"),
            "hit_rate": "ganadas/(ganadas+perdidas), push fuera",
            "closing_criterion": (
                "cuota de cierre solo si hay reevaluación posterior "
                "de la misma selección en la misma casa registrada "
                f"<= {CLOSING_MAX_MINUTES_TO_START:.0f} min antes "
                "del inicio y del mismo partido (no la revancha); "
                "CLV justo sin margen (cuota tomada x probabilidad "
                "justa de cierre - 1: referencias de-vig en "
                "partidos, de-vig del par mas/menos en props); sin "
                "foto o sin par completo, CLV nulo, nunca inventado"),
            "small_sample_n": SMALL_SAMPLE_N,
            "by_competition": (
                "desglose por competición; "
                "football_by_competition incluye siempre las cinco "
                "ligas, también a cero"),
            "market_coverage": (
                "props por tipo: histórico evaluado deduplicado y "
                "última observación del feed guardada en "
                "escaneo/estudio"),
        },
        "coverage": {
            "evaluations_raw_total": raw_total,
            "evaluations_raw_closed": raw_closed,
            "evaluations_raw_pending": raw_total - raw_closed,
            "evaluations_raw_clv_n": raw_clv,
            "evaluations_deduped_total": len(evaluations),
            "evaluations_deduped_closed": sum(
                r["result"] in RESULTS for r in evaluations),
            "evaluations_deduped_pending": sum(
                r["result"] not in RESULTS for r in evaluations),
            "evaluations_deduped_clv_n": sum(
                r.get("clv") is not None for r in evaluations),
            "alerts_total": len(alerts),
            "alerts_closed": alert_closed,
            "alerts_pending": len(alerts) - alert_closed,
            "alerts_clv_n": sum(
                r.get("clv") is not None for r in alerts),
            "pending_reasons": dict(pending_reasons),
        },
        "alerts": _block(alerts),
        "evaluations": _block(evaluations),
        "football_by_competition":
            _football_by_competition(evaluations),
        "market_coverage": _market_coverage(
            conn, alerts, evaluations),
    }


def export_panel_performance(conn: sqlite3.Connection,
                             path: str | Path, *,
                             now: datetime | None = None) -> Path:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(build_performance(conn, now=now),
                   ensure_ascii=False, indent=2),
        encoding="utf-8")
    return path
