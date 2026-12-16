"""Mercados de jugador NBA: proyección sencilla y detección de valor.

Plantilla de modelo, NO una predicción validada: sin datos reales
conectados (NBA Stats oficial para medias/minutos, informe oficial de
lesiones y RotoWire para quintetos/minutos esperados; ver
fuentes-informacion.md) los números que entran son los que le pases.

Modelo (transparente y ajustable en config.json -> nba_player_props):
  media = (estadística reciente por partido / minutos recientes)
          × minutos esperados
          × factor de ritmo (ritmo del partido / ritmo medio de la liga)
          × factor defensivo del rival en esa estadística
          × factor local/visitante × factor de descanso
  dispersión = desviación reciente escalada por minutos, o un coeficiente
  de variación por defecto según la estadística si no se conoce.
  P(más de la línea) con aproximación normal y corrección de continuidad
  (la estadística es entera; con línea entera hay probabilidad de empate
  y la apuesta se devuelve: el EV lo tiene en cuenta).

Supuestos y límites:
- La producción por minuto reciente se mantiene; no modela cambios de rol,
  bajas de compañeros (uso), faltas, palizas (garbage time) ni prórroga.
- Los factores local/descanso son ajustes pequeños por defecto, sin
  calibrar con datos: hay que validarlos con backtesting antes de fiarse.
- La normal aproxima bien puntos/PRA y peor triples/asistencias bajas
  (distribuciones discretas y asimétricas); úsala como primera criba.
- Solo alerta si EV >= umbral del proyecto; nunca coloca apuestas.
"""
from __future__ import annotations

import math
from dataclasses import dataclass

from .core import Alert

# Coeficiente de variación por defecto (desviación / media) si no se
# conoce la desviación reciente del jugador. Valores de arranque sin
# calibrar: triples y asistencias varían más que puntos/PRA.
# Mejora 2 del departamento (2026-12-13): los CV antiguos eran
# demasiado estrechos y la normal con suelo sd=0,5 inflaba el EV de
# líneas bajas (Queta más de 0,5 triples: media 0,3 -> P=34,5 % con
# normal, cuando un conteo con media 0,3 supera 0,5 un ~26 %).
# CV realistas por estadística + suelo de dispersión de conteo
# (sd >= sqrt(media): ni Poisson es tan estrecho) y distribución
# binomial negativa discreta para rebotes/asistencias/triples.
DEFAULT_CV = {
    "player_points": 0.38,
    "player_rebounds": 0.45,
    "player_assists": 0.50,
    "player_threes": 0.75,
    "player_points_rebounds_assists": 0.33,
}

# Estadísticas de conteo bajo/medio: binomial negativa exacta en vez
# de normal (asimétricas, con masa en 0/1/2 que la normal reparte mal).
COUNT_STATS = {"player_rebounds", "player_assists", "player_threes"}

STAT_LABELS_ES = {
    "player_points": "Puntos del jugador",
    "player_rebounds": "Rebotes del jugador",
    "player_assists": "Asistencias del jugador",
    "player_threes": "Triples del jugador",
    "player_points_rebounds_assists": "Puntos + rebotes + asistencias del jugador",
}

STAT_UNIT_ES = {
    "player_points": "puntos",
    "player_rebounds": "rebotes",
    "player_assists": "asistencias",
    "player_threes": "triples",
    "player_points_rebounds_assists": "puntos+rebotes+asistencias",
}


def _clamp(value: float, low: float, high: float) -> float:
    return max(low, min(high, value))


@dataclass
class PlayerProjection:
    mean: float
    sd: float
    factors: dict[str, float]


