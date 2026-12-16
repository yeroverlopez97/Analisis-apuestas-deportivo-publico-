"""Precisión de picks: doble confirmación antes de decir ALERTA.

Pedido por el usuario el 2026-12-13: las alertas no terminaban de ser
precisas. El problema era que un solo número (EV >= +3 %) marcaba
ALERTA, y el modelo de props NBA —sin validar— producía EV de
+20/+45 % que encabezaban el ranking por encima de picks sharp
sólidos de +4 %. Ejemplo real del estudio 2026-12-13 15:12: seis
props marcadas ALERTA; en cinco la frecuencia reciente contradecía
el pick o era una cuota larga (Queta +0,5 triples @ 4,20).

Reglas nuevas (configurables en config.json -> precision):
- Partido: ALERTA exige EV sobre el umbral Y referencias sharp de
  acuerdo. Con dos referencias (Pinnacle + Polymarket) no pueden
  discrepar más de unos puntos de probabilidad; con una sola
  referencia nunca ALERTA (sesión del departamento 2026-12-14:
  el único positivo de partido vino de referencia única en línea
  alternativa). Cuotas extremas (muy cortas o longshots) y
  partidos a punto de empezar (cuota posiblemente caducada) bajan
  a «cerca»/observación.
- Prop NBA: ALERTA exige doble confirmación: EV del modelo Y
  frecuencia reciente que supere la probabilidad implícita de la
  cuota con margen, con muestra suficiente y sin contradicción en
  los últimos 10. Sin datos de frecuencia, nunca ALERTA. Cuotas
  largas del modelo (>2,20 por defecto) nunca ALERTA: ahí el
  error del modelo se multiplica.
- Combinada: ALERTA solo si cada pata es sólida por sí sola
  (probabilidad alta y EV individual no negativo) además del EV
  combinado sobre el umbral.
- Ranking por calidad: nivel (alerta > cerca > sin valor) y dentro
  del nivel una puntuación de calidad con el EV capado, para que
  un +44 % de modelo no tape un +4 % sharp confirmado.

Cada clasificación lleva confianza (alta/media/baja) y motivo en
español llano, para que la alerta se pueda auditar de un vistazo.
Esto sigue siendo análisis: clasificar no coloca ninguna apuesta.
"""
from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(frozen=True)
class PrecisionConfig:
    # Partido (referencia sharp)
    game_min_odds: float = 1.25
    game_max_odds: float = 3.20
    game_max_reference_spread: float = 0.05   # 5 puntos de probabilidad
    game_single_reference_min_ev: float = 0.06
    game_min_minutes_to_start: float = 20.0
    # Prop NBA (modelo sin validar + frecuencia)
    prop_min_model_ev: float = 0.08
    prop_max_odds: float = 2.20
    prop_min_odds: float = 1.40
    prop_min_sample: int = 18                 # partidos en ventana 20
    prop_frequency_margin: float = 0.08       # frec.20 > implícita + 8 pp
    prop_min_minutes: float = 20.0            # minutos medios de temporada
    prop_max_model_frequency_gap: float = 0.15
    # Mejora 2: frecuencia suavizada Beta(prior,pior) para el EV
    # conservador (15/19 no es 78,9 % seguro) y EV conservador
    # mínimo para ALERTA, no solo EV de modelo.
    prop_frequency_prior: float = 5.0
    prop_min_conservative_ev: float = 0.05
    # Combinada
    combinada_min_leg_ev: float = 0.01
    combinada_min_ev: float = 0.04
    # EV conservador de prop por encima de esto: firma probable
    # de error del modelo, nunca ALERTA sin revisión (2026-12-14).
    prop_max_conservative_ev: float = 0.15
    # Modelo de goles (fútbol, totales/ambos marcan): veto suave.
    # Si el modelo calibrado da a la selección una probabilidad
    # muy por debajo de la que exige la cuota, la alerta baja a
    # observación. Nunca promueve: sin EV sharp no hay alerta
    # aunque el modelo esté enamorado del pick.
    football_model_veto_margin: float = 0.08
    # Ranking: el EV que cuenta para ordenar se capa aquí.
    quality_ev_cap: float = 0.12

    @classmethod
    def from_dict(cls, data: dict | None) -> "PrecisionConfig":
        if not data:
            return cls()
        known = {f for f in cls.__dataclass_fields__}
        return cls(**{k: v for k, v in data.items() if k in known})


@dataclass
class Assessment:
    status: str            # "alerta" / "cerca" / "sin valor"
    confidence: str        # "alta" / "media" / "baja"
    quality: float         # puntuación de ranking (mayor = mejor)
    reasons: list[str] = field(default_factory=list)
    conservative_ev: float | None = None

    @property
    def reason_es(self) -> str:
        return "; ".join(self.reasons)


