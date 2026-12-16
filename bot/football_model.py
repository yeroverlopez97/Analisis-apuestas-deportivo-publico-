"""Modelo de goles en sombra: Poisson + corrección Dixon-Coles.

Núcleo puro, SIN conectar a alertas ni a la clasificación de picks.
Su papel en esta fase es estar probado y listo para cuando haya una
fuente de resultados/forma alimentándolo (p. ej. goles a favor/en
contra de la clasificación ESPN, ver bot/espn_football.py): a partir
de los goles esperados de cada equipo (λ local y λ visitante)
produce una matriz de marcadores coherente y de ahí las
probabilidades de los mercados que el bot ya compara: 1X2, totales
de goles (líneas ,5), ambos marcan y hándicap asiático ,5.

Por qué Dixon-Coles y no Poisson independiente a secas: el Poisson
independiente subestima los marcadores bajos con empate o 1-0/0-1.
La corrección de Dixon y Coles (1997) ajusta solo esas cuatro
celdas con un parámetro ρ (rho) típicamente en torno a -0,13:
    τ(0,0) = 1 − λL·λV·ρ
    τ(0,1) = 1 + λL·ρ
    τ(1,0) = 1 + λV·ρ
    τ(1,1) = 1 − ρ
y τ = 1 en el resto. La matriz se renormaliza tras truncar en
`max_goals`, así que suma exactamente 1 y los mercados derivados
son coherentes entre sí (más/menos de una línea suman 1, etc.).

Límites honestos: esto no es una predicción validada ni promete
valor. Sin λ bien estimados (ataque/defensa ajustados por rival,
localía, bajas) y sin calibración contra resultados reales, sus
probabilidades no deben mover ninguna alerta. Por eso vive en
sombra: primero registro completo y datos, luego ya se contrastará.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field

DEFAULT_RHO = -0.13
DEFAULT_MAX_GOALS = 10
DEFAULT_TOTAL_LINES = (0.5, 1.5, 2.5, 3.5, 4.5)
DEFAULT_HANDICAP_LINES = (-1.5, -0.5, 0.5, 1.5)


def _validate_lambda(value: float, name: str) -> float:
    value = float(value)
    if not 0.0 < value <= 8.0:
        raise ValueError(f"{name} debe estar en (0, 8], recibido: {value}")
    return value


def _validate_half_line(line: float, name: str) -> float:
    line = float(line)
    doubled = line * 2
    if abs(doubled - round(doubled)) > 1e-9 or int(round(doubled)) % 2 == 0:
        raise ValueError(
            f"{name} debe ser una línea ,5 (sin empate posible), "
            f"recibido: {line}")
    return line


def poisson_pmf(k: int, lam: float) -> float:
    """P(X = k) para X ~ Poisson(λ)."""
    if k < 0:
        raise ValueError("k no puede ser negativo")
    lam = _validate_lambda(lam, "λ")
    return math.exp(-lam) * lam ** k / math.factorial(k)


def _dixon_coles_tau(home_goals: int, away_goals: int,
                     home_xg: float, away_xg: float, rho: float) -> float:
    if home_goals == 0 and away_goals == 0:
        return 1.0 - home_xg * away_xg * rho
    if home_goals == 0 and away_goals == 1:
        return 1.0 + home_xg * rho
    if home_goals == 1 and away_goals == 0:
        return 1.0 + away_xg * rho
    if home_goals == 1 and away_goals == 1:
        return 1.0 - rho
    return 1.0


def score_matrix(home_xg: float, away_xg: float, *,
                 rho: float = DEFAULT_RHO,
                 max_goals: int = DEFAULT_MAX_GOALS
                 ) -> list[list[float]]:
    """Matriz P(local=i, visitante=j), i/j en 0..max_goals, suma 1.

    Con rho=0 es el Poisson independiente puro. Se renormaliza tras
    truncar y corregir, para que la coherencia entre mercados sea
    exacta y no dependa de la cola descartada.
    """
    home_xg = _validate_lambda(home_xg, "goles esperados del local")
    away_xg = _validate_lambda(away_xg, "goles esperados del visitante")
    if not -0.5 <= rho <= 0.5:
        raise ValueError(f"rho fuera de rango razonable [-0,5, 0,5]: {rho}")
    if max_goals < 2:
        raise ValueError("max_goals debe ser al menos 2")
    home_pmf = [poisson_pmf(i, home_xg) for i in range(max_goals + 1)]
    away_pmf = [poisson_pmf(j, away_xg) for j in range(max_goals + 1)]
    matrix: list[list[float]] = []
    for i in range(max_goals + 1):
        row = []
        for j in range(max_goals + 1):
            tau = _dixon_coles_tau(i, j, home_xg, away_xg, rho)
            if tau <= 0:
                raise ValueError(
                    "rho incompatible con estos goles esperados "
                    f"(corrección Dixon-Coles no positiva en {i}-{j})")
            row.append(home_pmf[i] * away_pmf[j] * tau)
        matrix.append(row)
    total = sum(sum(row) for row in matrix)
    return [[value / total for value in row] for row in matrix]


@dataclass(frozen=True)
class FootballProbabilities:
    """Probabilidades coherentes de los mercados del bot.

    totals: {línea: (P(más), P(menos))} para líneas ,5.
    asian_handicap: {línea del local: (P(local cubre), P(visitante
    cubre))}; la línea se suma a los goles del local, igual que en
    el catálogo OddsPapi (local -0,5 cubre ganando; +0,5 cubre
    ganando o empatando).
    """

    home_win: float
    draw: float
    away_win: float
    both_teams_score: float
    both_teams_score_no: float
    totals: dict[float, tuple[float, float]] = field(default_factory=dict)
    asian_handicap: dict[float, tuple[float, float]] = field(
        default_factory=dict)

    def total_over(self, line: float) -> float:
        return self.totals[_validate_half_line(line, "línea de totales")][0]

    def total_under(self, line: float) -> float:
        return self.totals[_validate_half_line(line, "línea de totales")][1]


def market_probabilities(
        home_xg: float, away_xg: float, *,
        rho: float = DEFAULT_RHO,
        max_goals: int = DEFAULT_MAX_GOALS,
        total_lines: tuple[float, ...] = DEFAULT_TOTAL_LINES,
        handicap_lines: tuple[float, ...] = DEFAULT_HANDICAP_LINES,
) -> FootballProbabilities:
    """Todas las probabilidades desde una única matriz de marcadores."""
    matrix = score_matrix(home_xg, away_xg, rho=rho, max_goals=max_goals)
    home_win = draw = away_win = btts = 0.0
    totals = {line: [0.0, 0.0] for line in
              (_validate_half_line(l, "línea de totales")
               for l in total_lines)}
    handicaps = {line: [0.0, 0.0] for line in
                 (_validate_half_line(l, "línea de hándicap")
                  for l in handicap_lines)}
    for i, row in enumerate(matrix):
        for j, p in enumerate(row):
            if i > j:
                home_win += p
            elif i == j:
                draw += p
            else:
                away_win += p
            if i >= 1 and j >= 1:
                btts += p
            for line, pair in totals.items():
                if i + j > line:
                    pair[0] += p
                else:
                    pair[1] += p
            for line, pair in handicaps.items():
                if i + line > j:
                    pair[0] += p
                else:
                    pair[1] += p
    return FootballProbabilities(
        home_win=home_win, draw=draw, away_win=away_win,
        both_teams_score=btts, both_teams_score_no=1.0 - btts,
        totals={line: (pair[0], pair[1]) for line, pair in totals.items()},
        asian_handicap={line: (pair[0], pair[1])
                        for line, pair in handicaps.items()},
    )
