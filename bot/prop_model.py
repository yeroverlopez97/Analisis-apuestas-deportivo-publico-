"""Modelo props v2: tasa por minuto con decaimiento + contexto real.

Auditoría 2026-12-18 (tarde): el escaneo llamaba a
``project_player_stat`` sin rival, ritmo, localía ni descanso
(factores siempre 1,0), mezclaba temporada/reciente 50/50 sin
ponderar por exposición y usaba la sd bruta de los últimos 20.
Este módulo estima, solo con partidos anteriores al objetivo:

- tasa por minuto con decaimiento (vida media 8 partidos),
  encogida hacia la tasa de temporada según minutos efectivos;
- minutos esperados EWMA encogidos hacia la temporada;
- dispersión residual por minuto + incertidumbre de minutos;
- factores de contexto (ritmo, defensa rival, localía, descanso)
  encogidos al 50 %: mueven la media, no la disparan.

Sin datos de contexto el factor es 1,0 y se declara en ``factors``.
No baja ningún umbral de alerta: eso sigue en bot/precision.py.
"""
from __future__ import annotations

import math
import statistics
from dataclasses import dataclass

from .player_props import DEFAULT_CV, PlayerProjection, line_probabilities

HALF_LIFE_GAMES = 8.0
RATE_SHRINK_MINUTES = 300.0
CONTEXT_SHRINK = 0.5  # aplicar solo la mitad del ajuste de contexto
# Temperatura logit <1: las probabilidades extremas del modelo
# venían sobreconfiadas (bin >65 %: predicha 69,5 %, real 57,6 %,
# n=33 lados cerrados; muestra pequeña, ajuste prudente).
LOGIT_TEMPERATURE = 0.92


def _clamp(v: float, lo: float, hi: float) -> float:
    return max(lo, min(hi, v))


def _shrunk_factor(raw: float) -> float:
    return 1.0 + CONTEXT_SHRINK * (_clamp(raw, 0.85, 1.18) - 1.0)


@dataclass
class PropContext:
    game_pace: float | None = None
    league_pace: float = 100.0
    opponent_factor: float | None = None
    is_home: bool | None = None
    rest_days: int | None = None


def project_prop_v2(*, stat: str, season_mean: float,
                    season_minutes: float,
                    recent_games: list[dict],
                    context: PropContext | None = None,
                    injury: str | None = None
                    ) -> tuple[PlayerProjection, float]:
    """(proyección, minutos esperados) con solo datos previos."""
    if stat not in DEFAULT_CV:
        raise ValueError(f"Estadística no soportada: {stat}")
    ctx = context or PropContext()
    games = [g for g in recent_games
             if g.get(stat) is not None and g.get("minutes")]
    season_rate = season_mean / season_minutes if season_minutes else 0.0
    if games:
        weights = [0.5 ** ((len(games) - 1 - i) / HALF_LIFE_GAMES)
                   for i in range(len(games))]
        eff_minutes = sum(w * g["minutes"] for w, g in zip(weights, games))
        decayed_rate = (sum(w * g[stat] for w, g in zip(weights, games))
                        / eff_minutes) if eff_minutes else season_rate
        rate = ((eff_minutes * decayed_rate
                 + RATE_SHRINK_MINUTES * season_rate)
                / (eff_minutes + RATE_SHRINK_MINUTES))
        minutes_ewma = (sum(w * g["minutes"] for w, g in zip(weights, games))
                        / sum(weights))
        expected_minutes = 0.65 * minutes_ewma + 0.35 * season_minutes
        minutes_sd = statistics.pstdev(
            [g["minutes"] for g in games[-10:]]) if len(games) > 1 else 0.0
    else:
        rate, expected_minutes, minutes_sd = season_rate, season_minutes, 0.0
    if injury and injury.lower() in ("day-to-day", "questionable",
                                     "doubtful"):
        expected_minutes *= 0.90

    pace_factor = (_shrunk_factor(ctx.game_pace / ctx.league_pace)
                   if ctx.game_pace and ctx.league_pace else 1.0)
    opp_factor = (_shrunk_factor(ctx.opponent_factor)
                  if ctx.opponent_factor else 1.0)
    venue_factor = 1.0
    if ctx.is_home is True:
        venue_factor = 1.005
    elif ctx.is_home is False:
        venue_factor = 0.995
    rest_factor = 1.0
    if ctx.rest_days is not None:
        if ctx.rest_days <= 0:
            rest_factor = 0.985
        elif ctx.rest_days >= 2:
            rest_factor = 1.005

    context_total = _clamp(
        pace_factor * opp_factor * venue_factor * rest_factor,
        0.93, 1.07)
    mean = rate * expected_minutes * context_total
    if games:
        residuals = [g[stat] - rate * g["minutes"] for g in games[-20:]]
        residual_sd = math.sqrt(
            statistics.mean(r * r for r in residuals)) if residuals else 0.0
        # Incertidumbre de minutos: si el rol oscila, la cola engorda.
        minutes_uncertainty = rate * minutes_sd * 0.5
        sd = math.sqrt(residual_sd ** 2 + minutes_uncertainty ** 2)
    else:
        sd = mean * DEFAULT_CV[stat]
    sd = max(sd, math.sqrt(max(mean, 0.0)), 0.01)
    return PlayerProjection(mean=mean, sd=sd, factors={
        "ritmo": pace_factor, "rival": opp_factor,
        "localia": venue_factor, "descanso": rest_factor,
    }), expected_minutes


def calibrated_probabilities(mean: float, sd: float, line: float,
                             stat: str) -> tuple[float, float, float]:
    """Probabilidades con temperatura logit (menos sobreconfianza).

    Se aplica al lado «más» y el «menos» es el complemento menos
    el empate: la coherencia más+menos+empate=1 se mantiene.
    """
    p_over, p_under, p_push = line_probabilities(mean, sd, line, stat=stat)
    if p_push >= 1.0:
        return p_over, p_under, p_push
    conditional = p_over / max(1e-9, 1.0 - p_push)
    conditional = _clamp(conditional, 0.001, 0.999)
    logit = math.log(conditional / (1.0 - conditional)) * LOGIT_TEMPERATURE
    calibrated = 1.0 / (1.0 + math.exp(-logit))
    new_over = calibrated * (1.0 - p_push)
    return new_over, max(0.0, 1.0 - p_push - new_over), p_push
