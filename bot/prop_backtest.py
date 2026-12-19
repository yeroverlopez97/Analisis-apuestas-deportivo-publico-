"""Backtest walk-forward de props con gamelogs cacheados (0 gasto).

Cada partido se predice solo con los anteriores del mismo jugador.
Línea sintética honesta: suelo de la media previa de temporada
+,5 (la casa pone la línea cerca de la media; no es una cuota real
y el ROI no se calcula: se mide probabilidad, Brier/log-loss/MAE).
Compara el modelo anterior (mezcla 50/50, sd bruta) con v2
(bot/prop_model.py, sin contexto rival/ritmo: en histórico no hay
foto de equipo sin fuga, así que el contexto no se valida aquí).
"""
from __future__ import annotations

import glob
import json
import math
import statistics
from pathlib import Path

from .hit_rate import parse_gamelog
from .player_props import (DEFAULT_CV, line_probabilities,
                           project_player_stat)
from .prop_model import calibrated_probabilities, project_prop_v2

MIN_PRIOR = 20


def _metrics(rows: list[tuple[float, float, float]]) -> dict:
    if not rows:
        return {"n": 0}
    return {
        "n": len(rows),
        "brier": round(statistics.mean((p - y) ** 2 for p, y, _ in rows), 4),
        "log_loss": round(-statistics.mean(
            math.log(min(0.999, max(0.001, p)) if y
                     else 1 - min(0.999, max(0.001, p)))
            for p, y, _ in rows), 4),
        "mae": round(statistics.mean(e for _, _, e in rows), 3),
        "bias_pp": round(100 * statistics.mean(p - y for p, y, _ in rows), 2),
    }


def walk_forward(players: list[list[dict]]) -> dict:
    out: dict[str, dict] = {}
    pooled = {"anterior": [], "v2": [], "frecuencia20": []}
    for stat in DEFAULT_CV:
        rows = {"anterior": [], "v2": [], "frecuencia20": []}
        for games in players:
            for i in range(MIN_PRIOR, len(games)):
                prior, actual = games[:i], games[i]
                if actual.get(stat) is None or not actual.get("minutes"):
                    continue
                season_mean = statistics.mean(g[stat] for g in prior)
                season_minutes = statistics.mean(
                    g["minutes"] for g in prior)
                recent = prior[-20:]
                vals = [g[stat] for g in recent]
                mins = [g["minutes"] for g in recent]
                line = math.floor(season_mean) + 0.5
                y = 1.0 if actual[stat] > line else 0.0
                blended = (0.5 * season_mean / season_minutes
                           + 0.5 * sum(vals) / sum(mins))
                exp_min = 0.5 * season_minutes + 0.5 * statistics.mean(
                    mins[-10:])
                old = project_player_stat(
                    stat=stat, recent_per_game=blended * exp_min,
                    recent_minutes=exp_min, expected_minutes=exp_min,
                    recent_sd=max(statistics.pstdev(vals), 0.01))
                p_old = line_probabilities(
                    old.mean, old.sd, line, stat=stat)[0]
                rows["anterior"].append(
                    (p_old, y, abs(old.mean - actual[stat])))
                new, _ = project_prop_v2(
                    stat=stat, season_mean=season_mean,
                    season_minutes=season_minutes, recent_games=prior)
                p_new = calibrated_probabilities(
                    new.mean, new.sd, line, stat)[0]
                rows["v2"].append(
                    (p_new, y, abs(new.mean - actual[stat])))
                freq = (sum(v > line for v in vals) + 2.5) / 25.0
                rows["frecuencia20"].append(
                    (freq, y, abs(statistics.mean(vals) - actual[stat])))
        out[stat] = {k: _metrics(v) for k, v in rows.items()}
        for k in pooled:
            pooled[k].extend(rows[k])
    out["_pooled"] = {k: _metrics(v) for k, v in pooled.items()}
    return out


def load_cached_gamelogs(cache_dir: str | Path) -> list[list[dict]]:
    players = []
    for path in sorted(glob.glob(str(Path(cache_dir) / "*.json"))):
        try:
            payload = json.loads(Path(path).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if "names" not in payload:
            continue
        games = [g for g in parse_gamelog(payload) if g.get("minutes")]
        if len(games) > MIN_PRIOR:
            players.append(games)
    # Un gamelog por jugador: la caché diaria puede repetir fechas.
    unique: dict[tuple, list[dict]] = {}
    for games in players:
        key = tuple(g.get("event_id") for g in games)
        unique[key] = games
    return list(unique.values())


def main() -> int:
    cache = Path(__file__).resolve().parent.parent / "data/cache/espn-nba"
    players = load_cached_gamelogs(cache)
    result = walk_forward(players)
    print(f"Walk-forward props: {len(players)} jugadores, "
          f"línea sintética media previa +,5, sin cuotas (no ROI).")
    for stat, models in result.items():
        print(stat, models)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
