"""Fuentes nuevas en sombra (2026-12-18): LUMA NBA + beyondELO fútbol.

Regla intacta: nada de esto crea ni promueve alertas, no sustituye
Winamax ES (única cuota apostable) ni baja la doble confirmación.
Sirve como contexto/auditoría: impacto de jugador NBA para pesar
bajas y fuerza de equipo, y Elo europeo entre ligas para contrastar
el modelo de fútbol (sobre todo UEFA, donde no hay liga común).

- LUMA Basketball Research (lumahoops.org): API pública de lectura
  sin clave, 25 consultas/día por IP (con clave gratuita por correo,
  1.500/día; no se ha pedido ninguna). Aquí se gastan como máximo
  2 consultas por exportación con caché de 24 h: tablero LOKI
  (rating predictivo por jugador, pts/100 posesiones, con rangos
  90 %) y ARC ventana 2 temporadas de los jugadores de rotación
  (impacto pts/100). Uso en otros proyectos permitido con crédito
  «LUMA Basketball Research, <modelo>»; las salidas congeladas en
  GitHub son CC BY 4.0. No reconstruye sus modelos (propietarios):
  solo consume los números publicados. Sin lesiones ni minutos
  previstos: eso sigue viniendo de ESPN/DunkAPI.
- beyondELO (beyondelo.com): Elo de clubes y jugadores de 55 países
  UEFA, datos CC BY 4.0 (uso comercial permitido con atribución),
  API REST documentada. Exige clave gratuita de cuenta
  (10/min, 100/día): NO se creó ninguna cuenta. El código queda
  preparado y probado con fixtures; sin ``BEYONDELO_API_KEY`` en el
  entorno no hace ninguna petición y lo declara en la exportación.
  Con clave haría 1 petición/día (caché 24 h), muy por debajo del
  límite. La clave nunca se guarda en el repo ni en la exportación.

Uso: ``python3 -m bot.extra_sources_shadow`` exporta
``data/fuentes-nuevas-sombra.json``. Fallo de una fuente = aviso
controlado en ``errors``; la otra sigue. Cero gasto OddsPapi.
Veredicto completo de candidatas: docs/fuentes-nuevas-2026-12-18.md.
"""
from __future__ import annotations

import csv
import hashlib
import io
import json
import os
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

from bot.free_sources import FreeSourceError

LUMA_URL = "https://lumahoops.org/api/luma/q"
# Respaldo congelado CC BY 4.0 si la API corta (observado 2026-12-18):
# tablero LOKI R1 de pretemporada en GitHub, sin equipo por jugador.
LUMA_LOKI_CSV_URL = (
    "https://raw.githubusercontent.com/lumahoops/NBA/main/"
    "loki/{season_label}/R1/v3.3/board.csv")
LUMA_ATTRIBUTION = "LUMA Basketball Research, ARC v3.1 / LOKI v3.3"
BEYONDELO_BASE = "https://public-api.beyondelo.com/v1"
BEYONDELO_ATTRIBUTION = "beyondELO (https://beyondelo.com) — CC BY 4.0"
# Países de las cinco ligas en códigos beyondELO/UEFA.
BEYONDELO_COUNTRIES = {
    "ENG": "Premier League", "ESP": "LaLiga", "GER": "Bundesliga",
    "ITA": "Serie A", "FRA": "Ligue 1",
}

SOURCE_REGISTRY_NEW = [
    {
        "id": "luma_arc_loki",
        "name": "LUMA Basketball Research (ARC/LOKI)",
        "status": "integrada_sombra",
        "sport": "nba",
        "cost": "0 €, sin clave (25 consultas/día por IP; aquí máx. 2/día con caché 24 h)",
        "contribution": (
            "NBA: impacto por jugador ARC (ventana 2 temporadas) y "
            "rating predictivo LOKI con rangos 90 %, en pts/100 "
            "posesiones. Pesa cuánto vale una baja y la fuerza real "
            "de cada plantilla más allá del box score."),
        "limit": (
            "Modelos propietarios: consumir números publicados, no "
            "reconstruirlos. Sin lesiones/minutos previstos. "
            "Crédito obligatorio al mostrar los números."),
        "reliability": "Media-alta como impacto; sombra, nunca crea alertas.",
        "attribution": LUMA_ATTRIBUTION,
    },
    {
        "id": "beyondelo",
        "name": "beyondELO (Elo clubes/jugadores UEFA)",
        "status": "preparada_sin_clave",
        "sport": "football",
        "cost": "0 € con clave gratuita de cuenta (10/min, 100/día); aquí 1/día con caché 24 h",
        "contribution": (
            "Fútbol cinco ligas + UEFA: Elo de club comparable entre "
            "ligas (con desviación RD y ventaja local HFA) y Elo de "
            "jugador. Contraste de fuerza para el modelo, clave en "
            "cruces UEFA sin liga común."),
        "limit": (
            "Exige cuenta/clave gratuita (no creada). Datos CC BY "
            "4.0 con atribución; resultados/alineaciones de origen "
            "FotMob según su página «About»."),
        "reliability": "Media; sin verificar en vivo hasta tener clave.",
        "attribution": BEYONDELO_ATTRIBUTION,
    },
]

