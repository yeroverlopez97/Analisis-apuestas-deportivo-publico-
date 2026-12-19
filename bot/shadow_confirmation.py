"""Confirmación externa en sombra y señales de equipo con frecuencia.

Auditoría 2026-12-18: la doble confirmación de props NBA no es
independiente (modelo y frecuencia salen del mismo gamelog ESPN y
el modelo se encoge hacia la propia Winamax ES). La candidata a
tercera pata es el consenso PropLine (de-vig two-way o milestone),
pero todavía no está validada como confirmación obligatoria:
aquí se clasifica EN SOMBRA. Excepción posterior en el escáner:
una ALERTA contradicha por PropLine (EV externo < -3 %) baja a
observación; este módulo solo aporta el veredicto, no decide.

Reglas de honestidad de este módulo:
- Este módulo nunca cambia por sí solo el estado real
  (alerta/cerca/sin valor de bot/precision.py), nunca crea
  alertas y nunca promueve una «cerca» a alerta. Dice qué
  pasaría si la confirmación externa fuera obligatoria; el
  escáner usa solo el veredicto «contradice» como veto de una
  alerta ya clasificada, nunca como promoción.
- Sin referencia externa suficiente (>=3 casas en consenso
  two-way o >=3 clústeres de precio en milestone) el veredicto es
  «sin referencia», no un cero inventado.
- La cuota que se juzga es siempre la real de Winamax ES; la
  referencia PropLine no es apostable en España.
- Señales de equipo: frecuencia 5/10/20 con cuota mínima justa y
  objetivo, como el radar de jugador. Contexto para comprobar en
  Winamax, no alerta: sin cuota real y doble confirmación no hay
  valor demostrado, y una frecuencia alta con cuota baja puede
  ser perfectamente justa o mala.
"""
from __future__ import annotations

from .propline import _norm

# Veredicto externo: EV externo conservador contra la cuota real.
# >=0 el consenso también ve la cuota al menos justa; entre -3 % y
# 0 no confirma (el margen se come la señal); por debajo de -3 %
# el mercado externo contradice el pick.
EXTERNAL_CONFIRM_MIN_EV = 0.0
EXTERNAL_CONTRADICT_MAX_EV = -0.03
# Casos donde la auditoría pidió confirmación externa obligatoria
# en estudio antes de fiarse: EV conservador muy alto (firma de
# error de modelo) y under 0,5 triples (sesgo medido en overs).
EXTERNAL_REQUIRED_CONSERVATIVE_EV = 0.12
# Prior Beta de la frecuencia suavizada, el mismo que precision.py
# usa para el EV conservador de props: 19/20 no es 95 % seguro.
FREQUENCY_PRIOR = 5.0
TARGET_EV = 0.05


def external_reference_for_prop(consensus: dict | None,
                                milestones: dict | None, *,
                                player: str, stat: str, line: float,
                                side: str) -> dict | None:
    """Referencia externa de una prop, o None si no hay suficiente.

    Prefiere el consenso two-way de-vig (misma línea, dos caras)
    sobre la milestone de una cara. En milestone N+ (línea N-0,5):
    el over usa la probabilidad conservadora ya calculada
    (implícita/1,10) y el under se deriva con la asimetría
    honesta: su conservadora es 1 - implícita/1,07, porque la
    estimación alta del over es la que castiga al under. Usar
    1 - conservadora_over inflaría el under.
    """
    key_player = _norm(player)
    ref = (consensus or {}).get((key_player, stat, float(line), side))
    if ref and int(ref.get("books") or 0) >= 3:
        return {**ref, "source": "consenso PropLine de-vig (sombra)"}
    mile = (milestones or {}).get((key_player, stat, float(line)))
    if not mile or int(mile.get("price_clusters") or 0) < 3:
        return None
    implied = float(mile["implied_probability"])
    if side == "over":
        fair = float(mile["fair_probability"])
        conservative = float(mile["conservative_probability"])
    elif side == "under":
        fair = 1.0 - float(mile["fair_probability"])
        # 1 - implícita/1,07 (ver docstring): no 1 - implícita/1,10.
        conservative = 1.0 - implied / 1.07
    else:
        return None
    if not 0.0 < conservative < 1.0:
        return None
    return {
        "player": mile.get("player", player), "market": stat,
        "line": float(line), "side": side,
        "fair_probability": round(fair, 4),
        "conservative_probability": round(conservative, 4),
        "books": int(mile.get("books") or 0),
        "price_clusters": int(mile["price_clusters"]),
        "source": "milestone PropLine (sombra)",
    }


def requires_external_confirmation(*, stat: str, side: str, line: float,
                                   conservative_ev: float) -> bool:
    """Casos que la auditoría marcó para exigirla en estudio."""
    if conservative_ev > EXTERNAL_REQUIRED_CONSERVATIVE_EV:
        return True
    return stat == "player_threes" and side == "under" and line == 0.5


