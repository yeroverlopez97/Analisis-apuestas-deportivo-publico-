"""Backtest walk-forward del modelo de goles en sombra.

Segunda fase de fútbol (2026-12-13): antes de que el modelo
Poisson/Dixon-Coles (bot/football_model.py) confirme o vete ningún
pick, hay que saber si sus probabilidades están calibradas contra
resultados reales. Aquí se evalúa sin mirar el futuro:

- Para cada partido, los goles esperados (λ) salen SOLO de los
  partidos anteriores de esa liga y temporada: ataque/defensa de
  cada equipo con encogimiento (shrinkage) hacia la media de la
  liga, y medias local/visitante de la liga hasta ese momento.
  Nada de usar la clasificación final: eso sería hacer trampa.
- Se predicen 1X2, totales 1,5/2,5/3,5 y ambos marcan, y se
  puntúa contra el marcador real: log-loss y Brier (menor =
  mejor), acierto del favorito 1X2 y calibración por deciles
  (cuando el modelo dice 70 %, ¿pasa el 70 % de las veces?).
- Baselines honestos: (a) Poisson con λ = media de la liga sin
  equipos (¿aporta algo saber quién juega?), (b) Poisson
  independiente rho=0 frente a Dixon-Coles (¿aporta la
  corrección?). Si el modelo no bate a la media de la liga, no
  merece confirmar nada.
- Los hiperparámetros (encogimiento, rho, partidos mínimos de
  calentamiento) se eligen en una temporada y se validan en la
  siguiente, nunca al revés: ajustar y medir en los mismos datos
  infla el resultado.

Límites honestos: esto mide calibración de probabilidades, NO
valor contra cuotas. Sin cuotas históricas de Winamax/Pinnacle no
se puede demostrar EV positivo; un modelo bien calibrado puede
seguir sin ganar a la casa si el mercado ya sabe lo mismo. Por
eso, aunque el backtest salga bien, el modelo solo podrá actuar
como segunda confirmación/veto suave en goles y ambos marcan,
nunca como señal única, y solo con la evidencia registrada.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field

from .football_model import DEFAULT_RHO, market_probabilities

TOTAL_LINES = (1.5, 2.5, 3.5)


@dataclass(frozen=True)
class BacktestParams:
    shrink_k: float = 5.0      # partidos "fantasma" de media de liga
    lambda_shrink: float = 1.0  # encoge la desviación de λ vs la liga
    rho: float = DEFAULT_RHO
    min_prior_matches: int = 5  # calentamiento por equipo


@dataclass
class _TeamState:
    played: int = 0
    goals_for: int = 0
    goals_against: int = 0


@dataclass
class MarketScore:
    """Puntuación acumulada de un mercado binario (o 1X2)."""

    n: int = 0
    log_loss: float = 0.0
    brier: float = 0.0
    # Calibración: [suma de p, suma de aciertos, n] por decil de p.
    bins: list = field(
        default_factory=lambda: [[0.0, 0.0, 0] for _ in range(10)])

    def add_binary(self, probability: float, happened: bool) -> None:
        p = min(max(probability, 1e-9), 1.0 - 1e-9)
        y = 1.0 if happened else 0.0
        self.n += 1
        self.log_loss += -(y * math.log(p) + (1 - y) * math.log(1 - p))
        self.brier += (p - y) ** 2
        bucket = min(int(p * 10), 9)
        self.bins[bucket][0] += p
        self.bins[bucket][1] += y
        self.bins[bucket][2] += 1

    def add_multiclass(self, probabilities: list[float],
                       outcome_index: int) -> None:
        p = min(max(probabilities[outcome_index], 1e-9), 1.0)
        self.n += 1
        self.log_loss += -math.log(p)
        self.brier += sum(
            (prob - (1.0 if i == outcome_index else 0.0)) ** 2
            for i, prob in enumerate(probabilities))

    @property
    def mean_log_loss(self) -> float | None:
        return self.log_loss / self.n if self.n else None

    @property
    def mean_brier(self) -> float | None:
        return self.brier / self.n if self.n else None

    def calibration(self, min_bin: int = 30) -> list[dict]:
        rows = []
        for i, (sum_p, sum_y, count) in enumerate(self.bins):
            if count >= min_bin:
                rows.append({
                    "decile": i, "n": count,
                    "predicted": sum_p / count,
                    "observed": sum_y / count,
                })
        return rows

    def calibration_error(self, min_bin: int = 30) -> float | None:
        """Error medio |predicho - observado| ponderado por decil."""
        rows = self.calibration(min_bin)
        if not rows:
            return None
        total = sum(r["n"] for r in rows)
        return sum(r["n"] * abs(r["predicted"] - r["observed"])
                   for r in rows) / total


@dataclass
class BacktestResult:
    params: BacktestParams
    matches_seen: int = 0
    matches_predicted: int = 0
    one_x_two: MarketScore = field(default_factory=MarketScore)
    totals: dict = field(default_factory=lambda: {
        line: MarketScore() for line in TOTAL_LINES})
    both_teams_score: MarketScore = field(default_factory=MarketScore)
    favourite_hits: int = 0
    # Probabilidades guardadas para análisis (mercado, p, ocurrió).
    predictions: list = field(default_factory=list)

    @property
    def favourite_accuracy(self) -> float | None:
        return (self.favourite_hits / self.matches_predicted
                if self.matches_predicted else None)

    def summary(self) -> dict:
        def score(s: MarketScore) -> dict:
            return {"n": s.n,
                    "log_loss": s.mean_log_loss,
                    "brier": s.mean_brier,
                    "calibration_error": s.calibration_error()}
        return {
            "params": {"shrink_k": self.params.shrink_k,
                       "lambda_shrink": self.params.lambda_shrink,
                       "rho": self.params.rho,
                       "min_prior_matches": self.params.min_prior_matches},
            "matches_seen": self.matches_seen,
            "matches_predicted": self.matches_predicted,
            "favourite_accuracy": self.favourite_accuracy,
            "1x2": score(self.one_x_two),
            "totals": {str(line): score(s)
                       for line, s in self.totals.items()},
            "both_teams_score": score(self.both_teams_score),
        }


def _lambdas(home: _TeamState, away: _TeamState, *,
             league_home_avg: float, league_away_avg: float,
             shrink_k: float,
             lambda_shrink: float = 1.0) -> tuple[float, float]:
    """λ desde ataque/defensa encogidos hacia la media de la liga.

    Ataque/defensa son ratios frente a la media global por equipo;
    con pocos partidos el encogimiento los acerca a 1 (equipo
    medio), que es justo lo que se quiere al principio de temporada.
    """
    mu = (league_home_avg + league_away_avg) / 2.0

    def attack(state: _TeamState) -> float:
        return ((state.goals_for + shrink_k * mu)
                / (state.played + shrink_k) / mu)

    def defence_weakness(state: _TeamState) -> float:
        return ((state.goals_against + shrink_k * mu)
                / (state.played + shrink_k) / mu)

    home_xg = league_home_avg * attack(home) * defence_weakness(away)
    away_xg = league_away_avg * attack(away) * defence_weakness(home)
    if lambda_shrink != 1.0:
        # El ataque/defensa bruto exagera los totales: encoger la
        # desviación respecto a la media de liga mejora el log-loss
        # de goles/ambos marcan sin apenas tocar el 1X2 (backtest
        # 2025-26: alfa 0,7-0,85 gana a alfa 1 en el combinado).
        home_xg = league_home_avg * (home_xg / league_home_avg) ** lambda_shrink
        away_xg = league_away_avg * (away_xg / league_away_avg) ** lambda_shrink
    # Tope sano: el modelo valida λ en (0, 8]; recortar antes.
    return (min(max(home_xg, 0.05), 6.0),
            min(max(away_xg, 0.05), 6.0))


def walk_forward(matches: list[dict], params: BacktestParams,
                 *, use_teams: bool = True) -> BacktestResult:
    """Predice cada partido solo con los anteriores de su liga.

    `matches`: dicts del cliente ESPN (competition_id, start_utc,
    state, home/away con team y score). Solo cuentan los jugados
    (state == "post" con marcador). Con use_teams=False es el
    baseline de media de liga: mismos partidos, λ sin equipos.
    """
    result = BacktestResult(params=params)
    by_league: dict[str, list[dict]] = {}
    for match in matches:
        if match.get("state") != "post":
            continue
        if (match["home"].get("score") is None
                or match["away"].get("score") is None):
            continue
        by_league.setdefault(match["competition_id"], []).append(match)

    for league_matches in by_league.values():
        league_matches.sort(key=lambda m: m["start_utc"] or "")
        teams: dict[str, _TeamState] = {}
        played = home_goals = away_goals = 0
        for match in league_matches:
            home_name = match["home"]["team"]
            away_name = match["away"]["team"]
            home_state = teams.setdefault(home_name, _TeamState())
            away_state = teams.setdefault(away_name, _TeamState())
            result.matches_seen += 1
            ready = (
                played >= 20
                and home_state.played >= params.min_prior_matches
                and away_state.played >= params.min_prior_matches)
            if ready:
                league_home_avg = home_goals / played
                league_away_avg = away_goals / played
                if use_teams:
                    home_xg, away_xg = _lambdas(
                        home_state, away_state,
                        league_home_avg=league_home_avg,
                        league_away_avg=league_away_avg,
                        shrink_k=params.shrink_k,
                        lambda_shrink=params.lambda_shrink)
                else:
                    home_xg, away_xg = league_home_avg, league_away_avg
                probs = market_probabilities(
                    home_xg, away_xg, rho=params.rho,
                    total_lines=TOTAL_LINES, handicap_lines=())
                hg, ag = match["home"]["score"], match["away"]["score"]
                outcome = 0 if hg > ag else 1 if hg == ag else 2
                result.matches_predicted += 1
                result.one_x_two.add_multiclass(
                    [probs.home_win, probs.draw, probs.away_win], outcome)
                favourite = max(range(3), key=lambda i: (
                    probs.home_win, probs.draw, probs.away_win)[i])
                if favourite == outcome:
                    result.favourite_hits += 1
                for line in TOTAL_LINES:
                    happened = hg + ag > line
                    result.totals[line].add_binary(
                        probs.total_over(line), happened)
                    result.predictions.append(
                        (f"totals_{line}", probs.total_over(line),
                         happened))
                btts = hg >= 1 and ag >= 1
                result.both_teams_score.add_binary(
                    probs.both_teams_score, btts)
                result.predictions.append(
                    ("both_teams_score", probs.both_teams_score, btts))
            # El partido entra en el estado DESPUÉS de predecirlo.
            hg, ag = match["home"]["score"], match["away"]["score"]
            home_state.played += 1
            home_state.goals_for += hg
            home_state.goals_against += ag
            away_state.played += 1
            away_state.goals_for += ag
            away_state.goals_against += hg
            played += 1
            home_goals += hg
            away_goals += ag
    return result


def grid_search(matches: list[dict], *,
                shrink_values=(3.0, 5.0, 8.0, 12.0, 20.0),
                lambda_shrink_values=(0.7, 0.85, 1.0),
                rho_values=(0.0, -0.05, -0.10, -0.13),
                min_prior_matches: int = 5) -> list[BacktestResult]:
    """Prueba combinaciones y ordena por log-loss 1X2+totales+BTTS.

    Solo para la temporada de ajuste; la elegida se valida en otra.
    """
    results = []
    for shrink_k in shrink_values:
        for lambda_shrink in lambda_shrink_values:
            for rho in rho_values:
                params = BacktestParams(
                    shrink_k=shrink_k, lambda_shrink=lambda_shrink,
                    rho=rho, min_prior_matches=min_prior_matches)
                results.append(walk_forward(matches, params))

    def combined(result: BacktestResult) -> float:
        scores = [result.one_x_two, result.both_teams_score,
                  *result.totals.values()]
        return sum(s.mean_log_loss or 9.9 for s in scores)

    return sorted(results, key=combined)


def format_report_es(*, fit_label: str, validation_label: str,
                     baseline: BacktestResult,
                     independent: BacktestResult,
                     model: BacktestResult) -> str:
    """Informe en español llano de la validación fuera de muestra."""
    def fmt(value, digits=4):
        return "—" if value is None else f"{value:.{digits}f}".replace(
            ".", ",")

    def pct(value):
        return "—" if value is None else f"{value:.1%}".replace(".", ",")

    lines = [
        f"Backtest modelo de goles (ajuste: {fit_label}; "
        f"validación: {validation_label})",
        f"Partidos predichos en validación: "
        f"{model.matches_predicted} de {model.matches_seen} jugados "
        f"(calentamiento: {model.params.min_prior_matches} partidos "
        "por equipo).",
        f"Parámetros elegidos en ajuste: encogimiento "
        f"k={fmt(model.params.shrink_k, 1)}, "
        f"alfa={fmt(model.params.lambda_shrink, 2)}, "
        f"rho={fmt(model.params.rho, 2)}.",
        "",
        "Log-loss (menor = mejor) en validación:",
        f"  1X2:            modelo {fmt(model.one_x_two.mean_log_loss)}"
        f" · Poisson indep. {fmt(independent.one_x_two.mean_log_loss)}"
        f" · media liga {fmt(baseline.one_x_two.mean_log_loss)}",
    ]
    for line in TOTAL_LINES:
        label = f"Más de {str(line).replace('.', ',')} goles"
        lines.append(
            f"  {label}: modelo {fmt(model.totals[line].mean_log_loss)}"
            f" · media liga {fmt(baseline.totals[line].mean_log_loss)}")
    lines.append(
        f"  Ambos marcan:   modelo "
        f"{fmt(model.both_teams_score.mean_log_loss)}"
        f" · media liga {fmt(baseline.both_teams_score.mean_log_loss)}")
    lines += [
        f"Acierto del favorito 1X2: {pct(model.favourite_accuracy)} "
        f"(media liga: {pct(baseline.favourite_accuracy)}).",
        "Calibración (error medio predicho vs observado por decil):",
    ]
    for name, score in (("más de 2,5 goles", model.totals[2.5]),
                        ("ambos marcan", model.both_teams_score)):
        lines.append(
            f"  {name}: {pct(score.calibration_error())}")
        for row in score.calibration():
            lines.append(
                f"    decil {row['decile']} (n={row['n']}): predicho "
                f"{pct(row['predicted'])}, observado "
                f"{pct(row['observed'])}")
    lines += [
        "",
        "Esto mide calibración contra resultados, no valor contra "
        "cuotas: sin cuotas históricas no se demuestra EV positivo.",
    ]
    return "\n".join(lines)