_HEADERS = {
    "User-Agent": ("QuilloAlertas/1.0 (personal shadow context; "
                   "max 2 queries/day, cached 24h)"),
    "Accept": "application/json",
}


def _default_transport(url: str, headers: dict, timeout: float,
                       body: bytes | None = None):
    request = urllib.request.Request(
        url, headers=headers, data=body,
        method="POST" if body is not None else "GET")
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return response.status, response.read()
    except urllib.error.HTTPError as exc:
        return exc.code, exc.read()[:2000]


class ExtraClient:
    """JSON GET/POST con caché TTL; transport inyectable para tests.

    La clave de caché incluye URL y cuerpo, nunca cabeceras (la
    clave de beyondELO no toca disco).
    """

    def __init__(self, cache_dir: str | Path, *, timeout: float = 30.0,
                 transport=None, now=None):
        self.cache_dir = Path(cache_dir)
        self.timeout = timeout
        self.transport = transport or _default_transport
        self.now = now  # callable -> epoch, solo para tests

    def _epoch(self) -> float:
        return float(self.now() if self.now else time.time())

    def request_json(self, url: str, *, ttl_seconds: float,
                     payload: dict | None = None,
                     extra_headers: dict | None = None):
        body = (json.dumps(payload).encode("utf-8")
                if payload is not None else None)
        key = hashlib.sha256(
            url.encode() + b"\0" + (body or b"")).hexdigest()[:24]
        path = self.cache_dir / f"{key}.json"
        if path.exists():
            try:
                cached = json.loads(path.read_text(encoding="utf-8"))
                if self._epoch() - float(cached["fetched_at"]) <= ttl_seconds:
                    return cached["payload"]
            except (OSError, ValueError, KeyError, TypeError):
                pass
        headers = dict(_HEADERS)
        if body is not None:
            headers["Content-Type"] = "application/json"
        headers.update(extra_headers or {})
        host = urllib.parse.urlparse(url).netloc
        try:
            status, raw = self.transport(url, headers, self.timeout, body)
        except Exception as exc:
            raise FreeSourceError(
                f"{host} no respondió ({type(exc).__name__})") from exc
        if status != 200:
            # 429 = límite alcanzado: no insistir en bucle.
            raise FreeSourceError(
                f"{host} devolvió HTTP {status}; no insistir en bucle")
        try:
            parsed = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise FreeSourceError(f"{host} no devolvió JSON") from exc
        try:
            self.cache_dir.mkdir(parents=True, exist_ok=True)
            path.write_text(json.dumps(
                {"fetched_at": self._epoch(), "url": url,
                 "payload": parsed}), encoding="utf-8")
        except OSError:
            pass
        return parsed

    def request_text(self, url: str, *, ttl_seconds: float) -> str:
        """GET de texto (CSV congelado) con la misma caché TTL."""
        key = hashlib.sha256(url.encode() + b"\0text").hexdigest()[:24]
        path = self.cache_dir / f"{key}.json"
        if path.exists():
            try:
                cached = json.loads(path.read_text(encoding="utf-8"))
                if self._epoch() - float(cached["fetched_at"]) <= ttl_seconds:
                    return cached["payload"]
            except (OSError, ValueError, KeyError, TypeError):
                pass
        host = urllib.parse.urlparse(url).netloc
        try:
            status, raw = self.transport(
                url, dict(_HEADERS), self.timeout, None)
        except Exception as exc:
            raise FreeSourceError(
                f"{host} no respondió ({type(exc).__name__})") from exc
        if status != 200:
            raise FreeSourceError(
                f"{host} devolvió HTTP {status}; no insistir en bucle")
        try:
            text = raw.decode("utf-8")
        except UnicodeDecodeError as exc:
            raise FreeSourceError(f"{host} no devolvió texto") from exc
        try:
            self.cache_dir.mkdir(parents=True, exist_ok=True)
            path.write_text(json.dumps(
                {"fetched_at": self._epoch(), "url": url,
                 "payload": text}), encoding="utf-8")
        except OSError:
            pass
        return text


