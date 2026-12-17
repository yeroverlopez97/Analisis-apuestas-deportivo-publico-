"""Fuentes gratuitas nuevas en sombra: FPL y Polymarket Gamma directo.

Regla intacta: nada de esto crea ni promueve alertas, no sustituye
Winamax ES (única cuota apostable) ni baja la doble confirmación.
Sirve para (a) tapar el hueco de lesiones de fútbol en Premier
League y (b) auditar la referencia Polymarket sin gastar OddsPapi,
incluida una futura foto de cierre etiquetada como sombra.

- Fantasy Premier League (fantasy.premierleague.com/api): JSON
  público sin clave, no documentado oficialmente (misma clase que
  ESPN: puede cambiar sin aviso). Una petición cacheada 6 h trae
  estado (disponible/duda/lesionado/sancionado), probabilidad de
  jugar, noticia y xG/xA por 90 de cada jugador de la Premier.
  Solo Premier League: no cubre LaLiga/Bundesliga/Serie A/Ligue 1
  ni UEFA, y no se extrapola a esas ligas.
- Polymarket Gamma (gamma-api.polymarket.com): API pública
  documentada de lectura sin clave. Precios solo como referencia,
  nunca para apostar desde España (sin licencia DGOJ). Se guardan
  liquidez/volumen y se descarta lo ilíquido o ambiguo (fail-closed):
  un mercado que no casa sin ambigüedad con un partido no se usa.

Uso: ``python3 -m bot.shadow_sources`` exporta
``data/fuentes-sombra-extra.json``. Fallo de una fuente = aviso
controlado; la otra sigue. Cero gasto OddsPapi.
"""
from __future__ import annotations

import json
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path

from bot.free_sources import CachedJsonClient, FreeSourceError, normalize_name

FPL_BOOTSTRAP_URL = "https://fantasy.premierleague.com/api/bootstrap-static/"
GAMMA_MARKETS_URL = (
    "https://gamma-api.polymarket.com/events"
    "?active=true&closed=false&limit=20&tag_slug={tag}"
    "&end_date_min={start}&end_date_max={end}")
GAMMA_TAGS = ("nba", "soccer")
MIN_LIQUIDITY_USD = 1000.0

SOURCE_REGISTRY_EXTRA = [
    {
        "id": "fpl_availability",
        "name": "Fantasy Premier League (bootstrap-static)",
        "status": "integrada_sombra",
        "cost": "0 €, sin clave, 1 petición cacheada 6 h",
        "contribution": (
            "Premier League: estado por jugador (duda/lesionado/"
            "sancionado), probabilidad de jugar, noticia con fecha, "
            "minutos y xG/xA por 90. Tapa el hueco de lesiones de "
            "fútbol solo en Premier."),
        "limit": ("JSON público no documentado oficialmente; puede "
                  "cambiar o bloquear sin aviso. No cubre las otras "
                  "cuatro ligas ni UEFA."),
        "reliability": "Media-alta para disponibilidad Premier; sombra.",
    },
    {
        "id": "polymarket_gamma_direct",
        "name": "Polymarket Gamma (directo, solo referencia)",
        "status": "integrada_sombra",
        "cost": "0 €, sin clave para leer (límites por IP publicados)",
        "contribution": (
            "Precios de referencia NBA/fútbol con liquidez y volumen "
            "sin gastar OddsPapi; base para auditar la referencia y "
            "para una foto de cierre sombra etiquetada como tal."),
        "limit": ("Nunca apostable desde España (sin licencia DGOJ). "
                  "Mercados ilíquidos o ambiguos se descartan; el "
                  "precio Gamma es foto con caché, no libro en vivo."),
        "reliability": "Media como referencia; nunca única confirmación.",
    },
]

_FPL_STATUS_ES = {
    "a": "disponible", "d": "duda", "i": "lesionado",
    "s": "sancionado", "u": "no disponible", "n": "fuera de plantilla",
}
# Nombres FPL -> nombre habitual en el bot/ESPN cuando difieren.
FPL_TEAM_ALIASES = {
    "spurs": "tottenham hotspur",
    "man utd": "manchester united",
    "man city": "manchester city",
    "nott m forest": "nottingham forest",
    "wolves": "wolverhampton wanderers",
    "brighton": "brighton hove albion",
    "newcastle": "newcastle united",
    "west ham": "west ham united",
    "leeds": "leeds united",
}


