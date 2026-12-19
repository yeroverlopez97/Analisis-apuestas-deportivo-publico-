"""Modelo de goles en producción como segunda confirmación (veto).

Tras el backtest walk-forward del 2026-12-13 (ajuste 2025-26,
1.511 partidos predichos; validación 2026-27 en curso, 456), el
modelo Poisson/Dixon-Coles bate a la media de liga en todos los
mercados y calibra bien en totales (error ~2 puntos por decil),
pero sobreestima «ambos marcan» unos 3-5 puntos. Eso sostiene un
uso concreto y limitado, el que se implementa aquí:

- Solo mercados de goles: totales 0,5-4,5 y ambos marcan.
- Solo como veto suave en bot/precision.py: si el modelo da a la
  selección una probabilidad muy por debajo de la que exige la
  cuota (margen configurable, 8 puntos por defecto), la alerta
  baja a observación. Nunca crea ni promueve alertas: la señal
  sigue siendo el EV contra Pinnacle+Polymarket.
- Si no se puede calcular (equipos que no casan entre OddsPapi y
  ESPN, pocos partidos, ESPN caído), devuelve None y la
  clasificación sigue como antes: fallar abierto, no inventar.

Los λ salen de los partidos ya jugados esta temporada en ESPN
(sin clave, caché diaria), con los parámetros elegidos en la
temporada de ajuste. No se gasta presupuesto OddsPapi.
"""
from __future__ import annotations

import re
from datetime import date, datetime, timezone

from .espn_football import DOMESTIC_LEAGUES, EspnFootballClient
from .football_backtest import BacktestParams, _TeamState, _lambdas
from .football_model import market_probabilities
from .storage import _teams_match

# Parámetros del backtest 2026-12-13 (ver README). Revisar cuando
# cierre la temporada 2026-27: reajustar en 2026-27 y validar en
# la siguiente, nunca ajustar y medir en los mismos datos.
# Elegidos por rejilla en la temporada de ajuste 2025-26 (objetivo:
# log-loss combinado 1X2+totales+ambos marcan), no en la de
# validación: elegir mirando la validación inflaría el resultado.
SHADOW_PARAMS = BacktestParams(
    shrink_k=20.0, lambda_shrink=1.0, rho=-0.10, min_prior_matches=5)

GOAL_FAMILIES = ("totals", "both_teams_score")
PRIOR_SEASON_WEIGHT = 0.5  # auditoría 2026-12-18: mejora LL y cobertura


def current_season_year(today: date | None = None) -> int:
    today = today or date.today()
    return today.year if today.month >= 7 else today.year - 1


class FootballShadowModel:
    """Probabilidad del modelo para selecciones de goles.

    `client` es un EspnFootballClient (o compatible con
    season_matches). Los partidos de cada liga se descargan una
    vez por instancia (la caché diaria del cliente hace el resto).
    """

    def __init__(self, client: EspnFootballClient | None = None, *,
                 params: BacktestParams = SHADOW_PARAMS,
                 today: date | None = None) -> None:
        self.client = client or EspnFootballClient()
        self.params = params
        self.today = today
        self._league_cache: dict[str, list[dict]] = {}

    def _season_matches(self, competition_id: str,
                        season_year: int | None = None) -> list[dict]:
        year = season_year or current_season_year(self.today)
        key = f"{competition_id}:{year}"
        if key not in self._league_cache:
            self._league_cache[key] = self.client.season_matches(
                competition_id, year)
        return self._league_cache[key]

    def probability(self, *, competition_id: str, home_team: str,
                    away_team: str, market_family: str, outcome: str,
                    start_time: datetime | None = None) -> float | None:
        """P(selección) según el modelo, o None si no se puede saber."""
        if competition_id not in DOMESTIC_LEAGUES or market_family not in GOAL_FAMILIES:
            return None
        try:
            matches = self._season_matches(competition_id)
            try:
                prior = self._season_matches(
                    competition_id,
                    current_season_year(self.today) - 1)
            except Exception:
                prior = []
        except Exception:
            return None  # ESPN caído: contexto, no tumbar el escaneo
        cutoff = None
        if start_time is not None:
            cutoff = start_time.astimezone(timezone.utc).isoformat()
        teams: dict[str, _TeamState] = {}
        played = home_goals = away_goals = 0.0
        home_key = away_key = None
        current_played: dict[str, int] = {}
        # Temporada anterior descontada al 50 %: inicializa equipos
        # y liga (cobertura validación 65,8 % -> 90,6 %, LL veto
        # 2,4841 -> 2,4705). Ascendidos sin historial: mínimo actual.
        weighted = [(m, PRIOR_SEASON_WEIGHT, False) for m in prior]
        weighted += [(m, 1.0, True) for m in matches]
        for match, weight, is_current in weighted:
            if match.get("state") != "post":
                continue
            if is_current and cutoff and \
                    (match.get("start_utc") or "") >= cutoff:
                continue
            hg, ag = match["home"].get("score"), match["away"].get("score")
            if hg is None or ag is None:
                continue
            for side, gf, ga in (("home", hg, ag), ("away", ag, hg)):
                name = match[side]["team"] or ""
                state = teams.setdefault(name, _TeamState())
                state.played += weight
                state.goals_for += weight * gf
                state.goals_against += weight * ga
                if is_current:
                    current_played[name] = current_played.get(name, 0) + 1
                if _teams_match(home_team, name):
                    home_key = name
                if _teams_match(away_team, name):
                    away_key = name
            played += weight
            home_goals += weight * hg
            away_goals += weight * ag
        if not home_key or not away_key or played < 20:
            return None
        home_state, away_state = teams[home_key], teams[away_key]
        # Con arrastre, el mínimo se exige en partidos actuales
        # solo si el equipo no tiene historial anterior suficiente.
        for key, state in ((home_key, home_state),
                           (away_key, away_state)):
            if (state.played < self.params.min_prior_matches
                    and current_played.get(key, 0)
                    < self.params.min_prior_matches):
                return None
        home_xg, away_xg = _lambdas(
            home_state, away_state,
            league_home_avg=home_goals / played,
            league_away_avg=away_goals / played,
            shrink_k=self.params.shrink_k,
            lambda_shrink=self.params.lambda_shrink)
        probs = market_probabilities(
            home_xg, away_xg, rho=self.params.rho,
            total_lines=(0.5, 1.5, 2.5, 3.5, 4.5), handicap_lines=())
        if market_family == "both_teams_score":
            if outcome.strip() == "Sí":
                return probs.both_teams_score
            if outcome.strip() == "No":
                return probs.both_teams_score_no
            return None
        found = re.search(r"(\d+)[,.](\d+)", outcome)
        if not found:
            return None
        line = float(f"{found.group(1)}.{found.group(2)}")
        if line not in probs.totals:
            return None
        if outcome.startswith("Más"):
            return probs.total_over(line)
        if outcome.startswith("Menos"):
            return probs.total_under(line)
        return None