_STATUS_RANK = {"alerta": 2, "cerca": 1, "sin valor": 0}


def _pct(value: float, signed: bool = False) -> str:
    text = f"{value:+.1%}" if signed else f"{value:.1%}"
    return text.replace(".", ",")


def classify_game_pick(*, ev: float, odds: float, fair_probability: float,
                       threshold: float = 0.03, reference_count: int = 2,
                       reference_spread: float | None = None,
                       minutes_to_start: float | None = None,
                       model_probability: float | None = None,
                       cfg: PrecisionConfig = PrecisionConfig()) -> Assessment:
    """Clasifica un pick de partido contra la referencia sharp."""
    reasons: list[str] = []
    blockers: list[str] = []
    if ev < 0:
        return Assessment("sin valor", "baja", min(ev, cfg.quality_ev_cap),
                          ["la cuota paga por debajo de la probabilidad justa"])
    if ev < threshold:
        return Assessment("cerca", "baja", ev,
                          [f"EV {_pct(ev, signed=True)} por debajo del umbral de alerta"])
    # EV sobre el umbral: ahora manda la doble confirmación.
    if reference_count >= 2:
        if reference_spread is not None and \
                reference_spread > cfg.game_max_reference_spread:
            blockers.append(
                "Pinnacle y Polymarket discrepan "
                f"{_pct(reference_spread)} en la probabilidad: "
                "referencia poco fiable")
        else:
            reasons.append("Pinnacle y Polymarket de acuerdo")
    elif reference_count == 1:
        blockers.append(
            "solo una referencia sharp: falta la segunda confirmación "
            "(Pinnacle y Polymarket de acuerdo) para ALERTA")
    else:
        blockers.append("sin referencia sharp: no se puede confirmar")
    if odds < cfg.game_min_odds:
        blockers.append(f"cuota muy corta ({odds:.2f}): poco margen de error")
    if odds > cfg.game_max_odds:
        blockers.append(f"cuota larga ({odds:.2f}): el error se multiplica")
    if minutes_to_start is not None and \
            minutes_to_start < cfg.game_min_minutes_to_start:
        blockers.append("el partido empieza ya: la cuota puede estar caducada")
    if model_probability is not None:
        implied = 1.0 / odds if odds > 1.0 else 1.0
        if model_probability < implied - cfg.football_model_veto_margin:
            blockers.append(
                "el modelo de goles no lo respalda: le da "
                f"{_pct(model_probability)} frente al {_pct(implied)} "
                "que exige la cuota; queda en observación")
        elif model_probability >= implied:
            reasons.append(
                f"el modelo de goles también lo ve "
                f"({_pct(model_probability)})")
    quality = min(ev, cfg.quality_ev_cap)
    if reference_spread:
        quality -= reference_spread * 0.5
    if reference_count >= 2 and not blockers:
        quality += 0.01
    if blockers:
        return Assessment("cerca", "baja", quality - 0.02, blockers,
                          conservative_ev=ev)
    confidence = "alta" if (ev >= 0.06 and reference_count >= 2
                            and (reference_spread or 0) <= 0.025) else "media"
    reasons.append(f"EV {_pct(ev, signed=True)} contra la referencia")
    return Assessment("alerta", confidence, quality, reasons,
                      conservative_ev=ev)


