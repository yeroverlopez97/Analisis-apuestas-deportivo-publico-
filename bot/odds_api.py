"""Cliente de The Odds API y datos demo.

Sin clave de API (variable de entorno ODDS_API_KEY) el programa funciona
en modo demo con eventos FICTICIOS etiquetados como tales. Nunca se
presentan como señales reales.

Con clave, fetch_odds() pide cuotas prepartido a The Odds API y
parse_events() las evalúa: referencia = mediana de cuotas entre casas
(consenso), candidata = cada casa. Mejora futura: usar una casa sharp
concreta como referencia cuando el usuario decida qué casas vigilar.
"""
from __future__ import annotations

import json
import statistics
import urllib.parse
import urllib.request

from datetime import datetime, timezone

from .core import Alert, evaluate_market

# ---------------------------------------------------------------- demo ----
# Datos 100 % ficticios, solo para probar la tubería completa sin clave.
# Incluye un caso que supera el umbral (+3 % EV) y otro que no, para ver
# que el filtro funciona.
DEMO_EVENTS = [
    {
        "competition": "NBA",
        "event": "[DEMO] Equipo Ficticio A vs Equipo Ficticio B",
        "market": "Ganador",
        # Referencia simétrica: prob. justa 50 % / 50 %.
        "reference_odds": {"Equipo Ficticio A": 1.91, "Equipo Ficticio B": 1.91},
        "candidates": {
            # 2.10 frente a prob. justa 50 % -> EV +5 %: alerta.
            "Casa Demo 1": {"Equipo Ficticio A": 2.10, "Equipo Ficticio B": 1.80},
            # Sin valor: no debe alertar.
            "Casa Demo 2": {"Equipo Ficticio A": 1.95, "Equipo Ficticio B": 1.95},
        },
    },
    {
        "competition": "LaLiga",
        "event": "[DEMO] Club Inventado vs Deportivo Ejemplo",
        "market": "1X2",
        "reference_odds": {
            "Club Inventado": 2.00,
            "Empate": 3.40,
            "Deportivo Ejemplo": 3.80,
        },
        "candidates": {
            # Cuotas pegadas a la referencia: EV bajo, sin alerta esperada
            # salvo que el de-vig deje algún hueco >= +3 %.
            "Casa Demo 1": {
                "Club Inventado": 2.05,
                "Empate": 3.35,
                "Deportivo Ejemplo": 3.70,
            },
        },
    },
    {
        "competition": "Premier League",
        "event": "[DEMO] Equipo Ficticio C vs Equipo Ficticio D",
        "market": "1X2",
        "phase": "live",
        "event_minute": 67,
        "score": "1-0",
        "reference_odds": {
            "Equipo Ficticio C": 1.60,
            "Empate": 4.20,
            "Equipo Ficticio D": 6.00,
        },
        "candidates": {
            "Casa Demo 1": {
                "Equipo Ficticio C": 1.75,
                "Empate": 4.00,
                "Equipo Ficticio D": 5.50,
            },
        },
    },
]


def demo_alerts(ev_threshold: float = 0.03) -> list[Alert]:
    alerts: list[Alert] = []
    for demo in DEMO_EVENTS:
        alerts.extend(
            evaluate_market(
                competition=demo["competition"],
                event=demo["event"],
                market=demo["market"],
                reference_odds=demo["reference_odds"],
                candidate_odds_by_bookmaker=demo["candidates"],
                ev_threshold=ev_threshold,
                source="demo",
                is_demo=True,
                phase=demo.get("phase", "pre_match"),
                event_minute=demo.get("event_minute"),
                score=demo.get("score"),
            )
        )
    # Mercado de jugador NBA ficticio (puntos más/menos), también [DEMO].
    from .player_props import demo_player_alerts

    alerts.extend(demo_player_alerts(ev_threshold))
    return alerts


