"""Cierre automático NBA con ESPN: props y mercados de partido.

Caso que lo motivó (2026-12-15): Mikel Brown menos de 2,5 rebotes
@1,74 ganó (hizo 2 rebotes), pero la alerta seguía pendiente/
caducada en el panel porque el único cierre era manual y exigía
--closing-odds, y no teníamos cuota de cierre. Resultado y CLV son
cosas distintas: el resultado se sabe del gamelog ESPN (sin clave,
sin gasto OddsPapi); la cuota de cierre solo se anota si hay foto
prepartido, y si no, closing_odds/clv quedan NULL. Nunca se inventa.

Qué cierra: alertas reales de jugador NBA y TODAS las evaluaciones
de prop NBA (alerta, cerca o sin valor) cuyo partido ya terminó, más
las evaluaciones de partido (ganador, hándicap y total) con el
marcador ESPN. Sin cerrar también lo no alertado no hay calibración
honesta. El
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


def dnp_void_evidence(games: list[dict], *, start_time,
                      now: datetime | None = None) -> dict | None:
    """Evidencia de que el jugador NO jugó el partido de la prop.

    Auditoría 2026-12-16: 10 evaluaciones pasadas quedaban
    pendientes para siempre porque el jugador no jugó (sin fila
    en el gamelog). Dejarlas abiertas sesga la calibración: una
    prop de jugador que no juega se devuelve (void), no es un
    acierto ni un fallo del modelo.

    Solo hay evidencia segura si se cumplen las dos cosas:
    1. Ningún partido del gamelog a ±12 h del inicio registrado
       (si lo hay pero no casa el rival, es ambiguo: no se toca).
    2. El jugador sí jugó un partido posterior ya terminado
       (inicio >12 h después y hace >=3,5 h): el gamelog está
       al día y la ausencia de esa fecha es un DNP, no un retraso
       de publicación ni un nombre mal casado (el gamelog se
       pidió por el id del jugador ya identificado).
    Sin partido posterior (lesión larga, fin de temporada) sigue
    pendiente: no se inventa el void.
    """
    now = now or datetime.now(timezone.utc)
    start = _parse_time(start_time)
    if start is None:
        return None
    cutoff = now - timedelta(hours=MIN_HOURS_AFTER_START)
    later = []
    for game in games or []:
        date = _parse_time(game.get("date"))
        if date is None:
            continue
        if abs((date - start).total_seconds()) <= 12 * 3600:
            return None  # jugó cerca de esa hora: ambiguo
        if date > start + timedelta(hours=12) and date <= cutoff:
            later.append((date, game))
    return min(later, key=lambda item: item[0])[1] if later else None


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
    """Props NBA sin resultado: alertas y todas las evaluaciones."""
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
            "start_time": r.get("start_time"), "status": "alerta",
        })
    for row in conn.execute(
            "SELECT * FROM evaluations WHERE result IS NULL "
            "AND player IS NOT NULL "
            "AND line IS NOT NULL AND side IS NOT NULL "
            "AND (sport = 'basketball' OR competition = 'NBA')"):
        r = dict(row)
        pending.append({
            "table": "evaluations", "id": r["id"], "event": r["event"],
            "market": r["market"], "market_family": r.get("market_family"),
            "player": r["player"], "line": r["line"], "side": r["side"],
            "odds": r["candidate_odds"], "created_at": r["created_at"],
            "start_time": r.get("start_time"),
            "status": r.get("status"),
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
             "not_finished": 0, "void": 0, "dnp_void": 0,
             "closed_alerts": 0, "details": []}
    gamelogs: dict[str, list[dict] | None] = {}
    for item in pending:
        stat = stat_for(item["market"], item["market_family"])
        start = _parse_time(item["start_time"])
        if stat is None:
            stats["unmatched"] += 1
            conn.execute(
                f"UPDATE {item['table']} SET close_note = ? WHERE id = ?",
                ("estadística de prop no interpretable", item["id"]))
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
            # DNP con evidencia (ver dnp_void_evidence): no jugó
            # ese partido y sí jugó después -> void, como se
            # devuelve una prop de jugador que no juega. Sin esa
            # evidencia sigue pendiente, nunca void inventado.
            evidence = (dnp_void_evidence(
                games, start_time=item["start_time"], now=now)
                if game is None and games else None)
            if evidence is not None:
                detail = (
                    "No jugó ese partido: sin fila en el gamelog "
                    "ESPN a esa fecha y sí jugó después "
                    f"({str(evidence.get('date'))[:10]}); selección "
                    "nula (void), no cuenta como ganada ni perdida.")
                conn.execute(
                    f"UPDATE {item['table']} SET result = 'void', "
                    "result_detail = ?, close_note = NULL "
                    "WHERE id = ?", (detail, item["id"]))
                stats["closed"] += 1
                stats["void"] += 1
                stats["dnp_void"] += 1
                if item["table"] == "alerts" or \
                        item.get("status") == "alerta":
                    stats["closed_alerts"] += 1
                    stats["details"].append({
                        "table": item["table"], "id": item["id"],
                        "player": player, "event": item["event"],
                        "odds": item["odds"], "result": "void",
                        "value": None, "line": float(item["line"]),
                        "side": item["side"], "score": None,
                        "detail": detail,
                    })
                continue
            stats["unmatched"] += 1
            conn.execute(
                f"UPDATE {item['table']} SET close_note = ? WHERE id = ?",
                ("sin partido del jugador en el gamelog ESPN "
                 "(no jugó, aún no publicado o nombre no casado)",
                 item["id"]))
            continue
        result = prop_result(float(value), float(item["line"]),
                             item["side"])
        detail = _detail(player, stat, float(value), float(item["line"]),
                         item["side"], result, game, item["event"])
        score = _score(game)
        if item["table"] == "alerts":
            conn.execute(
                "UPDATE alerts SET result = ?, result_detail = ?, "
                "score = COALESCE(?, score), close_note = NULL "
                "WHERE id = ?",
                (result, detail, score, item["id"]))
        else:
            conn.execute(
                "UPDATE evaluations SET result = ?, result_detail = ?, "
                "final_score = COALESCE(?, final_score), "
                "close_note = NULL WHERE id = ?",
                (result, detail, score, item["id"]))
        stats["closed"] += 1
        if result == "void":
            stats["void"] += 1
        if item["table"] == "alerts" or item.get("status") == "alerta":
            stats["closed_alerts"] += 1
            stats["details"].append({
                "table": item["table"], "id": item["id"],
                "player": player, "event": item["event"],
                "odds": item["odds"], "result": result,
                "value": float(value), "line": float(item["line"]),
                "side": item["side"], "score": score, "detail": detail,
            })
    conn.commit()
    return stats


def _team_matches(recorded: str, espn_team: dict) -> bool:
    names = [espn_team.get("team_name"), espn_team.get("team")]
    recorded_tokens = _tokens(recorded)
    for name in names:
        tokens = _tokens(name or "")
        if tokens and (tokens <= recorded_tokens
                       or recorded_tokens <= tokens):
            return True
    return False


def nba_game_selection_result(market_family: str | None, market: str,
                              outcome: str, home: dict, away: dict
                              ) -> str | None:
    """won/lost/void de ganador/hándicap/total NBA con marcador final.

    Línea entera igualada en hándicap o total = void/push. None si
    la selección no se sabe interpretar: queda pendiente con motivo.
    """
    home_score, away_score = home.get("score"), away.get("score")
    if home_score is None or away_score is None:
        return None
    family = market_family or ""
    text = (outcome or "").strip()
    if family == "totals" or market == "Total de puntos":
        found = re.search(r"(\d+)(?:[,.](\d+))?", text)
        if not found:
            return None
        line = float(f"{found.group(1)}.{found.group(2) or 0}")
        total = float(home_score) + float(away_score)
        if total == line:
            return "void"
        if text.startswith("Más"):
            return "won" if total > line else "lost"
        if text.startswith("Menos"):
            return "lost" if total > line else "won"
        return None
    if family == "spreads" or market == "Hándicap de puntos":
        found = re.search(r"([+-]?\d+)(?:[,.](\d+))?\s*$", text)
        if not found:
            return None
        line = float(f"{found.group(1)}.{found.group(2) or 0}")
        team = text[:found.start()].strip()
        if _team_matches(team, home):
            adjusted = float(home_score) + line
            if adjusted == float(away_score):
                return "void"
            return "won" if adjusted > float(away_score) else "lost"
        if _team_matches(team, away):
            adjusted = float(away_score) + line
            if adjusted == float(home_score):
                return "void"
            return "won" if adjusted > float(home_score) else "lost"
        return None
    if family == "moneyline" or market == "Ganador":
        if _team_matches(text, home):
            return "won" if home_score > away_score else "lost"
        if _team_matches(text, away):
            return "won" if away_score > home_score else "lost"
        return None
    return None


def close_nba_game_evaluations(conn: sqlite3.Connection,
                               games: list[dict], *,
                               now: datetime | None = None) -> dict:
    """Cierra evaluaciones NBA de partido con el marcador ESPN.

    Casa por equipos e inicio más cercano (máx. 36 h). Terminado ->
    won/lost/void; cancelado -> void; aplazado/sin terminar ->
    pendiente con `close_note`. Idempotente.
    """
    now = now or datetime.now(timezone.utc)
    rows = conn.execute(
        "SELECT * FROM evaluations WHERE result IS NULL "
        "AND player IS NULL AND (sport = 'basketball' "
        "OR competition = 'NBA')").fetchall()
    stats = {"open": len(rows), "closed": 0, "unmatched": 0,
             "unparsed": 0, "not_finished": 0, "postponed": 0,
             "void": 0}
    for row in rows:
        start = _parse_time(row["start_time"])
        if start is not None and start > now:
            stats["not_finished"] += 1
            continue
        parts = row["event"].split(" vs ")
        if len(parts) != 2:
            stats["unmatched"] += 1
            conn.execute(
                "UPDATE evaluations SET close_note = ? WHERE id = ?",
                ("evento sin formato Local vs Visitante", row["id"]))
            continue
        candidates = []
        for game in games:
            if not (_team_matches(parts[0], game.get("home") or {})
                    and _team_matches(parts[1], game.get("away") or {})):
                continue
            game_start = _parse_time(game.get("start_utc"))
            distance = (abs((game_start - start).total_seconds())
                        if start and game_start else 0.0)
            if start and game_start and distance > 36 * 3600:
                continue
            candidates.append((distance, game))
        if not candidates:
            stats["unmatched"] += 1
            conn.execute(
                "UPDATE evaluations SET close_note = ? WHERE id = ?",
                ("sin partido ESPN casado para cerrar", row["id"]))
            continue
        candidates.sort(key=lambda item: item[0])
        game = candidates[0][1]
        status_text = " ".join(
            str(game.get(k) or "")
            for k in ("state", "status", "status_name")).lower()
        if "postpon" in status_text or "aplaz" in status_text:
            stats["postponed"] += 1
            conn.execute(
                "UPDATE evaluations SET close_note = ? WHERE id = ?",
                ("partido aplazado según ESPN; pendiente de nueva fecha",
                 row["id"]))
            continue
        if "cancel" in status_text:
            conn.execute(
                "UPDATE evaluations SET result = 'void', "
                "result_detail = ?, close_note = NULL WHERE id = ?",
                ("Partido cancelado según ESPN; selección nula.",
                 row["id"]))
            stats["closed"] += 1
            stats["void"] += 1
            continue
        home, away = game.get("home") or {}, game.get("away") or {}
        if game.get("state") != "post" or home.get("score") is None \
                or away.get("score") is None:
            stats["not_finished"] += 1
            conn.execute(
                "UPDATE evaluations SET close_note = ? WHERE id = ?",
                ("partido aún no terminado según ESPN", row["id"]))
            continue
        result = nba_game_selection_result(
            row["market_family"], row["market"], row["outcome"],
            home, away)
        if result is None:
            stats["unparsed"] += 1
            conn.execute(
                "UPDATE evaluations SET close_note = ? WHERE id = ?",
                ("mercado/selección NBA no interpretable", row["id"]))
            continue
        score = f"{_fmt_value(home['score'])}-{_fmt_value(away['score'])}"
        conn.execute(
            "UPDATE evaluations SET result = ?, final_score = ?, "
            "result_detail = ?, close_note = NULL WHERE id = ?",
            (result, score,
             f"Marcador final ESPN {home.get('team_name') or home.get('team')} "
             f"{score} {away.get('team_name') or away.get('team')}.",
             row["id"]))
        stats["closed"] += 1
        if result == "void":
            stats["void"] += 1
    conn.commit()
    return stats