def classify_prop_pick(*, model_ev: float, odds: float,
                       model_probability: float, threshold: float = 0.03,
                       frequency_20: float | None = None,
                       frequency_10: float | None = None,
                       sample_20: int = 0,
                       minutes: float | None = None,
                       injury_status: str | None = None,
                       cfg: PrecisionConfig = PrecisionConfig()) -> Assessment:
    """Clasifica una prop NBA: modelo + frecuencia, o no es ALERTA.

    model_ev/model_probability ya vienen encogidos hacia frecuencia
    y mercado (bot/player_props.shrink_probability). El EV que
    manda es el conservador: el menor entre ese modelo encogido y
    la frecuencia suavizada con prior Beta (conteo correcto: los
    empates de línea entera cuentan en la muestra y no como acierto).
    """
    implied = 1.0 / odds if odds > 1.0 else 1.0
    frequency_ev = None
    if frequency_20 is not None and sample_20 > 0:
        hits = frequency_20 * sample_20
        smoothed = ((hits + cfg.prop_frequency_prior)
                    / (sample_20 + 2.0 * cfg.prop_frequency_prior))
        frequency_ev = smoothed * odds - 1.0
    conservative = model_ev if frequency_ev is None else min(
        model_ev, frequency_ev)
    if model_ev < 0 and (frequency_ev is None or frequency_ev < 0):
        return Assessment("sin valor", "baja",
                          min(conservative, cfg.quality_ev_cap),
                          ["ni el modelo ni la frecuencia ven valor"],
                          conservative_ev=conservative)
    blockers: list[str] = []
    if model_ev < max(threshold, cfg.prop_min_model_ev):
        blockers.append(
            f"EV del modelo {_pct(model_ev, signed=True)}: para props se exige "
            f"≥ {_pct(cfg.prop_min_model_ev)} (modelo sin validar)")
    if odds > cfg.prop_max_odds:
        blockers.append(
            f"cuota larga ({odds:.2f}): en props el error del modelo "
            "se multiplica; queda en observación")
    if odds < cfg.prop_min_odds:
        blockers.append(f"cuota muy corta ({odds:.2f}) para una prop")
    if frequency_20 is None or sample_20 < cfg.prop_min_sample:
        blockers.append(
            "sin frecuencia reciente suficiente para confirmar "
            f"(muestra {sample_20})")
    else:
        if frequency_20 <= implied + cfg.prop_frequency_margin:
            blockers.append(
                f"la frecuencia reciente ({_pct(frequency_20)}) no supera "
                f"con margen lo que exige la cuota ({_pct(implied)})")
        if frequency_10 is not None and frequency_10 < implied:
            blockers.append(
                f"en los últimos 10 solo {_pct(frequency_10)}: "
                "la forma reciente contradice el pick")
        if abs(model_probability - frequency_20) > \
                cfg.prop_max_model_frequency_gap:
            blockers.append(
                "el modelo y la frecuencia discrepan mucho "
                f"({_pct(model_probability)} frente a {_pct(frequency_20)})")
    if minutes is not None and minutes < cfg.prop_min_minutes:
        blockers.append(
            f"minutos inestables ({minutes:.0f} de media): rol incierto")
    if injury_status and injury_status.lower() in (
            "out", "doubtful", "suspended", "day-to-day",
            "questionable"):
        blockers.append(
            f"en el parte de lesiones como {injury_status}: "
            "minutos/rol no fiables")
    if conservative < cfg.prop_min_conservative_ev:
        blockers.append(
            f"EV conservador {_pct(conservative, signed=True)} por "
            f"debajo del {_pct(cfg.prop_min_conservative_ev)} exigido: "
            "el EV que manda es el conservador, no el del modelo")
    if conservative > cfg.prop_max_conservative_ev:
        blockers.append(
            f"EV conservador {_pct(conservative, signed=True)} "
            "demasiado alto para un modelo sin validar: firma "
            "probable de error del modelo, queda en observación")
    quality = min(conservative, cfg.quality_ev_cap)
    if blockers:
        status = "cerca" if conservative > 0 else "sin valor"
        return Assessment(status, "baja", quality - 0.02, blockers,
                          conservative_ev=conservative)
    confidence = "alta" if (frequency_20 is not None
                            and frequency_20 >= implied + 0.12
                            and (frequency_10 or 0) >= implied + 0.05
                            ) else "media"
    reasons = [
        f"frecuencia {_pct(frequency_20 or 0)} frente a "
        f"{_pct(implied)} que exige la cuota",
        f"EV conservador {_pct(conservative, signed=True)} "
        "(el menor entre modelo y frecuencia)",
    ]
    return Assessment("alerta", confidence, quality, reasons,
                      conservative_ev=conservative)


def classify_combinada(*, ev: float, leg_evs: list[float],
                       threshold: float = 0.03,
                       cfg: PrecisionConfig = PrecisionConfig()) -> Assessment:
    """Combinada: ALERTA solo con patas sólidas por sí solas."""
    if ev < 0:
        return Assessment("sin valor", "baja", min(ev, cfg.quality_ev_cap),
                          ["EV combinado negativo: combinar multiplica "
                           "también el margen de la casa"])
    weak = [e for e in leg_evs if e < cfg.combinada_min_leg_ev]
    if ev < max(threshold, cfg.combinada_min_ev):
        return Assessment("cerca", "baja", ev,
                          ["EV combinado por debajo del umbral"])
    if weak:
        return Assessment(
            "cerca", "baja", min(ev, cfg.quality_ev_cap) - 0.02,
            ["alguna pata no tiene valor por sí sola: la combinada "
             "no la rescata"])
    confidence = "alta" if ev >= 0.06 and all(e >= 0.02 for e in leg_evs) \
        else "media"
    return Assessment("alerta", confidence,
                      min(ev, cfg.quality_ev_cap),
                      ["ambas patas con valor por sí solas y "
                       f"EV combinado {_pct(ev, signed=True)}"])


def quality_sort_key(assessment: Assessment) -> tuple[int, float]:
    """Orden de ranking: primero el nivel, luego la calidad."""
    return (_STATUS_RANK.get(assessment.status, 0), assessment.quality)
