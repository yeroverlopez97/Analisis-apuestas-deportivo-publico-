"""Cierre automático de alertas NBA de jugador con el gamelog ESPN.

Caso que lo motivó (2026-12-15): Mikel Brown menos de 2,5 rebotes
@1,74 ganó (hizo 2 rebotes), pero la alerta seguía pendiente/
caducada en el panel porque el único cierre era manual y exigía
--closing-odds, y no teníamos cuota de cierre. Resultado y CLV son
cosas distintas: el resultado se sabe del gamelog ESPN (sin clave,
sin gasto OddsPapi); la cuota de cierre solo se anota si hay foto
prepartido, y si no, closing_odds/clv quedan NULL. Nunca se inventa.

Qué cierra: alertas reales de jugador NBA (tabla `alerts` y
evaluaciones con status 'alerta') cuyo partido ya terminó. El
partido se casa en el gamelog del jugador por hora de inicio (la
fecha del gamelog ESPN es el inicio UTC) y, si consta, por rival.
Solo se cierra si el inicio fue hace >= 3,5 h (un partido NBA dura
~2,5 h) y el valor de la estadística está en el gamelog; si el
jugador no jugó o ESPN aún no lo publica, queda pendiente y se
reintenta en el siguiente escaneo. Línea entera igualada = void.

Se ejecuta solo al empezar --scan y --estudio (escaneos de mañana
y noche incluidos) y a mano con --close-nba-alerts.
"""
from __future__ import annotations

import re
import sqlite3
import unicodedata
from datetime import datetime, timedelta, timezone

from .hit_rate import STAT_UNIT_ES
from .player_props import STAT_LABELS_ES

_STAT_BY_LABEL = {label: stat for stat, label in STAT_LABELS_ES.items()}
_RESULT_ES = {"won": "ganada", "lost": "perdida", "void": "nula"}
# Un partido NBA dura ~2,5 h; margen para prórrogas y publicación ESPN.
MIN_HOURS_AFTER_START = 3.5


def stat_for(market: str | None, market_family: str | None = None) -> str | None:
    """Estadística del proyecto desde market_family o etiqueta ES."""
    family = (market_family or "").removeprefix("prop:")
    if family in STAT_LABELS_ES:
        return family
    return _STAT_BY_LABEL.get(market or "")


def prop_result(value: float, line: float, side: str) -> str:
    """won/lost/void de un más/menos dado el valor real."""
    if value == line:
        return "void"
    over = value > line
    if side == "over":
        return "won" if over else "lost"
    return "lost" if over else "won"


