"""Sincronización bot -> Panel de análisis deportivo.

El panel importaba solo el estudio diario (estudios/*.md, refresco
11:15), así que las alertas registradas por --scan en SQLite nunca
aparecían en el panel (caso 2026-12-13 21:15: Hachimura, Tre Jones y
Sengun solo se vieron en el chat). Este módulo exporta TODAS las
alertas reales (tabla alerts + evaluaciones con status 'alerta') a
data/panel-alertas.json, deduplicadas, con confianza, motivo,
frecuencia y estado (pendiente/ganada/perdida). El panel debe leer
ese fichero en cada refresco y fusionarlo con los picks del estudio
sin duplicar (clave: dedupe_key).

Se exporta automáticamente tras --scan, --estudio y --close-alert, y
a mano con --export-panel-alerts. Sin gasto OddsPapi.
"""
from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

# Alerta histórica anterior al registro de evaluaciones: estudio
# 2026-12-13 15:12, única alerta tras el filtro de precisión.
# Resultado verificado en el gamelog ESPN (athlete 5101761, evento
# 401910098, Brooklyn Nets vs Boston Celtics 2026-12-13): 5 rebotes
# en 30 minutos -> menos de 2,5 rebotes PERDIDA.
HISTORICAL_ALERTS = [
    {
        "dedupe_key": "2026-12-13|Brooklyn Nets vs Boston Celtics|"
                      "Mikel Brown|Menos de 2,5 rebotes|1.62",
        "created_at": "2026-12-13T15:12:00+00:00",
        "start_time": "2026-12-13T20:00:00+00:00",
        "source": "estudio",
        "competition": "NBA",
        "event": "Brooklyn Nets vs Boston Celtics",
        "market": "Rebotes del jugador",
        "outcome": "Menos de 2,5 rebotes",
        "player": "Mikel Brown",
        "line": 2.5,
        "side": "under",
        "bookmaker": "Winamax ES",
        "odds": 1.62,
        "fair_probability": None,
        "ev": 0.085,
        "confidence": "alta",
        "reason": "frecuencia 78,9% (15 de 19) frente a 61,7% que "
                  "exige la cuota; EV conservador +8,5%",
        "hit_rate": "No superó 2,5 rebotes en 15 de 19 de sus "
                    "últimos 20 partidos (últimos 5: 4 de 5, "
                    "últimos 10: 8 de 10)",
        "status": "alerta",
        "result": "lost",
        "result_detail": "Hizo 5 rebotes (gamelog ESPN, evento "
                         "401910098); la selección menos de 2,5 falló.",
        "score": None,
        "closing_odds": None, "clv": None,
        "closing_source": None, "closing_snapshot_at": None,
        "closing_minutes_to_start": None,
    }
]

_RESULT_ES = {"won": "ganada", "lost": "perdida", "void": "nula"}


def _dedupe_key(created_at, event, player, outcome, odds) -> str:
    day = str(created_at or "")[:10]
    return "|".join([day, str(event or ""), str(player or ""),
                     str(outcome or ""), f"{float(odds or 0):.2f}"])


def _normalise_outcome(outcome: str, player: str | None) -> str:
    # evaluations guarda «Jugador · Más de X»; alerts guarda «Más de X».
    if player and outcome.startswith(player + " · "):
        return outcome[len(player) + 3:]
    return outcome