def _num(value):
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


# -- LUMA (NBA) -------------------------------------------------------------

def luma_queries(season_end_year: int) -> dict[str, str]:
    """Consultas fijas y acotadas (máx. 200 filas, límite de LUMA)."""
    return {
        "loki": (
            "select name, team, net, lo90, hi90, evidence "
            "from loki_release order by net desc limit 200"),
        "arc": (
            "select p.name, a.team, a.net, a.\"O\", a.\"D\", a.poss, a.gp "
            "from arc_season a join players p on p.pid = a.pid "
            f"where a.season = {int(season_end_year)} "
            "and a.\"window\" = 2 and a.poss >= 300 "
            "order by a.poss desc limit 200"),
    }


def parse_luma_payload(payload: dict) -> list[dict]:
    """Filas {columna: valor}; payload inválido -> lista vacía."""
    if not isinstance(payload, dict) or not payload.get("ok"):
        return []
    columns = payload.get("columns") or []
    rows = []
    for row in payload.get("rows") or []:
        if isinstance(row, list) and len(row) == len(columns):
            rows.append(dict(zip(columns, row)))
    return rows


def _team_means(rows: list[dict], value_key: str,
                weight_key: str | None = None) -> dict:
    by_team: dict[str, list[tuple[float, float]]] = {}
    for row in rows:
        team, value = row.get("team"), _num(row.get(value_key))
        if not team or value is None:
            continue
        weight = _num(row.get(weight_key)) if weight_key else None
        by_team.setdefault(team, []).append(
            (value, weight if weight and weight > 0 else 1.0))
    return {
        team: {
            "players_listed": len(values),
            "mean": round(
                sum(v * w for v, w in values) / sum(w for _, w in values),
                2),
        }
        for team, values in sorted(by_team.items())
    }


def summarize_luma(loki_rows: list[dict], arc_rows: list[dict],
                   *, season_end_year: int) -> dict:
    return {
        "ok": bool(loki_rows or arc_rows),
        "season_end_year": season_end_year,
        "units": "pts/100 posesiones frente a la posesión media de la liga",
        "loki_players": len(loki_rows),
        "arc_players": len(arc_rows),
        "loki_top10": loki_rows[:10],
        "loki_all": loki_rows,
        "arc_all": arc_rows,
        # Medias solo sobre los jugadores listados (top-200): foto
        # parcial de plantilla, etiquetada como tal, no rating oficial
        # de equipo.
        "loki_team_mean_listed": _team_means(loki_rows, "net"),
        "arc_team_mean_listed_poss_weighted": _team_means(
            arc_rows, "net", "poss"),
        "note": (
            "Impacto en sombra para pesar bajas/fuerza; no crea "
            "alertas ni sustituye la doble confirmación. LOKI se "
            "actualiza por releases (semanal en temporada); ARC "
            "ventana 2 temporadas estabiliza muestras cortas."),
        "attribution": LUMA_ATTRIBUTION,
    }


def parse_luma_loki_csv(text: str, *, limit: int = 200) -> list[dict]:
    """Tablero LOKI congelado de GitHub (sin equipo por jugador)."""
    rows = []
    for row in csv.DictReader(io.StringIO(text)):
        net = _num(row.get("loki"))
        if not row.get("name") or net is None:
            continue
        rows.append({
            "name": row["name"], "team": None, "net": net,
            "lo90": _num(row.get("lo90")), "hi90": _num(row.get("hi90")),
            "evidence": row.get("evidence"),
            "status": row.get("status"),
            "rank": _num(row.get("rank_all")),
        })
        if len(rows) >= limit:
            break
    return rows


