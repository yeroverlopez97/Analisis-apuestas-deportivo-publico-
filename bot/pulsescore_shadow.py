"""PulseScore sombra: Winamax ES NBA props reales (5 mercados).

Clave en conexión segura custom.pulsescore (X-Secret, api.pulsescore.net,
500 peticiones/mes gratis verificadas 2026-12-18). Una petición por foto
(league-events NBA), caché 6h. No crea alertas: confirma cobertura y
cuotas reales para validar contra OddsPapi/radar sin bajar el listón.
"""
import json, subprocess, sys
from datetime import datetime, timezone, timedelta
from pathlib import Path

HELPER = Path.home() / "workspace/custom-connectors/custom.pulsescore/bin/pulsescore.py"
MARKETS = {
    "PLAYER_POINTS": "points",
    "PLAYER_REBOUNDS": "rebounds",
    "PLAYER_ASSISTS": "assists",
    "PLAYER_THREES_MADE": "threes",
    "PLAYER_POINTS_REBOUNDS_ASSISTS": "pra",
}

def _call():
    out = subprocess.run([sys.executable, str(HELPER), "league-events", "--league", "NBA", "--limit", "30"],
                         capture_output=True, text=True, timeout=120)
    if out.returncode != 0:
        raise RuntimeError(out.stderr.strip()[:300] or "pulsescore helper failed")
    payload = json.loads(out.stdout)
    if payload.get("status") != 200:
        raise RuntimeError(f"pulsescore status {payload.get('status')}")
    return payload["data"].get("events", [])

def summarize(events):
    coverage = {v: 0 for v in MARKETS.values()}
    lines = []
    for e in events:
        for m in e.get("markets", []):
            stat = MARKETS.get(m.get("canonicalMarket"))
            if not stat or not m.get("isActive"):
                continue
            coverage[stat] += 1
            raw = m.get("rawName") or ""
            player = raw.rsplit(" - ", 1)[-1] if " - " in raw else raw
            for s in m.get("selections", []):
                if s.get("isActive") is False:
                    continue
                lines.append({
                    "event": f"{e.get('home')} - {e.get('away')}",
                    "start_time": e.get("startTime"),
                    "player": player, "stat": stat,
                    "milestone": "(logros)" in raw,
                    "side": (s.get("canonicalOutcome") or "").lower(),
                    "line": s.get("line"), "odds": s.get("odds"),
                })
    return coverage, lines

def refresh_pulsescore(base, *, force=False, now=None, caller=_call, cache_hours=6):
    base = Path(base); out = base / "data" / "pulsescore-contexto.json"
    now = now or datetime.now(timezone.utc)
    if out.exists() and not force:
        try:
            cached = json.loads(out.read_text())
            stamp = datetime.fromisoformat(cached["fetched_at"])
            if now - stamp < timedelta(hours=cache_hours):
                return out, cached, 0
        except Exception:
            pass
    events = caller()
    coverage, lines = summarize(events)
    context = {
        "source": "PulseScore Winamax ES (sombra, no crea alertas)",
        "fetched_at": now.isoformat(),
        "events": len(events),
        "coverage_active_markets": coverage,
        "lines": lines,
    }
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(context, ensure_ascii=False, indent=1))
    return out, context, 1

def format_pulsescore_es(context, spent):
    cov = context.get("coverage_active_markets", {})
    return (f"PulseScore sombra: {context.get('events',0)} partidos NBA, "
            f"mercados activos puntos {cov.get('points',0)}, rebotes {cov.get('rebounds',0)}, "
            f"asistencias {cov.get('assists',0)}, triples {cov.get('threes',0)}, PRA {cov.get('pra',0)}; "
            f"{len(context.get('lines',[]))} líneas, peticiones gastadas {spent}. No crea alertas.")