# ------------------------------------------------------- The Odds API ----
def fetch_odds(
    *,
    api_key: str,
    sport_key: str,
    markets: list[str],
    regions: str = "eu",
    base_url: str = "https://api.the-odds-api.com/v4",
    timeout: int = 20,
) -> list[dict]:
    """GET /sports/{sport_key}/odds. Solo se llama si hay clave del usuario."""
    params = urllib.parse.urlencode(
        {
            "apiKey": api_key,
            "regions": regions,
            "markets": ",".join(markets),
            "oddsFormat": "decimal",
        }
    )
    url = f"{base_url}/sports/{sport_key}/odds?{params}"
    request = urllib.request.Request(url, headers={"User-Agent": "bot-analisis-deportivo/0.1"})
    with urllib.request.urlopen(request, timeout=timeout) as response:  # noqa: S310
        return json.loads(response.read().decode("utf-8"))


def parse_events(
    payload: list[dict],
    *,
    competition: str,
    market_key: str = "h2h",
    market_label: str = "Ganador",
    ev_threshold: float = 0.03,
    allowed_bookmakers: list[str] | None = None,
    phase: str = "auto",
) -> list[Alert]:
    """Evalúa la respuesta de The Odds API para un mercado (por defecto h2h).

    Referencia: mediana de la cuota de cada resultado entre TODAS las casas
    presentes (consenso del mercado), a la que se le quita el margen.
    Candidatas: solo las casas en allowed_bookmakers (aliases exactos de
    config.json, p. ej. "Winamax ES"); si es None, todas. Ojo: un alias
    "Winamax ES" NO casa con "Winamax DE/FR", a propósito, para no
    presentar cuotas de otro país como si fueran las .es.
    Solo genera alertas; no apuesta.
    """
    alerts: list[Alert] = []
    for event in payload:
        home, away = event.get("home_team", "?"), event.get("away_team", "?")
        per_bookmaker: dict[str, dict[str, float]] = {}
        for bookmaker in event.get("bookmakers", []):
            title = bookmaker.get("title") or bookmaker.get("key", "?")
            for market in bookmaker.get("markets", []):
                if market.get("key") != market_key:
                    continue
                outcomes = {
                    o["name"]: float(o["price"])
                    for o in market.get("outcomes", [])
                    if float(o.get("price", 0)) > 1.0
                }
                if len(outcomes) >= 2:
                    per_bookmaker[title] = outcomes
        if len(per_bookmaker) < 2:
            continue  # sin consenso mínimo no hay referencia fiable
        outcome_names = set.intersection(
            *(set(o) for o in per_bookmaker.values())
        )
        if len(outcome_names) < 2:
            continue
        reference = {
            name: statistics.median(o[name] for o in per_bookmaker.values())
            for name in outcome_names
        }
        candidates = (
            {t: o for t, o in per_bookmaker.items() if t in allowed_bookmakers}
            if allowed_bookmakers else per_bookmaker
        )
        if not candidates:
            continue  # ninguna casa vigilada (.es) en esta respuesta
        alerts.extend(
            evaluate_market(
                competition=competition,
                event=f"{home} vs {away}",
                market=market_label,
                reference_odds=reference,
                candidate_odds_by_bookmaker=candidates,
                ev_threshold=ev_threshold,
                source="odds_api",
                is_demo=False,
                phase=_phase_for_event(event, phase),
                # El endpoint de cuotas no siempre trae minuto/marcador;
                # se guardan si la fuente los incluye, si no quedan a None.
                event_minute=event.get("minute") or event.get("event_minute"),
                score=event.get("score"),
            )
        )
    return alerts


def _phase_for_event(event: dict, requested: str) -> str:
    """'auto': live si la hora de inicio ya pasó, pre_match si no."""
    if requested in ("pre_match", "live"):
        return requested
    commence = event.get("commence_time")
    if commence:
        try:
            start = datetime.fromisoformat(commence.replace("Z", "+00:00"))
            return "live" if start <= datetime.now(timezone.utc) else "pre_match"
        except ValueError:
            pass
    return "pre_match"