def fetch_luma(client: ExtraClient, *, season_end_year: int) -> dict:
    rows: dict[str, list[dict]] = {}
    failures: list[str] = []
    for name, sql in luma_queries(season_end_year).items():
        try:
            payload = client.request_json(
                LUMA_URL, ttl_seconds=24 * 3600,
                payload={"tool": "sql", "args": {"query": sql}})
            rows[name] = parse_luma_payload(payload)
            if not rows[name]:
                failures.append(f"LUMA[{name}] sin filas válidas")
        except Exception as exc:  # una consulta caída no tumba la otra
            rows[name] = []
            failures.append(f"LUMA[{name}]: {exc}")
    if not rows.get("loki") and not rows.get("arc"):
        # Respaldo: tablero LOKI congelado CC BY 4.0 en GitHub.
        # Es foto de pretemporada (R1) y sin equipo: se etiqueta.
        season_label = (f"{season_end_year - 1}-"
                        f"{str(season_end_year)[-2:]}")
        try:
            text = client.request_text(
                LUMA_LOKI_CSV_URL.format(season_label=season_label),
                ttl_seconds=7 * 24 * 3600)
            frozen = parse_luma_loki_csv(text)
        except Exception as exc:
            failures.append(f"LUMA GitHub congelado: {exc}")
            frozen = []
        if not frozen:
            raise FreeSourceError("; ".join(failures) or "LUMA sin filas")
        summary = summarize_luma(frozen, [],
                                 season_end_year=season_end_year)
        summary["source"] = "github_frozen_loki_r1"
        summary["partial_errors"] = failures + [
            "API LUMA no respondió; se usa el tablero LOKI R1 "
            "congelado de pretemporada (CC BY 4.0, sin equipo ni ARC)"]
        return summary
    summary = summarize_luma(rows.get("loki") or [], rows.get("arc") or [],
                             season_end_year=season_end_year)
    summary["source"] = "api"
    if failures:
        summary["partial_errors"] = failures
    return summary


# -- beyondELO (fútbol, preparada sin clave) --------------------------------

def parse_beyondelo_clubs(payload: dict) -> dict:
    """Clubes de las cinco ligas desde GET /v1/clubs (data+meta)."""
    data = payload.get("data") if isinstance(payload, dict) else None
    meta = (payload.get("meta") or {}) if isinstance(payload, dict) else {}
    by_country: dict[str, list[dict]] = {c: [] for c in BEYONDELO_COUNTRIES}
    for club in data or []:
        if not isinstance(club, dict):
            continue
        code = club.get("country_code")
        if code not in by_country or _num(club.get("elo")) is None:
            continue
        by_country[code].append({
            "club": club.get("name"),
            "slug": club.get("slug"),
            "elo": _num(club.get("elo")),
            "rd": _num(club.get("rd")),
            "hfa": _num(club.get("hfa")),
            "rank": club.get("rank"),
            "country_rank": club.get("country_rank"),
            "last_match_date": club.get("last_match_date"),
        })
    leagues = {}
    for code, clubs in by_country.items():
        clubs.sort(key=lambda c: -c["elo"])
        leagues[BEYONDELO_COUNTRIES[code]] = {
            "country_code": code,
            "clubs": clubs,
            "clubs_listed": len(clubs),
            "elo_mean_listed": (
                round(sum(c["elo"] for c in clubs) / len(clubs), 1)
                if clubs else None),
        }
    return {
        "ok": any(v["clubs"] for v in leagues.values()),
        "as_of": meta.get("as_of"),
        "leagues": leagues,
        "note": (
            "Elo comparable entre ligas en sombra; contraste del "
            "modelo, nunca crea alertas. Lista paginada a 1.000 "
            "clubes ranked: si una liga sale incompleta se ve en "
            "clubs_listed."),
        "attribution": BEYONDELO_ATTRIBUTION,
    }


def fetch_beyondelo(client: ExtraClient, api_key: str | None) -> dict:
    if not api_key:
        return {
            "ok": False,
            "status": "preparada_sin_clave",
            "note": (
                "Sin BEYONDELO_API_KEY no se hace ninguna petición. "
                "Clave gratuita de cuenta (100/día, CC BY 4.0) "
                "pendiente de crear por el usuario y guardar por la "
                "vía segura; entonces 1 petición/día con caché 24 h."),
            "attribution": BEYONDELO_ATTRIBUTION,
        }
    payload = client.request_json(
        f"{BEYONDELO_BASE}/clubs?ranked=true&per_page=1000",
        ttl_seconds=24 * 3600,
        extra_headers={"X-API-Key": api_key})
    return parse_beyondelo_clubs(payload)


# -- Exportación --------------------------------------------------------------