def project_player_stat(
    *,
    stat: str,
    recent_per_game: float,
    recent_minutes: float,
    expected_minutes: float,
    recent_sd: float | None = None,
    game_pace: float = 100.0,
    league_pace: float = 100.0,
    opponent_factor: float = 1.0,
    is_home: bool | None = None,
    rest_days: int | None = None,
    home_factor: float = 1.01,
    away_factor: float = 0.99,
    back_to_back_factor: float = 0.97,
    extra_rest_factor: float = 1.01,
) -> PlayerProjection:
    """Estima media y dispersión de una estadística de jugador.

    opponent_factor: cuánto permite el rival en esa estadística frente a
    la media de la liga (1.10 = permite un 10 % más; 0.90 = un 10 % menos).
    rest_days: días de descanso antes del partido (0 = back-to-back).
    """
    if stat not in DEFAULT_CV:
        raise ValueError(f"Estadística no soportada: {stat}")
    if recent_per_game < 0 or recent_minutes <= 0 or expected_minutes <= 0:
        raise ValueError("Medias y minutos deben ser positivos")
    if game_pace <= 0 or league_pace <= 0 or opponent_factor <= 0:
        raise ValueError("Ritmo y factor del rival deben ser positivos")

    pace_factor = _clamp(game_pace / league_pace, 0.85, 1.15)
    opp_factor = _clamp(opponent_factor, 0.80, 1.25)
    venue_factor = 1.0
    if is_home is True:
        venue_factor = home_factor
    elif is_home is False:
        venue_factor = away_factor
    rest_factor = 1.0
    if rest_days is not None:
        if rest_days <= 0:
            rest_factor = back_to_back_factor
        elif rest_days >= 2:
            rest_factor = extra_rest_factor

    base = recent_per_game / recent_minutes * expected_minutes
    mean = base * pace_factor * opp_factor * venue_factor * rest_factor

    if recent_sd is not None and recent_sd > 0:
        # La dispersión crece con la raíz de los minutos jugados.
        sd = recent_sd * math.sqrt(expected_minutes / recent_minutes)
        sd *= pace_factor * opp_factor
    else:
        sd = mean * DEFAULT_CV[stat]
    # Suelo de conteo: la sd nunca por debajo de sqrt(media) (Poisson);
    # sin esto una media de 0,3 triples daba P(más de 0,5)
    # del 34,5 % y EV +44,7 % ficticio.
    sd = max(sd, math.sqrt(max(mean, 0.0)))

    return PlayerProjection(
        mean=mean,
        sd=sd,
        factors={
            "ritmo": pace_factor,
            "rival": opp_factor,
            "localia": venue_factor,
            "descanso": rest_factor,
        },
    )


def _normal_cdf(x: float) -> float:
    return 0.5 * (1.0 + math.erf(x / math.sqrt(2.0)))


def _count_pmf(mean: float, sd: float, upto: int) -> list[float]:
    """PMF binomial negativa (o Poisson si no hay sobredispersión).

    Var = media + media^2/r. Con la sd del modelo se despeja r; si
    sd^2 <= media se usa Poisson (r -> infinito). Exacta y discreta:
    la masa en 0 triples es la que es, no la que reparte una normal.
    """
    if mean <= 0:
        return [1.0] + [0.0] * upto
    var = sd * sd
    pmf = []
    if var > mean * 1.001:
        r = mean * mean / (var - mean)
        p = r / (r + mean)  # P(X=k) = C(k+r-1,k) p^r (1-p)^k
        log_pmf = r * math.log(p)
        for k in range(upto + 1):
            if k:
                log_pmf += math.log((k - 1 + r) / k) + math.log(1.0 - p)
            pmf.append(math.exp(log_pmf))
    else:
        log_pmf = -mean
        for k in range(upto + 1):
            if k:
                log_pmf += math.log(mean / k)
            pmf.append(math.exp(log_pmf))
    return pmf


def line_probabilities(
    mean: float, sd: float, line: float, stat: str | None = None
) -> tuple[float, float, float]:
    """(P(más), P(menos), P(empate)) para una línea de estadística entera.

    Línea 24.5: más = 25+, menos = 24 o menos, sin empate.
    Línea 25:   más = 26+, menos = 24 o menos, empate si hace 25.
    Rebotes/asistencias/triples (stat en COUNT_STATS): binomial
    negativa discreta. Puntos/PRA: normal con corrección de
    continuidad (medias altas, aproxima bien).
    """
    if sd <= 0:
        raise ValueError("La dispersión debe ser positiva")
    if line < 0:
        raise ValueError("La línea no puede ser negativa")
    if stat in COUNT_STATS:
        whole = int(math.floor(line))
        pmf = _count_pmf(mean, sd, whole)
        p_under = sum(pmf[:whole]) if float(line).is_integer() \
            else sum(pmf[:whole + 1])
        p_push = pmf[whole] if float(line).is_integer() else 0.0
        p_over = max(0.0, 1.0 - p_under - p_push)
        return p_over, p_under, p_push
    over_threshold = math.floor(line) + 0.5
    under_threshold = math.ceil(line) - 0.5
    p_over = 1.0 - _normal_cdf((over_threshold - mean) / sd)
    p_under = _normal_cdf((under_threshold - mean) / sd)
    p_push = max(0.0, 1.0 - p_over - p_under)
    return p_over, p_under, p_push


