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
  combinado sobre el umbral. Auditoría 2026-12-16: eso no bastaba,
  porque una pata bloqueada en solitario (una sola referencia,
  referencias que discrepan, partido inminente o veto del modelo
  de goles) se volvía ALERTA al combinarla con otra: la doble
  confirmación se «blanqueaba» combinando. Ahora cada pata debe
  pasar la misma confirmación que un pick de partido en solitario
  (salvo el EV por pata, que sigue en ≥ +1 % acordado, y la cuota
  corta, que es justo lo que la combinada viene a compensar hasta
  superar 1,50). Sin confirmación de patas, nunca ALERTA.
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
    # Igual que en partidos: a <20 min del salto la cuota puede
    # estar caducada y ya no hay margen para auditar la alerta.
    prop_min_minutes_to_start: float = 20.0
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


def game_confirmation_blockers(
        *, odds: float, reference_count: int = 2,
        reference_spread: float | None = None,
        minutes_to_start: float | None = None,
        model_probability: float | None = None,
        cfg: PrecisionConfig = PrecisionConfig(),
        include_short_odds: bool = True) -> tuple[list[str], list[str]]:
    """(bloqueos, motivos a favor) de la doble confirmación de partido.

    Es la misma criba para un pick en solitario y para cada pata de
    una combinada: combinar no puede convertir en ALERTA una pata
    que en solitario quedaría en observación. Única excepción en
    patas (`include_short_odds=False`): la cuota corta por pata,
    porque el sentido de la combinada es juntar dos patas probables
    hasta superar 1,50; el resto (doble referencia de acuerdo,
    cuota no larga, partido no inminente, sin veto del modelo de
    goles) se exige igual. El EV no se mira aquí: cada uso pone su
    umbral (alerta en solitario, ≥ +1 % por pata).
    """
    reasons: list[str] = []
    blockers: list[str] = []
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
    if include_short_odds and odds < cfg.game_min_odds:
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
    return blockers, reasons


def classify_game_pick(*, ev: float, odds: float, fair_probability: float,
                       threshold: float = 0.03, reference_count: int = 2,
                       reference_spread: float | None = None,
                       minutes_to_start: float | None = None,
                       model_probability: float | None = None,
                       cfg: PrecisionConfig = PrecisionConfig()) -> Assessment:
    """Clasifica un pick de partido contra la referencia sharp."""
    if ev < 0:
        return Assessment("sin valor", "baja", min(ev, cfg.quality_ev_cap),
                          ["la cuota paga por debajo de la probabilidad justa"])
    if ev < threshold:
        return Assessment("cerca", "baja", ev,
                          [f"EV {_pct(ev, signed=True)} por debajo del umbral de alerta"])
    # EV sobre el umbral: ahora manda la doble confirmación.
    blockers, reasons = game_confirmation_blockers(
        odds=odds, reference_count=reference_count,
        reference_spread=reference_spread,
        minutes_to_start=minutes_to_start,
        model_probability=model_probability, cfg=cfg)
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
                       minutes_to_start: float | None = None,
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
    # Fail-closed (auditoría 2026-12-16): sin minutos comprobados
    # no se puede verificar el mínimo acordado (>=20), así que no
    # hay ALERTA; antes minutes=None pasaba el filtro en silencio.
    if minutes is None:
        blockers.append(
            "sin minutos esperados comprobados: no se puede "
            f"verificar el mínimo de {cfg.prop_min_minutes:.0f}")
    elif minutes < cfg.prop_min_minutes:
        blockers.append(
            f"minutos inestables ({minutes:.0f} de media): rol incierto")
    if minutes_to_start is not None and \
            minutes_to_start < cfg.prop_min_minutes_to_start:
        blockers.append(
            "el partido empieza ya: la cuota puede estar caducada "
            "y no hay margen para auditar la alerta")
    # El parte puede venir como «Day-To-Day», «day to day»,
    # «Game Time Decision», «GTD» o «Inactive» según la fuente:
    # se normaliza antes de comparar, o el veto se escapaba por
    # formato. «Probable» no veta: es el estado oficial de
    # «casi seguro que juega», no tocado/duda.
    injury_key = "-".join(
        (injury_status or "").strip().lower()
        .replace("_", " ").split())
    if injury_key in (
            "out", "out-for-season", "doubtful", "suspended",
            "inactive", "day-to-day", "questionable",
            "game-time-decision", "gtd"):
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
                       leg_blockers: list[list[str]] | None = None,
                       threshold: float = 0.03,
                       cfg: PrecisionConfig = PrecisionConfig()) -> Assessment:
    """Combinada: ALERTA solo con patas sólidas y confirmadas.

    `leg_blockers` es la doble confirmación de cada pata
    (game_confirmation_blockers, sin la cuota corta): una pata
    bloqueada en solitario no se rescata combinando. Sin esa
    confirmación (None) o sin exactamente dos patas, nunca ALERTA:
    antes una combinada sin patas o con patas de una sola
    referencia salía ALERTA solo por el EV combinado.
    """
    if ev < 0:
        return Assessment("sin valor", "baja", min(ev, cfg.quality_ev_cap),
                          ["EV combinado negativo: combinar multiplica "
                           "también el margen de la casa"])
    if ev < max(threshold, cfg.combinada_min_ev):
        return Assessment("cerca", "baja", ev,
                          ["EV combinado por debajo del umbral"])
    blockers: list[str] = []
    if len(leg_evs) != 2:
        blockers.append(
            f"combinada con {len(leg_evs)} patas: solo se alerta "
            "la doble, con dos patas de partidos distintos")
    elif any(e < cfg.combinada_min_leg_ev for e in leg_evs):
        blockers.append(
            "alguna pata no tiene valor por sí sola: la combinada "
            "no la rescata")
    if leg_blockers is None or len(leg_blockers) != 2:
        blockers.append(
            "sin la doble confirmación de cada pata comprobada: "
            "combinar no la sustituye")
    else:
        for index, leg in enumerate(leg_blockers, start=1):
            blockers.extend(
                f"pata {index} sin confirmar: {blocker}"
                for blocker in leg)
    if blockers:
        return Assessment("cerca", "baja",
                          min(ev, cfg.quality_ev_cap) - 0.02, blockers)
    confidence = "alta" if ev >= 0.06 and all(e >= 0.02 for e in leg_evs) \
        else "media"
    return Assessment("alerta", confidence,
                      min(ev, cfg.quality_ev_cap),
                      ["ambas patas con valor y doble confirmación "
                       "por sí solas y "
                       f"EV combinado {_pct(ev, signed=True)}"])


def quality_sort_key(assessment: Assessment) -> tuple[int, float]:
    """Orden de ranking: primero el nivel, luego la calidad."""
    return (_STATUS_RANK.get(assessment.status, 0), assessment.quality)