def export_extra_sources(base: Path, *, transport=None,
                         now: datetime | None = None,
                         beyondelo_key: str | None = None
                         ) -> tuple[Path, dict]:
    """Foto sombra; ``beyondelo_key=None`` lee el entorno, '' lo apaga."""
    base = Path(base)
    now = now or datetime.now(timezone.utc)
    if beyondelo_key is None:
        beyondelo_key = os.environ.get("BEYONDELO_API_KEY") or ""
    client = ExtraClient(base / "data" / "cache" / "extra-sources",
                         transport=transport)
    errors: list[str] = []
    season_end_year = now.year + 1 if now.month >= 7 else now.year
    try:
        luma = fetch_luma(client, season_end_year=season_end_year)
    except Exception as exc:
        luma = {"ok": False, "error": str(exc),
                "attribution": LUMA_ATTRIBUTION}
        errors.append(f"LUMA: {exc}")
    try:
        beyondelo = fetch_beyondelo(client, beyondelo_key or None)
    except Exception as exc:
        beyondelo = {"ok": False, "error": str(exc),
                     "attribution": BEYONDELO_ATTRIBUTION}
        errors.append(f"beyondELO: {exc}")
    snapshot = {
        "generated_at": now.isoformat(),
        "purpose": (
            "Contexto sombra a coste cero; no crea alertas, Winamax "
            "ES sigue siendo la única cuota apostable y la doble "
            "confirmación no cambia."),
        "sources": SOURCE_REGISTRY_NEW,
        "football_beyondelo": beyondelo,
        "nba_luma": luma,
        "errors": errors,
    }
    path = base / "data" / "fuentes-nuevas-sombra.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(snapshot, ensure_ascii=False, indent=2),
                    encoding="utf-8")
    return path, snapshot


def refresh_extra_sources_if_stale(base: Path, *, max_age_hours: float = 20,
                                   transport=None,
                                   now: datetime | None = None
                                   ) -> tuple[Path, dict, bool]:
    """Refresco para escaneos: como mucho ~1 foto/día.

    Si la foto vigente es más joven que ``max_age_hours`` no toca
    la red (protege el límite LUMA sin clave de 25 consultas/día).
    Devuelve (ruta, foto, refrescada).
    """
    base = Path(base)
    now = now or datetime.now(timezone.utc)
    path = base / "data" / "fuentes-nuevas-sombra.json"
    if path.exists():
        try:
            snapshot = json.loads(path.read_text(encoding="utf-8"))
            generated = datetime.fromisoformat(
                str(snapshot.get("generated_at")).replace("Z", "+00:00"))
            if generated.tzinfo is None:
                generated = generated.replace(tzinfo=timezone.utc)
            if (now - generated).total_seconds() <= max_age_hours * 3600:
                return path, snapshot, False
        except (OSError, ValueError):
            pass
    path, snapshot = export_extra_sources(base, transport=transport,
                                          now=now)
    return path, snapshot, True


def format_extra_sources_es(snapshot: dict) -> str:
    lines = ["Fuentes nuevas en sombra (0 €, 0 OddsPapi, no crean alertas):"]
    luma = snapshot.get("nba_luma") or {}
    if luma.get("ok"):
        top = (luma.get("loki_top10") or [{}])[0]
        origin = ("tablero congelado R1, API no respondió"
                  if luma.get("source") == "github_frozen_loki_r1"
                  else "API")
        lines.append(
            f"- LUMA NBA ({origin}): LOKI {luma.get('loki_players')} "
            f"jugadores y ARC {luma.get('arc_players')} (pts/100); "
            f"líder LOKI {top.get('name')} {top.get('net')}. "
            f"Crédito: {LUMA_ATTRIBUTION}.")
    else:
        lines.append(f"- LUMA NBA no disponible: {luma.get('error')}")
    beyond = snapshot.get("football_beyondelo") or {}
    if beyond.get("ok"):
        total = sum(v.get("clubs_listed", 0)
                    for v in (beyond.get("leagues") or {}).values())
        lines.append(
            f"- beyondELO fútbol: {total} clubes de las cinco ligas "
            f"(foto {beyond.get('as_of')}). {BEYONDELO_ATTRIBUTION}.")
    else:
        lines.append(
            "- beyondELO fútbol preparada sin clave: sin petición "
            "hasta crear la cuenta gratuita y guardar la clave por "
            "la vía segura.")
    if snapshot.get("errors"):
        lines.append(f"- Avisos: {snapshot['errors']}")
    return "\n".join(lines)


def main() -> int:
    base = Path(__file__).resolve().parent.parent
    path, snapshot = export_extra_sources(base)
    print(format_extra_sources_es(snapshot))
    print(f"JSON: {path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