def classify_shadow_external(*, status: str, conservative_ev: float,
                             odds: float, stat: str, side: str,
                             line: float, reasons: list[str] | None = None,
                             external: dict | None = None) -> dict:
    """Clasificación sombra de una prop ya clasificada de verdad.

    Devuelve veredicto externo, EV externo conservador contra la
    cuota real de Winamax ES y el estado que tendría si la
    confirmación externa fuera obligatoria. El estado real no se
    toca: una alerta sin confirmar sigue siendo alerta hoy, y una
    «cerca» confirmada solo sube a candidata a revisión en sombra.
    """
    required = requires_external_confirmation(
        stat=stat, side=side, line=line,
        conservative_ev=conservative_ev)
    base = {
        "status_real": status,
        "requires_external": required,
        "external": external,
        "external_ev": None,
        "verdict": "sin referencia externa",
        "shadow_status": status,
        "reason_es": (
            "sin referencia externa PropLine suficiente "
            "(>=3 casas/clústeres) para esta línea: en sombra "
            "quedaría sin confirmar, no se inventa"),
    }
    if external is None:
        if status == "alerta":
            base["shadow_status"] = "cerca en sombra (sin confirmar)"
        return base
    conservative = float(external["conservative_probability"])
    external_ev = conservative * odds - 1.0
    base["external_ev"] = round(external_ev, 4)
    source = external.get("source", "PropLine (sombra)")
    if external_ev >= EXTERNAL_CONFIRM_MIN_EV:
        verdict = "confirma"
    elif external_ev < EXTERNAL_CONTRADICT_MAX_EV:
        verdict = "contradice"
    else:
        verdict = "no confirma"
    base["verdict"] = verdict
    detail = (
        f"{source}: probabilidad conservadora {conservative:.1%} "
        f"contra cuota Winamax ES {odds:.2f} = EV externo "
        f"{external_ev:+.1%}")
    blocked_by_ev_cap = any(
        "demasiado alto para un modelo" in (r or "")
        for r in (reasons or []))
    if status == "alerta":
        if verdict == "confirma":
            base["shadow_status"] = "alerta (confirmada en sombra)"
            base["reason_es"] = detail + "; la confirma un mercado externo"
        else:
            base["shadow_status"] = "cerca en sombra (sin confirmar)"
            base["reason_es"] = (
                detail + "; si la confirmación externa fuera "
                "obligatoria, bajaría a observación")
    elif status == "cerca" and blocked_by_ev_cap \
            and verdict == "confirma" and external_ev <= 0.15:
        # El techo EV>+15 % bloqueó picks que entraron: con
        # confirmación externa y EV externo creíble es candidata
        # a revisión en sombra. Nunca alerta automática.
        base["shadow_status"] = "candidata a revisión en sombra"
        base["reason_es"] = (
            detail + "; bloqueada solo por el techo de EV del "
            "modelo y el mercado externo la respalda con EV "
            "creíble: revisar en sombra, no es alerta")
    else:
        base["reason_es"] = detail + f"; veredicto externo: {verdict}"
    if required:
        base["reason_es"] += (
            " [caso de confirmación externa obligatoria en estudio: "
            "EV conservador >+12 % o under 0,5 triples]")
    return base


def frequency_signal(values: list[float], *, line: float,
                     side: str = "over",
                     prior: float = FREQUENCY_PRIOR,
                     target_ev: float = TARGET_EV) -> dict | None:
    """Señal de frecuencia 5/10/20 de un equipo (o jugador).

    `values` en orden cronológico (último = más reciente): puntos
    del equipo, goles, goles encajados, 1/0 de ambos marcan con
    línea 0,5, etc. Devuelve aciertos por ventana, probabilidad
    suavizada Beta(prior,prior) sobre la ventana mayor disponible
    (máx. 20), cuota mínima justa (1/p) y objetivo (+5 % EV).
    Sin muestra (<5) devuelve None: no hay señal que declarar.
    Es contexto para comprobar la cuota real en Winamax ES; la
    frecuencia sola no demuestra valor.
    """
    clean = [float(v) for v in (values or [])
             if isinstance(v, (int, float))]
    if len(clean) < 5 or side not in ("over", "under"):
        return None
    recent = clean[-20:]

    def hits(window: list[float]) -> int:
        if side == "over":
            return sum(v > line for v in window)
        return sum(v < line for v in window)

    windows = {}
    for size in (5, 10, 20):
        window = recent[-size:]
        windows[size] = {"hits": hits(window), "sample": len(window)}
    sample = len(recent)
    smoothed = (hits(recent) + prior) / (sample + 2.0 * prior)
    return {
        "line": float(line), "side": side, "sample": sample,
        "windows": windows,
        "frequency": round(hits(recent) / sample, 4),
        "smoothed_probability": round(smoothed, 4),
        "min_fair_odds": round(1.0 / smoothed, 3),
        "target_odds": round((1.0 + target_ev) / smoothed, 3),
        "note_es": (
            "señal de frecuencia (contexto): comprobar la cuota "
            "real en Winamax ES contra la mínima justa/objetivo; "
            "sin cuota real y doble confirmación no es alerta"),
    }


def shadow_summary_es(rows: list[dict]) -> str | None:
    """Resumen sombra de props alerta/cerca para notas del escaneo."""
    relevant = [r for r in rows
                if r.get("status_real") in ("alerta", "cerca")]
    if not relevant:
        return None
    counts: dict[str, int] = {}
    for row in relevant:
        counts[row["verdict"]] = counts.get(row["verdict"], 0) + 1
    detail = ", ".join(f"{k} {v}" for k, v in sorted(counts.items()))
    candidates = sum(
        r["shadow_status"] == "candidata a revisión en sombra"
        for r in relevant)
    text = (
        f"Confirmación externa PropLine en sombra (no cambia "
        f"alertas): {len(relevant)} props alerta/cerca — {detail}.")
    if candidates:
        text += (f" {candidates} candidata(s) a revisión en sombra "
                 "(bloqueadas por techo EV con respaldo externo; "
                 "no son alertas).")
    return text