def _parse_time(text) -> datetime | None:
    if not text:
        return None
    try:
        parsed = datetime.fromisoformat(str(text).replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed


def _tokens(name: str) -> set[str]:
    text = unicodedata.normalize("NFKD", name or "")
    text = "".join(c for c in text if not unicodedata.combining(c))
    return set(re.findall(r"[a-z0-9]+", text.lower()))


def _opponent_matches(event: str, game: dict) -> bool:
    """El rival del gamelog aparece en el evento «Local vs Visitante»."""
    opponent = game.get("opponent") or ""
    if not opponent:
        return True  # gamelog antiguo sin rival: manda la fecha
    return bool(_tokens(opponent) & _tokens(event)) and \
        _tokens(opponent) <= _tokens(event) | {"la", "los", "de"}


def find_played_game(games: list[dict], *, event: str,
                     start_time, created_at=None,
                     now: datetime | None = None) -> dict | None:
    """Partido del gamelog que corresponde a la alerta, ya terminado.

    Con hora de inicio: el partido cuya fecha dista <= 12 h de ella
    (en la práctica ESPN y OddsPapi coinciden al minuto) y con el
    rival del evento. Sin hora (alertas antiguas): el primer partido
    posterior a la creación de la alerta contra uno de los equipos
    del evento. En ambos casos el inicio debe ser hace >= 3,5 h.
    """
    now = now or datetime.now(timezone.utc)
    cutoff = now - timedelta(hours=MIN_HOURS_AFTER_START)
    played = []
    for game in games:
        date = _parse_time(game.get("date"))
        if date is not None and date <= cutoff:
            played.append((date, game))
    start = _parse_time(start_time)
    if start is not None:
        if start > cutoff:
            return None  # aún no ha podido terminar
        candidates = [(abs((date - start).total_seconds()), game)
                      for date, game in played
                      if abs((date - start).total_seconds()) <= 12 * 3600
                      and _opponent_matches(event, game)]
        if not candidates:
            return None
        return min(candidates, key=lambda item: item[0])[1]
    created = _parse_time(created_at)
    if created is None:
        return None
    candidates = [(date, game) for date, game in played
                  if date > created and _opponent_matches(event, game)]
    if not candidates:
        return None
    return min(candidates, key=lambda item: item[0])[1]


def _fmt_value(value: float) -> str:
    return str(int(value)) if float(value).is_integer() else \
        f"{value:.1f}".replace(".", ",")


def _detail(player: str, stat: str, value: float, line: float,
            side: str, result: str, game: dict, event: str) -> str:
    unit = STAT_UNIT_ES[stat]
    line_es = f"{line:.1f}".replace(".", ",")
    side_es = "más" if side == "over" else "menos"
    minutes = game.get("minutes")
    minutes_es = (f" en {_fmt_value(minutes)} min"
                  if minutes is not None else "")
    text = (f"Hizo {_fmt_value(value)} {unit}{minutes_es} "
            f"(gamelog ESPN, evento {game.get('event_id')}); "
            f"la selección {side_es} de {line_es} {unit} "
            f"quedó {_RESULT_ES[result]}.")
    score = _score(game)
    if score:
        text += f" Marcador {event}: {score}."
    return text


def _score(game: dict) -> str | None:
    home, away = game.get("home_score"), game.get("away_score")
    if home is None or away is None:
        return game.get("score")
    return f"{_fmt_value(home)}-{_fmt_value(away)}"


def _pending_alerts(conn: sqlite3.Connection) -> list[dict]:
    """Alertas de jugador NBA sin resultado, de alerts y evaluations."""
    pending: list[dict] = []
    for row in conn.execute(
            "SELECT * FROM alerts WHERE is_demo = 0 AND result IS NULL "
            "AND player IS NOT NULL AND line IS NOT NULL "
            "AND side IS NOT NULL AND competition = 'NBA'"):
        r = dict(row)
        pending.append({
            "table": "alerts", "id": r["id"], "event": r["event"],
            "market": r["market"], "market_family": None,
            "player": r["player"], "line": r["line"], "side": r["side"],
            "odds": r["candidate_odds"], "created_at": r["created_at"],
            "start_time": r.get("start_time"),
        })
    for row in conn.execute(
            "SELECT * FROM evaluations WHERE status = 'alerta' "
            "AND result IS NULL AND player IS NOT NULL "
            "AND line IS NOT NULL AND side IS NOT NULL "
            "AND (sport = 'basketball' OR competition = 'NBA')"):
        r = dict(row)
        pending.append({
            "table": "evaluations", "id": r["id"], "event": r["event"],
            "market": r["market"], "market_family": r.get("market_family"),
            "player": r["player"], "line": r["line"], "side": r["side"],
            "odds": r["candidate_odds"], "created_at": r["created_at"],
            "start_time": r.get("start_time"),
        })
    # Las alertas antiguas no guardaban start_time: se rescata de la
    # evaluación equivalente (mismo evento, jugador y línea).
    starts = {(p["event"], p["player"], p["line"]): p["start_time"]
              for p in pending if p["start_time"]}
    for item in pending:
        if not item["start_time"]:
            item["start_time"] = starts.get(
                (item["event"], item["player"], item["line"]))
    return pending


def close_nba_player_alerts(conn: sqlite3.Connection, prop_context,
                            *, now: datetime | None = None) -> dict:
    """Cierra las alertas NBA de jugador ya jugadas; devuelve resumen.

    `prop_context` es EspnPropContext (o compatible: player_stats +
    espn.player_gamelog). No toca closing_odds/clv. Los fallos de un
    jugador (no encontrado, gamelog sin el partido) dejan su alerta
    pendiente y se cuentan en `unmatched`, sin abortar el resto.
    """
    now = now or datetime.now(timezone.utc)
    pending = _pending_alerts(conn)
    stats = {"pending": len(pending), "closed": 0, "unmatched": 0,
             "not_finished": 0, "details": []}
    gamelogs: dict[str, list[dict] | None] = {}
    for item in pending:
        stat = stat_for(item["market"], item["market_family"])
        start = _parse_time(item["start_time"])
        if stat is None:
            stats["unmatched"] += 1
            continue
        if start is not None and \
                start > now - timedelta(hours=MIN_HOURS_AFTER_START):
            stats["not_finished"] += 1
            continue
        player = item["player"]
        if player not in gamelogs:
            try:
                row = prop_context.player_stats(player)
                gamelogs[player] = (
                    prop_context.espn.player_gamelog(row["player_id"])
                    if row and row.get("player_id") else None)
            except Exception:
                gamelogs[player] = None
        games = gamelogs[player]
        game = (find_played_game(games, event=item["event"],
                                 start_time=item["start_time"],
                                 created_at=item["created_at"], now=now)
                if games else None)
        value = game.get(stat) if game else None
        if game is None or value is None:
            stats["unmatched"] += 1
            continue
        result = prop_result(float(value), float(item["line"]),
                             item["side"])
        detail = _detail(player, stat, float(value), float(item["line"]),
                         item["side"], result, game, item["event"])
        score = _score(game)
        if item["table"] == "alerts":
            conn.execute(
                "UPDATE alerts SET result = ?, result_detail = ?, "
                "score = COALESCE(?, score) WHERE id = ?",
                (result, detail, score, item["id"]))
        else:
            conn.execute(
                "UPDATE evaluations SET result = ?, result_detail = ?, "
                "final_score = COALESCE(?, final_score) WHERE id = ?",
                (result, detail, score, item["id"]))
        stats["closed"] += 1
        stats["details"].append({
            "table": item["table"], "id": item["id"],
            "player": player, "event": item["event"],
            "odds": item["odds"], "result": result,
            "value": float(value), "line": float(item["line"]),
            "side": item["side"], "score": score, "detail": detail,
        })
    conn.commit()
    return stats