def _num(value):
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def parse_fpl_bootstrap(payload: dict) -> dict:
    """Disponibilidad Premier por equipo; solo jugadores señalados."""
    teams = {t.get("id"): t.get("name") for t in payload.get("teams") or []
             if isinstance(t, dict)}
    flagged: dict[str, list[dict]] = {}
    players = 0
    for element in payload.get("elements") or []:
        if not isinstance(element, dict):
            continue
        players += 1
        status = str(element.get("status") or "a").lower()
        chance = element.get("chance_of_playing_next_round")
        if status == "a" and chance in (None, 100):
            continue
        team = teams.get(element.get("team")) or "sin equipo"
        name = " ".join(x for x in (element.get("first_name"),
                                    element.get("second_name")) if x) \
            or element.get("web_name")
        flagged.setdefault(team, []).append({
            "player": name,
            "status": _FPL_STATUS_ES.get(status, status),
            "chance_of_playing_next_round": chance,
            "news": element.get("news") or None,
            "news_added": element.get("news_added"),
            "minutes": element.get("minutes"),
            "expected_goals_per_90": _num(
                element.get("expected_goals_per_90")),
            "expected_assists_per_90": _num(
                element.get("expected_assists_per_90")),
        })
    for rows in flagged.values():
        rows.sort(key=lambda r: (
            r["chance_of_playing_next_round"]
            if r["chance_of_playing_next_round"] is not None else 101))
    # Relevante = ha jugado (>=90 min) o tiene probabilidad parcial
    # de jugar; el resto son salidas de plantilla y bajas sin minutos
    # que inflan el parte y no deben pesar como una baja clave.
    relevant = {team: [r for r in rows
                       if (r["minutes"] or 0) >= 90
                       or r["chance_of_playing_next_round"] in (25, 50, 75)]
                for team, rows in flagged.items()}
    relevant = {t: r for t, r in relevant.items() if r}
    return {
        "competition": "Premier League",
        "players_seen": players,
        "teams_with_flags": len(flagged),
        "players_flagged": sum(len(v) for v in flagged.values()),
        "players_flagged_relevant": sum(len(v) for v in relevant.values()),
        "flagged_relevant_by_team": relevant,
        "flagged_by_team": flagged,
        "note": ("Solo Premier League. Duda/lesionado aquí es contexto "
                 "en sombra: no veta ni crea alertas por sí solo hasta "
                 "validarlo contra ESPN/PitchAPI."),
    }


def fpl_team_context(fpl: dict, team_name: str) -> dict | None:
    """Casa un equipo del bot con su parte FPL; ambiguo -> None."""
    target = normalize_name(team_name)
    target = FPL_TEAM_ALIASES.get(target, target)
    matches = []
    for team, rows in (fpl.get("flagged_relevant_by_team")
                       or fpl.get("flagged_by_team") or {}).items():
        key = normalize_name(team)
        key = FPL_TEAM_ALIASES.get(key, key)
        if key == target or target in key or key in target:
            matches.append((team, rows))
    if len(matches) != 1:
        return None
    team, rows = matches[0]
    return {"team": team, "flagged": rows}


def _json_list(value) -> list:
    if isinstance(value, list):
        return value
    if isinstance(value, str):
        try:
            parsed = json.loads(value)
        except json.JSONDecodeError:
            return []
        return parsed if isinstance(parsed, list) else []
    return []


def parse_polymarket_events(payload, *, min_liquidity: float =
                            MIN_LIQUIDITY_USD,
                            now: datetime | None = None,
                            window_hours: float = 72) -> dict:
    """Mercados binarios líquidos con precio de referencia.

    Fail-closed: sin dos resultados, precio fuera de (0,1), cerrado o
    liquidez bajo el mínimo -> descartado y contado por motivo.
    """
    items = payload if isinstance(payload, list) else []
    # /events anida markets; /markets devuelve la lista plana.
    events = []
    for item in items:
        if isinstance(item, dict) and isinstance(item.get("markets"), list):
            events.append(item)
        elif isinstance(item, dict):
            events.append({"title": item.get("question"),
                           "markets": [item]})
    now = now or datetime.now(timezone.utc)
    horizon = now + timedelta(hours=window_hours)
    rows, discards = [], {}
    markets_seen = 0
    for event in events:
        for market in event.get("markets") or []:
            if not isinstance(market, dict):
                continue
            markets_seen += 1
            outcomes = _json_list(market.get("outcomes"))
            prices = [_num(p) for p in
                      _json_list(market.get("outcomePrices"))]
            liquidity = _num(market.get("liquidityNum")
                             or market.get("liquidity")) or 0.0
            reason = None
            end_raw = market.get("endDate") or event.get("endDate")
            try:
                end_dt = datetime.fromisoformat(
                    str(end_raw).replace("Z", "+00:00"))
            except (TypeError, ValueError):
                end_dt = None
            if end_dt is None or not now - timedelta(hours=6) <= end_dt <= horizon:
                reason = "fuera de ventana 72h (futuros/lejano)"
            elif market.get("closed") or not market.get("active", True):
                reason = "cerrado/inactivo"
            elif len(outcomes) != 2 or len(prices) != 2:
                reason = "no binario"
            elif any(p is None or not 0.0 < p < 1.0 for p in prices):
                reason = "precio inválido"
            elif liquidity < min_liquidity:
                reason = "liquidez insuficiente"
            if reason:
                discards[reason] = discards.get(reason, 0) + 1
                continue
            rows.append({
                "event": event.get("title"),
                "question": market.get("question"),
                "slug": market.get("slug"),
                "end_date": market.get("endDate") or event.get("endDate"),
                "outcomes": [str(o) for o in outcomes],
                "reference_probabilities": prices,
                "liquidity_usd": liquidity,
                "volume_24h_usd": _num(market.get("volume24hr")),
                "source": "Polymarket Gamma (solo referencia)",
            })
    rows.sort(key=lambda r: -r["liquidity_usd"])
    return {
        "events_seen": len(events),
        "markets_seen": markets_seen,
        "markets_kept": len(rows),
        "discards": discards,
        "min_liquidity_usd": min_liquidity,
        "markets": rows,
        "note": ("Referencia sombra: no crea alertas y nunca es casa "
                 "apostable. Para CLV haría falta foto ≤60 min antes "
                 "del inicio etiquetada como cierre sombra."),
    }


