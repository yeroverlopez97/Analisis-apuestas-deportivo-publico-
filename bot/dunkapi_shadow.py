"""DunkAPI NBA en sombra: ritmo, quintetos y lesiones.

Plan gratuito 500 créditos/mes. Refresco completo = lesiones (2) +
quintetos (2) + ritmo/eficiencia (5) = 9 créditos, máximo una vez
cada 20 h (~270/mes). Contexto/auditoría: no crea ni promueve
alertas, no sustituye Winamax ES ni la doble confirmación.
La clave vive en la conexión segura custom.dunkapi; aquí solo se
llama al helper del conector.
"""
from __future__ import annotations
import json, subprocess, sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from .daily_cache import archive_snapshot

HELPER = Path.home() / "workspace/custom-connectors/custom.dunkapi/bin/dunkapi.py"
COSTS = {"get_injuries": 2, "get_starting_lineups": 2, "get_team_stats": 5}
MIN_INTERVAL_H = 20

def _call(tool, body, runner=subprocess.run):
    proc = runner([sys.executable, str(HELPER), tool, json.dumps(body)],
                  capture_output=True, text=True, timeout=90)
    if proc.returncode != 0:
        raise RuntimeError(f"DunkAPI {tool}: {(proc.stderr or proc.stdout)[:200]}")
    return json.loads(proc.stdout)

def _rows(payload):
    data = payload.get("data", payload)
    if isinstance(data, dict):
        data = data.get("data", data)
    if isinstance(data, dict):
        for k in ("injuries", "games", "lineups", "teams", "team_stats", "rows"):
            if isinstance(data.get(k), list):
                return data[k]
        return [data]
    return data if isinstance(data, list) else []

def refresh_dunkapi(base, *, force=False, now=None, caller=_call):
    base = Path(base); out = base / "data" / "dunkapi-contexto.json"
    now = now or datetime.now(timezone.utc)
    if out.exists() and not force:
        try:
            prev = json.loads(out.read_text())
            gen = datetime.fromisoformat(prev["generated_at"])
            if now - gen < timedelta(hours=MIN_INTERVAL_H):
                return out, prev, 0
        except Exception:
            pass
    spent = 0; sections = {}; credits_left = None
    for tool, body in (("get_injuries", {"league": "nba"}),
                       ("get_starting_lineups", {"league": "nba"}),
                       ("get_team_stats", {"league": "nba"})):
        payload = caller(tool, body); spent += COSTS[tool]
        meta = payload.get("meta", {}) if isinstance(payload, dict) else {}
        if meta.get("x-credits-remaining") is not None:
            credits_left = int(meta["x-credits-remaining"])
        sections[tool] = _rows(payload)
    context = {
        "source": "DunkAPI (sombra, no crea alertas)",
        "generated_at": now.isoformat(), "credits_spent": spent,
        "credits_remaining": credits_left,
        "injuries": sections["get_injuries"],
        "starting_lineups": sections["get_starting_lineups"],
        "team_stats": sections["get_team_stats"],
    }
    out.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(context, ensure_ascii=False, indent=1)
    out.write_text(text)
    archive_snapshot(base, "dunkapi-contexto", text, now.isoformat())
    return out, context, spent

def format_dunkapi_es(context, spent):
    return (f"DunkAPI sombra: {len(context.get('injuries', []))} lesiones, "
            f"{len(context.get('starting_lineups', []))} quintetos, "
            f"{len(context.get('team_stats', []))} equipos ritmo/eficiencia; "
            f"gastados {spent} créditos, quedan {context.get('credits_remaining')}.")
