"""Lógica central: de-vig, probabilidad justa, EV, alertas y CLV.

Sin dependencias externas. Todas las cuotas son decimales europeas (> 1.0).
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone


def _validate_odds(odds: float, name: str = "cuota") -> float:
    odds = float(odds)
    if odds <= 1.0:
        raise ValueError(f"{name} debe ser > 1.0, recibido: {odds}")
    return odds


def implied_probability(odds: float) -> float:
    """Probabilidad implícita (con margen) de una cuota decimal."""
    return 1.0 / _validate_odds(odds)


def devig_proportional(reference_odds: dict[str, float]) -> dict[str, float]:
    """De-vig proporcional: p_i = (1/cuota_i) / sum(1/cuota_j)."""
    if len(reference_odds) < 2:
        raise ValueError("El mercado de referencia necesita al menos 2 resultados")
    raw = {o: implied_probability(c) for o, c in reference_odds.items()}
    total = sum(raw.values())
    return {o: p / total for o, p in raw.items()}


def devig_shin(reference_odds: dict[str, float]) -> dict[str, float]:
    """De-vig de Shin (1992): corrige el sesgo favorito/longshot.

    El método proporcional reparte el margen en proporción a la
    probabilidad implícita y sobreestima los longshots (la casa carga
    más margen ahí). Shin modela una fracción z de dinero «informado»
    y resuelve p_i = (sqrt(z^2 + 4(1-z) q_i^2/S) - z) / (2(1-z)),
    con q_i = 1/cuota_i y S = sum(q), buscando z tal que sum(p) = 1
    (bisección). Resultado: el favorito gana probabilidad frente al
    proporcional y el longshot la pierde; con cuotas iguales coincide.
    Sin margen (S <= 1) no hay z que resolver: se cae al proporcional.
    Mejora 3 del departamento (2026-12-13).
    """
    if len(reference_odds) < 2:
        raise ValueError("El mercado de referencia necesita al menos 2 resultados")
    raw = {o: implied_probability(c) for o, c in reference_odds.items()}
    total = sum(raw.values())
    if total <= 1.0:
        return {o: p / total for o, p in raw.items()}
    import math
    def probs(z: float) -> dict[str, float]:
        return {o: (math.sqrt(z * z + 4.0 * (1.0 - z) * q * q / total) - z)
                / (2.0 * (1.0 - z)) for o, q in raw.items()}
    lo, hi = 0.0, 0.99  # sum(p) decrece con z; en 0 suma > 1 si hay margen
    for _ in range(200):
        mid = (lo + hi) / 2.0
        if sum(probs(mid).values()) > 1.0:
            lo = mid
        else:
            hi = mid
    result = probs((lo + hi) / 2.0)
    s = sum(result.values())
    return {o: p / s for o, p in result.items()}


def devig(reference_odds: dict[str, float],
          method: str = "shin") -> dict[str, float]:
    """Quita el margen de un mercado completo (Shin por defecto).

    Recibe {resultado: cuota} con TODOS los resultados y devuelve
    {resultado: probabilidad justa}, que suma 1. method="proportional"
    conserva el método antiguo para comparar/auditar.
    """
    if method == "shin":
        return devig_shin(reference_odds)
    if method == "proportional":
        return devig_proportional(reference_odds)
    raise ValueError(f"Método de de-vig no soportado: {method}")


# Pesos por defecto de la referencia combinada (mejora 3): Pinnacle
# manda; Polymarket confirma pero no empata. Configurable en
# config.json -> data_sources.oddspapi.scan.reference_weights.
DEFAULT_REFERENCE_WEIGHTS = {"pinnacle": 0.70, "polymarket": 0.30}


def combine_references(fair_by_ref: dict[str, dict[str, float]],
                       weights: dict[str, float] | None = None
                       ) -> dict[str, float]:
    """Media ponderada de probabilidades justas por referencia.

    Antes era la mediana (con dos referencias, la media a partes
    iguales): Polymarket pesaba lo mismo que Pinnacle. Ahora Pinnacle
    70 % / Polymarket 30 % por defecto; si falta una referencia, la
    otra renormaliza a 100 %. El desacuerdo entre referencias se
    sigue midiendo aparte (spread) en el filtro de precisión.
    """
    if not fair_by_ref:
        raise ValueError("Sin referencias que combinar")
    w = dict(DEFAULT_REFERENCE_WEIGHTS)
    if weights:
        w.update({k: float(v) for k, v in weights.items()})
    used = {slug: max(0.0, w.get(slug, 0.0)) for slug in fair_by_ref}
    if sum(used.values()) <= 0:
        used = {slug: 1.0 for slug in fair_by_ref}
    total_w = sum(used.values())
    outcomes = set().union(*(f.keys() for f in fair_by_ref.values()))
    combined = {o: sum(used[slug] * fair.get(o, 0.0)
                       for slug, fair in fair_by_ref.items()) / total_w
                for o in outcomes}
    total = sum(combined.values())
    return {o: p / total for o, p in combined.items()}


def fair_odds(fair_probability: float) -> float:
    if not 0.0 < fair_probability < 1.0:
        raise ValueError(f"probabilidad justa fuera de (0, 1): {fair_probability}")
    return 1.0 / fair_probability


def expected_value(fair_probability: float, candidate_odds: float) -> float:
    """EV por unidad apostada: p_justa * cuota_candidata - 1.

    +0.03 significa un valor esperado del +3 % sobre lo apostado,
    según la probabilidad justa estimada (que puede estar equivocada).
    """
    if not 0.0 < fair_probability < 1.0:
        raise ValueError(f"probabilidad justa fuera de (0, 1): {fair_probability}")
    return fair_probability * _validate_odds(candidate_odds, "cuota candidata") - 1.0


def closing_line_value(candidate_odds: float, closing_odds: float) -> float:
    """Ratio crudo contra la cuota de cierre (con margen incluido).

    +0.05 = la cuota de la alerta era un 5 % mejor que la cuota de
    cierre CRUDA. Ojo: eso no es ventaja justa, porque la cuota de
    cierre lleva el margen de la casa (tomar 2,00 y cerrar 1,90/1,90
    da +5,3 % aquí y 0 % contra la probabilidad justa del 50 %).
    El CLV que valida el sistema es el justo (cuota tomada ×
    probabilidad justa de cierre − 1, bot/performance.py); este
    ratio queda solo para el cierre manual anotado a mano.
    """
    candidate = _validate_odds(candidate_odds, "cuota candidata")
    closing = _validate_odds(closing_odds, "cuota de cierre")
    return candidate / closing - 1.0


@dataclass
class Alert:
    competition: str
    event: str
    market: str
    outcome: str
    bookmaker: str
    candidate_odds: float
    fair_probability: float
    ev: float
    threshold: float
    source: str = "demo"  # "demo" (ficticio) u "odds_api" (real)
    is_demo: bool = True
    phase: str = "pre_match"  # "pre_match" o "live"
    event_minute: int | None = None  # minuto de partido si la fuente lo da
    score: str | None = None  # marcador si la fuente lo da, p. ej. "1-0"
    created_at: str = field(
        default_factory=lambda: datetime.now(timezone.utc).isoformat(timespec="seconds")
    )
    id: int | None = None
    closing_odds: float | None = None
    clv: float | None = None
    result: str | None = None  # "won" / "lost" / "void" cuando se sepa
    # Mercados de jugador NBA (bot/player_props.py); None en el resto.
    player: str | None = None
    team: str | None = None
    line: float | None = None  # línea más/menos, p. ej. 24.5
    side: str | None = None  # "over" / "under"
    projection_mean: float | None = None
    projection_sd: float | None = None
    hit_rate: str | None = None  # frecuencia últimos partidos (contexto)
    reference: str | None = None  # referencias sharp usadas (p. ej. Pinnacle)
    # Precisión (bot/precision.py): nivel de confianza y motivo llano.
    confidence: str | None = None  # "alta" / "media" / "baja"
    reason: str | None = None
    quality: float | None = None  # puntuación de ranking (EV capado)
    # Familia de mercado (totals/spreads/1x2/...): máximo una alerta
    # por familia y partido, para no duplicar señales correlacionadas
    # (p. ej. más de 1,5 y más de 2,5 goles a la vez).
    market_family: str | None = None
    start_time: str | None = None  # ISO 8601 UTC; para cerrar/caducar

    @property
    def fair_odds(self) -> float:
        return fair_odds(self.fair_probability)

    def describe_es(self) -> str:
        tag = "[DEMO FICTICIO] " if self.is_demo else ""
        live = ""
        if self.phase == "live":
            live = " · EN DIRECTO"
            if self.event_minute is not None:
                live += f" min {self.event_minute}"
            if self.score:
                live += f" ({self.score})"
        player = ""
        if self.player:
            player = f" · {self.player}"
            if self.team:
                player += f" ({self.team})"
            if self.projection_mean is not None:
                player += f" · proyección {self.projection_mean:.1f}".replace(".", ",")
            if self.hit_rate:
                player += f" · {self.hit_rate}"
        ref = f" · ref. {self.reference}" if self.reference else ""
        precision = ""
        if self.confidence:
            precision = f" · confianza {self.confidence}"
            if self.reason:
                precision += f" ({self.reason})"
        return (
            f"{tag}{self.competition} · {self.event}{live}{player} · {self.market} · "
            f"{self.outcome} @ {self.candidate_odds:.2f} en {self.bookmaker} · "
            f"prob. justa {self.fair_probability:.1%} "
            f"(cuota justa {self.fair_odds:.2f}) · EV {self.ev:+.1%}{ref}{precision}"
        )


def evaluate_market(
    *,
    competition: str,
    event: str,
    market: str,
    reference_odds: dict[str, float],
    candidate_odds_by_bookmaker: dict[str, dict[str, float]],
    ev_threshold: float = 0.03,
    source: str = "demo",
    is_demo: bool = True,
    phase: str = "pre_match",
    event_minute: int | None = None,
    score: str | None = None,
    fair_probabilities: dict[str, float] | None = None,
    reference: str | None = None,
) -> list[Alert]:
    """Genera alertas para las cuotas candidatas con EV >= umbral.

    reference_odds: mercado completo de referencia (para el de-vig).
    candidate_odds_by_bookmaker: {casa: {resultado: cuota}} a evaluar.
    Solo alerta, nunca apuesta: devolver una Alert no coloca nada.
    """
    if ev_threshold < 0:
        raise ValueError("El umbral de EV no puede ser negativo")
    if phase not in ("pre_match", "live"):
        raise ValueError("phase debe ser 'pre_match' o 'live'")
    # Con varias referencias sharp (Pinnacle + Polymarket) el escaneo
    # pasa las probabilidades justas ya combinadas; si no, de-vig simple.
    fair_probs = fair_probabilities or devig(reference_odds)
    alerts: list[Alert] = []
    for bookmaker, outcomes in candidate_odds_by_bookmaker.items():
        for outcome, odds in outcomes.items():
            if outcome not in fair_probs:
                continue  # resultado no presente en la referencia: no comparable
            ev = expected_value(fair_probs[outcome], odds)
            if ev >= ev_threshold:
                alerts.append(
                    Alert(
                        competition=competition,
                        event=event,
                        market=market,
                        outcome=outcome,
                        bookmaker=bookmaker,
                        candidate_odds=float(odds),
                        fair_probability=fair_probs[outcome],
                        ev=ev,
                        threshold=ev_threshold,
                        source=source,
                        is_demo=is_demo,
                        phase=phase,
                        event_minute=event_minute,
                        score=score,
                        reference=reference,
                    )
                )
    return sorted(alerts, key=lambda a: a.ev, reverse=True)