def match_polymarket_fixture(markets: list[dict], home: str,
                             away: str) -> dict | None:
    """Mercado cuyo texto nombra a ambos equipos; ambiguo -> None."""
    def tokens(name: str) -> set[str]:
        stop = {"fc", "cf", "the", "de", "city", "united", "real",
                "club", "basketball"}
        return {t for t in normalize_name(name).split()
                if len(t) > 2 and t not in stop}
    home_tokens, away_tokens = tokens(home), tokens(away)
    if not home_tokens or not away_tokens:
        return None
    hits = []
    for row in markets:
        text = normalize_name(
            f"{row.get('event') or ''} {row.get('question') or ''}")
        words = set(text.split())
        if home_tokens & words and away_tokens & words:
            hits.append(row)
    return hits[0] if len(hits) == 1 else None


def export_shadow_sources(base: Path, *, transport=None) -> tuple[Path, dict]:
    base = Path(base)
    client = CachedJsonClient(
        base / "data" / "cache" / "shadow-sources", transport=transport)
    errors: list[str] = []
    fpl = None
    try:
        fpl = parse_fpl_bootstrap(
            client.get_json(FPL_BOOTSTRAP_URL, ttl_seconds=6 * 3600))
    except FreeSourceError as exc:
        errors.append(f"FPL: {exc}")
    polymarket: dict[str, dict] = {}
    now = datetime.now(timezone.utc)
    for tag in GAMMA_TAGS:
        try:
            payload = client.get_json(
                GAMMA_MARKETS_URL.format(
                    tag=tag,
                    start=now.strftime("%Y-%m-%d"),
                    end=(now + timedelta(hours=72)).strftime(
                        "%Y-%m-%d")),
                ttl_seconds=1800)
            polymarket[tag] = parse_polymarket_events(payload)
        except FreeSourceError as exc:
            errors.append(f"Polymarket Gamma[{tag}]: {exc}")
    snapshot = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "purpose": ("Contexto sombra a coste cero; no crea alertas, "
                    "Winamax ES sigue siendo la única cuota apostable "
                    "y la doble confirmación no cambia."),
        "sources": SOURCE_REGISTRY_EXTRA,
        "fpl_premier_league": fpl,
        "polymarket_gamma": polymarket,
        "errors": errors,
    }
    path = base / "data" / "fuentes-sombra-extra.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(snapshot, ensure_ascii=False, indent=2),
                    encoding="utf-8")
    return path, snapshot


def format_shadow_sources_es(snapshot: dict) -> str:
    lines = ["Fuentes sombra extra (0 €, 0 OddsPapi, no crean alertas):"]
    fpl = snapshot.get("fpl_premier_league")
    if fpl:
        lines.append(
            f"- FPL Premier: {fpl['players_seen']} jugadores vistos, "
            f"{fpl['players_flagged_relevant']} señalados relevantes "
            f"de {fpl['players_flagged']} (duda/lesión/sanción) "
            f"en {fpl['teams_with_flags']} equipos.")
    for tag, data in (snapshot.get("polymarket_gamma") or {}).items():
        lines.append(
            f"- Polymarket Gamma[{tag}] referencia: "
            f"{data['markets_kept']} mercados líquidos de "
            f"{data['markets_seen']} vistos; descartes {data['discards']}.")
    if snapshot.get("errors"):
        lines.append(f"- Avisos: {snapshot['errors']}")
    return "\n".join(lines)


def main() -> int:
    base = Path(__file__).resolve().parent.parent
    path, snapshot = export_shadow_sources(base)
    print(format_shadow_sources_es(snapshot))
    print(f"JSON: {path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