def shrink_probability(model_p: float, *, frequency_p: float | None = None,
                       market_p: float | None = None,
                       model_weight: float = 0.50) -> float:
    """Encoge la probabilidad del modelo hacia frecuencia y mercado.

    El modelo sin validar no manda solo (mejora 2): su probabilidad
    se mezcla con la frecuencia reciente suavizada y con la
    probabilidad justa que implica el propio mercado de la prop
    (de-vig de más/menos de Winamax). Sin frecuencia, 60/40 con el
    mercado; sin mercado, 70/30 con la frecuencia; sin ninguno, el
    modelo se encoge hacia 0,5 un 25 %.
    """
    priors = []
    if frequency_p is not None:
        priors.append(frequency_p)
    if market_p is not None:
        priors.append(market_p)
    if not priors:
        return 0.75 * model_p + 0.25 * 0.5
    prior = sum(priors) / len(priors)
    w = model_weight if len(priors) == 2 else 0.60
    return w * model_p + (1.0 - w) * prior


def prop_expected_value(p_win: float, p_push: float, odds: float) -> float:
    """EV por unidad: ganar paga la cuota, empatar devuelve lo apostado."""
    if odds <= 1.0:
        raise ValueError("La cuota debe ser > 1.0")
    return p_win * odds + p_push - 1.0


def _fmt_line_es(line: float) -> str:
    return f"{line:.1f}".replace(".", ",")


def evaluate_player_prop(
    *,
    player: str,
    team: str,
    event: str,
    stat: str,
    line: float,
    projection: PlayerProjection,
    candidate_odds_by_bookmaker: dict[str, dict[str, float]],
    ev_threshold: float = 0.03,
    source: str = "demo",
    is_demo: bool = True,
    phase: str = "pre_match",
) -> list[Alert]:
    """Alertas de jugador si el EV de más/menos supera el umbral.

    candidate_odds_by_bookmaker: {casa: {"over": cuota, "under": cuota}}.
    La probabilidad sale del modelo de proyección, no del consenso de
    mercado: por eso la alerta lleva la proyección para poder auditarla.
    Solo alerta, nunca apuesta.
    """
    if ev_threshold < 0:
        raise ValueError("El umbral de EV no puede ser negativo")
    p_over, p_under, p_push = line_probabilities(
        projection.mean, projection.sd, line, stat=stat
    )
    sides = {
        "over": (p_over, f"Más de {_fmt_line_es(line)} {STAT_UNIT_ES[stat]}"),
        "under": (p_under, f"Menos de {_fmt_line_es(line)} {STAT_UNIT_ES[stat]}"),
    }
    alerts: list[Alert] = []
    for bookmaker, odds_by_side in candidate_odds_by_bookmaker.items():
        for side, odds in odds_by_side.items():
            if side not in sides:
                continue
            p_win, outcome = sides[side]
            if not 0.0 < p_win < 1.0:
                continue
            ev = prop_expected_value(p_win, p_push, float(odds))
            if ev >= ev_threshold:
                alerts.append(
                    Alert(
                        competition="NBA",
                        event=event,
                        market=STAT_LABELS_ES[stat],
                        outcome=outcome,
                        bookmaker=bookmaker,
                        candidate_odds=float(odds),
                        fair_probability=p_win,
                        ev=ev,
                        threshold=ev_threshold,
                        source=source,
                        is_demo=is_demo,
                        phase=phase,
                        player=player,
                        team=team,
                        line=float(line),
                        side=side,
                        projection_mean=projection.mean,
                        projection_sd=projection.sd,
                    )
                )
    return sorted(alerts, key=lambda a: a.ev, reverse=True)


def demo_player_alerts(ev_threshold: float = 0.03) -> list[Alert]:
    """Alerta de jugador con datos 100 % ficticios, etiquetada [DEMO]."""
    projection = project_player_stat(
        stat="player_points",
        recent_per_game=24.0,   # media reciente ficticia
        recent_minutes=32.0,
        expected_minutes=34.0,  # se espera que juegue algo más
        game_pace=102.0,
        league_pace=100.0,
        opponent_factor=1.05,   # rival ficticio que permite más puntos
        is_home=True,
        rest_days=2,
    )
    return evaluate_player_prop(
        player="[DEMO] Jugador Ficticio",
        team="Equipo Ficticio A",
        event="[DEMO] Equipo Ficticio A vs Equipo Ficticio B",
        stat="player_points",
        line=24.5,
        projection=projection,
        candidate_odds_by_bookmaker={
            # Cuota ficticia generosa en el más: debe alertar.
            "Casa Demo 1": {"over": 2.00, "under": 1.80},
            # Sin valor suficiente: no debe alertar.
            "Casa Demo 2": {"over": 1.55, "under": 2.30},
        },
        ev_threshold=ev_threshold,
        source="demo",
        is_demo=True,
    )