def collect_panel_alerts(conn: sqlite3.Connection) -> list[dict]:
    """Alertas reales deduplicadas, más recientes primero."""
    by_key: dict[str, dict] = {}
    for alert in HISTORICAL_ALERTS:
        by_key[alert["dedupe_key"]] = dict(alert)
    # Evaluaciones con status alerta (estudio y escaneo).
    try:
        rows = conn.execute(
            "SELECT * FROM evaluations WHERE status='alerta'").fetchall()
    except sqlite3.OperationalError:
        rows = []
    for row in rows:
        r = dict(row)
        outcome = _normalise_outcome(r["outcome"], r.get("player"))
        key = _dedupe_key(r["created_at"], r["event"], r.get("player"),
                          outcome, r["candidate_odds"])
        by_key.setdefault(key, {
            "dedupe_key": key,
            "created_at": r["created_at"],
            "start_time": r.get("start_time"),
            "source": r.get("source"),
            "competition": r["competition"],
            "event": r["event"],
            "market": r["market"],
            "outcome": outcome,
            "player": r.get("player"),
            "line": r.get("line"),
            "side": r.get("side"),
            "bookmaker": r["bookmaker"],
            "odds": r["candidate_odds"],
            "fair_probability": r.get("fair_probability"),
            "ev": r.get("ev"),
            "confidence": r.get("confidence"),
            "reason": r.get("reason"),
            "hit_rate": r.get("hit_rate"),
            "status": "alerta",
            "result": r.get("result"),
            "result_detail": r.get("result_detail"),
            "score": r.get("final_score"),
            "closing_odds": r.get("closing_odds"),
            "clv": r.get("clv"),
            "closing_source": r.get("closing_source"),
            "closing_snapshot_at": r.get("closing_snapshot_at"),
            "closing_minutes_to_start":
                r.get("closing_minutes_to_start"),
        })
    # Tabla alerts (escaneo): manda sobre la evaluación equivalente
    # porque trae frecuencia y resultado cerrado.
    for row in conn.execute(
            "SELECT * FROM alerts WHERE is_demo=0").fetchall():
        r = dict(row)
        key = _dedupe_key(r["created_at"], r["event"], r.get("player"),
                          r["outcome"], r["candidate_odds"])
        previous = by_key.get(key, {})
        by_key[key] = {
            **previous,
            "dedupe_key": key,
            "alert_id": r["id"],
            "created_at": r["created_at"],
            "start_time": r.get("start_time") or previous.get("start_time"),
            "source": "scan",
            "competition": r["competition"],
            "event": r["event"],
            "market": r["market"],
            "outcome": r["outcome"],
            "player": r.get("player"),
            "line": r.get("line"),
            "side": r.get("side"),
            "bookmaker": r["bookmaker"],
            "odds": r["candidate_odds"],
            "fair_probability": r.get("fair_probability"),
            "ev": r.get("ev"),
            "confidence": r.get("confidence"),
            "reason": r.get("reason"),
            "hit_rate": r.get("hit_rate") or previous.get("hit_rate"),
            "status": "alerta",
            "result": r.get("result") or previous.get("result"),
            "result_detail": (r.get("result_detail")
                              or previous.get("result_detail")),
            "score": r.get("score") or previous.get("score"),
            "closing_odds": (r.get("closing_odds")
                             if r.get("closing_odds") is not None
                             else previous.get("closing_odds")),
            "clv": (r.get("clv") if r.get("clv") is not None
                    else previous.get("clv")),
            "closing_source": (r.get("closing_source")
                               or previous.get("closing_source")),
            "closing_snapshot_at": (
                r.get("closing_snapshot_at")
                or previous.get("closing_snapshot_at")),
            "closing_minutes_to_start": (
                r.get("closing_minutes_to_start")
                if r.get("closing_minutes_to_start") is not None
                else previous.get("closing_minutes_to_start")),
        }
    alerts = sorted(by_key.values(),
                    key=lambda a: a["created_at"], reverse=True)
    # Misma selección reevaluada con otra cuota (estudio 11:18 a 1,78
    # y escaneo 21:15 a 1,74 el 2026-12-14): dedupe_key incluye la
    # cuota, así que sin este paso el panel enseñaba DOS alertas
    # vigentes idénticas. Manda la más reciente (cuota actual); de
    # las anteriores solo se rescatan campos que falten.
    collapsed: dict[tuple, dict] = {}
    for alert in alerts:
        day = str(alert.get("start_time") or
                  alert.get("created_at") or "")[:10]
        identity = (day, alert.get("event"), alert.get("market"),
                    alert.get("player"), alert.get("outcome"))
        kept = collapsed.get(identity)
        if kept is None:
            collapsed[identity] = alert
        else:
            for field, value in alert.items():
                if kept.get(field) in (None, "") and value not in (None, ""):
                    kept[field] = value
    alerts = list(collapsed.values())
    now = datetime.now(timezone.utc)
    for alert in alerts:
        alert["estado"] = _RESULT_ES.get(alert.get("result"),
                                         "pendiente")
        # Vigencia: una alerta solo es apostable ANTES del inicio.
        # Si el partido ya empezó y no está cerrada, es caducada:
        # el panel debe ocultarla de picks vigentes o marcarla
        # «caducada, no apostar» (caso Mikel Brown 2026-12-13: el
        # estudio de las 15:12 siguió visible tras el partido de
        # las 20:00 UTC hasta el refresco del día siguiente).
        if alert.get("result"):
            alert["vigencia"] = "cerrada"
        elif alert.get("start_time"):
            try:
                start = datetime.fromisoformat(
                    str(alert["start_time"]).replace("Z", "+00:00"))
                alert["vigencia"] = ("vigente" if start > now
                                     else "caducada")
            except ValueError:
                alert["vigencia"] = "desconocida"
        else:
            alert["vigencia"] = "desconocida"
    return alerts


def export_panel_alerts(conn: sqlite3.Connection,
                        path: str | Path) -> Path:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "alerts": collect_panel_alerts(conn),
    }
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2),
                    encoding="utf-8")
    return path
