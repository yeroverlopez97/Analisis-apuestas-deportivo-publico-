"""Contexto gratuito adicional, en sombra y sin crear alertas.

Fuentes integradas a coste cero y sin cuenta nueva:
- ESPN summary (ya usado por el bot): sede/ciudad, alineación y
  formación cuando ESPN la publica, estadísticas de equipo del
  partido o medias previas, lesiones NBA y árbitros NBA cuando
  aparecen. Es API pública no oficial, sin SLA.
- Open-Meteo: previsión meteorológica para fútbol. Uso no comercial
  gratuito, datos CC BY 4.0 y atribución obligatoria.
- OpenLigaDB: contraste Bundesliga (ODbL, comunitario).
- OpenFootball/football.json: contraste de calendario/resultados de
  las cinco ligas (CC0, comunitario).
- Hoops Menu: viaje/fatiga NBA (CC BY 4.0, sin clave).
- Hoops Nightly: analítica derivada NBA —defensa por posición y
  minutos de rotación perdidos por bajas— (CC BY 4.0, sin clave;
  estimaciones, no estadística oficial).

Regla de precisión: todo esto es contexto y auditoría. No crea ni
promueve alertas, no sustituye Winamax ES y no baja la doble
confirmación. Si una fuente falla, se registra el fallo y el resto
del bot sigue igual.
"""
from __future__ import annotations

import hashlib
import json
import time
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

from bot.espn_football import LEAGUES as FOOTBALL_LEAGUES
from bot.espn_football import EspnFootballClient
from bot.espn_nba import EspnNbaClient
from bot.daily_cache import archive_snapshot

OPENFOOTBALL_FILES = {
    "laliga": "es.1",
    "premier_league": "en.1",
    "bundesliga": "de.1",
    "serie_a": "it.1",
    "ligue_1": "fr.1",
}
COMPETITION_COUNTRY_CODES = {
    "laliga": "ES", "premier_league": "GB", "bundesliga": "DE",
    "serie_a": "IT", "ligue_1": "FR",
}
NBA_CODE_ALIASES = {
    "NY": "NYK", "NO": "NOP", "WSH": "WAS", "GS": "GSW",
    "SA": "SAS", "UTAH": "UTA", "PHO": "PHX",
}
COMPETITION_LABELS = {
    "laliga": "LaLiga",
    "premier_league": "Premier League",
    "bundesliga": "Bundesliga",
    "serie_a": "Serie A",
    "ligue_1": "Ligue 1",
    "champions_league": "Champions League",
    "europa_league": "Europa League",
    "conference_league": "Conference League",
    "nba": "NBA",
}
SOURCE_REGISTRY = [
    {
        "id": "pitchapi",
        "name": "PitchAPI",
        "status": "integrada_sombra",
        "cost": "0 €, clave gratuita vía segura (15.000 peticiones/día)",
        "contribution": (
            "Fútbol cinco ligas y UEFA: xG/xGOT tiro a tiro y xG reciente "
            "por equipo, alineación prevista/confirmada cuando se "
            "publica, árbitro y estadio cuando constan."
        ),
        "limit": "Servicio nuevo sin SLA; no es feed licenciado para apuestas. Solo sombra 2-4 semanas contra ESPN.",
        "reliability": "Media; contexto y contraste, nunca crea alertas.",
    },
    {
        "id": "espn_summary",
        "name": "ESPN summary",
        "status": "integrada_contexto",
        "cost": "0 €, sin clave",
        "contribution": (
            "Sede/ciudad; alineación y formación de fútbol cuando "
            "ESPN la publica cerca del inicio; tiros, tiros a puerta, "
            "córners, faltas y posesión tras el partido; medias de "
            "equipo y lesiones NBA antes; árbitros NBA cuando ESPN "
            "los publica (verificado sobre todo tras el partido)."
        ),
        "limit": "API pública no oficial, sin SLA; puede cambiar o bloquear.",
        "reliability": "Media-alta para contexto; nunca única confirmación.",
    },
    {
        "id": "open_meteo",
        "name": "Open-Meteo",
        "status": "integrada_contexto",
        "cost": "0 €, sin clave para uso no comercial",
        "contribution": (
            "Temperatura, probabilidad y cantidad de lluvia, viento "
            "y rachas a la hora del partido de fútbol."
        ),
        "limit": (
            "Gratis no comercial con límites publicados; datos "
            "CC BY 4.0, atribución obligatoria."
        ),
        "reliability": "Alta como previsión; contexto, no señal de apuesta.",
        "attribution": "Weather data by Open-Meteo.com (CC BY 4.0)",
    },
    {
        "id": "openligadb",
        "name": "OpenLigaDB",
        "status": "integrada_contraste",
        "cost": "0 €, sin clave para leer",
        "contribution": (
            "Contraste Bundesliga: calendario/resultados, tabla y "
            "goleadores."
        ),
        "limit": "Datos comunitarios ODbL; sin SLA.",
        "reliability": "Media; contraste, no fuente principal.",
        "attribution": "OpenLigaDB (ODbL)",
    },
    {
        "id": "hoops_menu",
        "name": "Hoops Menu Travel API",
        "status": "integrada_contexto",
        "cost": "0 €, sin clave",
        "contribution": (
            "NBA: millas, back-to-backs, 3-en-4, 4-en-6, 5-en-7, "
            "husos, desventaja de descanso e índice de dificultad "
            "del calendario por equipo."
        ),
        "limit": "CC BY 4.0 con atribución; distancia entre pabellones.",
        "reliability": "Media-alta para fatiga/calendario; contexto.",
        "attribution": "Hoops Menu (CC BY 4.0), hoopsmenu.com",
    },
    {
        "id": "hoops_nightly",
        "name": "Hoops Nightly Open Data",
        "status": "integrada_contexto",
        "cost": "0 €, sin clave",
        "contribution": (
            "NBA: defensa contra base/escolta-alero/pívot (G/F/C) "
            "temporada y últimos 5, y minutos de rotación perdidos "
            "por bajas."
        ),
        "limit": (
            "Analítica derivada CC BY 4.0 con atribución; no cubre "
            "datos subyacentes de terceros ni es oficial."
        ),
        "reliability": "Media; estimaciones útiles en sombra.",
        "attribution": "Hoops Nightly (CC BY 4.0), hoopsnightly.com",
    },
    {
        "id": "openfootball",
        "name": "OpenFootball / football.json",
        "status": "integrada_contraste",
        "cost": "0 €, sin clave",
        "contribution": (
            "Contraste CC0 de calendario y resultados de las cinco "
            "ligas."
        ),
        "limit": "Comunitario; puede actualizar con retraso.",
        "reliability": "Media; contraste y respaldo, no fuente principal.",
        "attribution": "OpenFootball (CC0)",
    },
]

_HEADERS = {
    "User-Agent": "Mozilla/5.0 (compatible; QuilloAlertas/1.0)",
    "Accept": "application/json",
}


class FreeSourceError(RuntimeError):
    """Fallo controlado de una fuente gratuita de contexto."""


def _default_transport(url: str, headers: dict, timeout: float):
    request = urllib.request.Request(url, headers=headers)
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return response.status, response.read()
    except urllib.error.HTTPError as exc:
        return exc.code, b""


def _num(value):
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _parse_dt(value):
    if not value:
        return None
    try:
        dt = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return None
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def normalize_name(value: str | None) -> str:
    text = unicodedata.normalize("NFKD", value or "")
    text = "".join(ch for ch in text if not unicodedata.combining(ch))
    return " ".join(
        "".join(ch.lower() if ch.isalnum() else " " for ch in text).split())


class CachedJsonClient:
    """JSON con caché TTL; transport inyectable para tests sin red."""

    def __init__(self, cache_dir: str | Path, *, timeout: float = 15.0,
                 transport=None, now=None):
        self.cache_dir = Path(cache_dir)
        self.timeout = timeout
        self.transport = transport or _default_transport
        self.now = now  # callable -> epoch, solo para tests

    def _epoch(self) -> float:
        return float(self.now() if self.now else time.time())

    def get_json(self, url: str, *, ttl_seconds: float):
        key = hashlib.sha256(url.encode()).hexdigest()[:24]
        path = self.cache_dir / f"{key}.json"
        if path.exists():
            try:
                cached = json.loads(path.read_text(encoding="utf-8"))
                if self._epoch() - float(cached["fetched_at"]) <= ttl_seconds:
                    return cached["payload"]
            except (OSError, ValueError, KeyError, TypeError):
                pass
        try:
            status, body = self.transport(url, _HEADERS, self.timeout)
        except Exception as exc:
            raise FreeSourceError(
                f"{urllib.parse.urlparse(url).netloc} no respondió "
                f"({type(exc).__name__})") from exc
        if status != 200:
            raise FreeSourceError(
                f"{urllib.parse.urlparse(url).netloc} devolvió HTTP "
                f"{status}; no insistir en bucle")
        try:
            payload = json.loads(body.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise FreeSourceError(
                f"{urllib.parse.urlparse(url).netloc} no devolvió JSON"
            ) from exc
        try:
            self.cache_dir.mkdir(parents=True, exist_ok=True)
            path.write_text(json.dumps(
                {"fetched_at": self._epoch(), "url": url,
                 "payload": payload}), encoding="utf-8")
        except OSError:
            pass
        return payload


def parse_espn_summary(payload: dict, *, sport: str) -> dict:
    """Extrae solo contexto útil; ignora cuotas/pickcenter de ESPN."""
    game_info = payload.get("gameInfo") or {}
    venue = game_info.get("venue") or {}
    address = venue.get("address") or {}
    officials = []
    for official in game_info.get("officials") or []:
        if not isinstance(official, dict):
            continue
        name = official.get("fullName") or official.get("displayName")
        if name:
            officials.append({
                "name": name,
                "role": ((official.get("position") or {}).get("displayName")
                         or (official.get("position") or {}).get("name")),
            })

    lineups = []
    for roster in payload.get("rosters") or []:
        if not isinstance(roster, dict):
            continue
        players = []
        for item in roster.get("roster") or []:
            if not isinstance(item, dict):
                continue
            athlete = item.get("athlete") or {}
            position = item.get("position") or {}
            if athlete.get("displayName"):
                players.append({
                    "player": athlete.get("displayName"),
                    "starter": bool(item.get("starter")),
                    "position": (position.get("abbreviation")
                                 or position.get("displayName")),
                })
        lineups.append({
            "side": roster.get("homeAway"),
            "team": (roster.get("team") or {}).get("displayName"),
            "formation": roster.get("formation"),
            "players": players,
            "starters": [p["player"] for p in players if p["starter"]],
            "published": bool(players),
        })

    team_stats = []
    for team in (payload.get("boxscore") or {}).get("teams") or []:
        if not isinstance(team, dict):
            continue
        stats = {}
        for stat in team.get("statistics") or []:
            if isinstance(stat, dict) and stat.get("name"):
                stats[stat["name"]] = stat.get("displayValue")
        team_stats.append({
            "team": (team.get("team") or {}).get("displayName"),
            "home_away": team.get("homeAway"),
            "statistics": stats,
        })

    injuries = []
    for team in payload.get("injuries") or []:
        if not isinstance(team, dict):
            continue
        team_name = (team.get("team") or {}).get("displayName")
        for injury in team.get("injuries") or []:
            if not isinstance(injury, dict):
                continue
            athlete = injury.get("athlete") or {}
            details = injury.get("details") or {}
            injuries.append({
                "team": team_name,
                "player": athlete.get("displayName"),
                "status": injury.get("status"),
                "detail": details.get("type") or injury.get("shortComment"),
                "return_date": details.get("returnDate"),
            })

    header = payload.get("header") or {}
    competitions = header.get("competitions") or [{}]
    competition = competitions[0] if isinstance(competitions[0], dict) else {}
    status = ((competition.get("status") or {}).get("type") or {})
    return {
        "sport": sport,
        "state": status.get("state"),
        "venue": venue.get("fullName") or venue.get("shortName"),
        "city": address.get("city"),
        "country": address.get("country"),
        "attendance": game_info.get("attendance"),
        "officials": officials,
        "lineups": lineups,
        "lineups_published": any(x["published"] for x in lineups),
        "team_statistics": team_stats,
        "injuries": injuries,
        "source": "ESPN summary (API pública no oficial)",
    }


class FreeContextService:
    def __init__(self, base: Path, *, transport=None, now=None):
        self.base = Path(base)
        self.http = CachedJsonClient(
            self.base / "data" / "cache" / "free-sources",
            transport=transport, now=now)
        self.football = EspnFootballClient(
            cache_dir=self.base / "data" / "cache" / "espn-football",
            transport=transport)
        self.nba = EspnNbaClient(
            cache_dir=self.base / "data" / "cache" / "espn-nba",
            transport=transport)

    # -- ESPN summary -----------------------------------------------------
    def football_summary(self, competition_id: str, event_id: str) -> dict:
        slug = FOOTBALL_LEAGUES[competition_id]
        url = (f"https://site.api.espn.com/apis/site/v2/sports/soccer/"
               f"{slug}/summary?event={urllib.parse.quote(str(event_id))}")
        return parse_espn_summary(
            self.http.get_json(url, ttl_seconds=3 * 3600), sport="football")

    def nba_summary(self, event_id: str) -> dict:
        url = ("https://site.api.espn.com/apis/site/v2/sports/basketball/"
               f"nba/summary?event={urllib.parse.quote(str(event_id))}")
        return parse_espn_summary(
            self.http.get_json(url, ttl_seconds=3 * 3600), sport="nba")

    # -- Open-Meteo ---------------------------------------------------------
    def weather_for_city(self, city: str, country: str | None,
                         start_utc: str,
                         country_code: str | None = None) -> dict | None:
        start = _parse_dt(start_utc)
        if not city or start is None:
            return None
        query = urllib.parse.urlencode({
            "name": city, "count": 5, "language": "es", "format": "json"})
        geo = self.http.get_json(
            f"https://geocoding-api.open-meteo.com/v1/search?{query}",
            ttl_seconds=30 * 86400)
        results = geo.get("results") or [] if isinstance(geo, dict) else []
        if not results:
            return None
        wanted = normalize_name(country)
        place = next(
            (r for r in results
             if country_code and r.get("country_code") == country_code),
            None)
        if place is None:
            place = next(
                (r for r in results
                 if wanted and normalize_name(r.get("country")) == wanted),
                results[0])
        days = max(1, min(16, (start.date() - datetime.now(
            timezone.utc).date()).days + 2))
        query = urllib.parse.urlencode({
            "latitude": place["latitude"],
            "longitude": place["longitude"],
            "hourly": ("temperature_2m,precipitation_probability,"
                       "precipitation,wind_speed_10m,wind_gusts_10m"),
            "forecast_days": days,
            "timezone": "UTC",
        })
        forecast = self.http.get_json(
            f"https://api.open-meteo.com/v1/forecast?{query}",
            ttl_seconds=3 * 3600)
        hourly = forecast.get("hourly") or {}
        times = hourly.get("time") or []
        if not times:
            return None
        target = start.replace(minute=0, second=0, microsecond=0)
        index = min(
            range(len(times)),
            key=lambda i: abs((_parse_dt(times[i]) or target) - target))

        def at(name):
            values = hourly.get(name) or []
            return values[index] if index < len(values) else None

        return {
            "city": place.get("name") or city,
            "country": place.get("country") or country,
            "forecast_hour_utc": times[index],
            "temperature_c": at("temperature_2m"),
            "precipitation_probability_pct": at("precipitation_probability"),
            "precipitation_mm": at("precipitation"),
            "wind_kmh": at("wind_speed_10m"),
            "wind_gusts_kmh": at("wind_gusts_10m"),
            "source": "Open-Meteo",
            "attribution": "Weather data by Open-Meteo.com (CC BY 4.0)",
        }

    # -- Hoops Menu / Hoops Nightly (NBA, CC BY 4.0) ------------------------
    def hoops_menu_travel(self) -> dict:
        payload = self.http.get_json(
            "https://hoopsmenu.com/data/travel/nba", ttl_seconds=12 * 3600)
        teams = {}
        for team in payload.get("teams") or []:
            code = team.get("tricode")
            if not code:
                continue
            teams[code] = {
                "team": team.get("name"),
                "miles": team.get("miles"),
                "back_to_backs": team.get("backToBacks"),
                "three_in_fours": team.get("threeInFours"),
                "four_in_sixes": team.get("fourInSixes"),
                "five_in_sevens": team.get("fiveInSevens"),
                "time_zone_crossings": team.get("timeZoneCrossings"),
                "rest_disadvantage_games": team.get("restDisadvantageGames"),
                "difficulty_index": team.get("difficultyIndex"),
                "difficulty_rank": team.get("difficultyRank"),
            }
        return {
            "ok": bool(teams), "season": payload.get("season"),
            "generated_at": payload.get("generatedAt"),
            "source_updated_at": payload.get("sourceUpdatedAt"),
            "teams": teams,
            "attribution": "Hoops Menu (CC BY 4.0), hoopsmenu.com",
        }

    def hoops_nightly_context(self) -> dict:
        defense = self.http.get_json(
            "https://hoopsnightly.com/api/open?part=defense-vs-position",
            ttl_seconds=12 * 3600)
        injury = self.http.get_json(
            "https://hoopsnightly.com/api/open?part=injury-wave",
            ttl_seconds=3 * 3600)
        defense_teams = {}
        for team in (defense.get("data") or {}).get("teams") or []:
            code = team.get("tricode")
            if code:
                defense_teams[code] = {
                    "team": f"{team.get('city')} {team.get('name')}",
                    "games": team.get("gp"),
                    "allowed": team.get("w"),
                }
        injury_teams = {}
        for team in (injury.get("data") or {}).get("teams") or []:
            code = team.get("tricode")
            cells = team.get("cells") or []
            if code and cells:
                latest = cells[-1] or {}
                injury_teams[code] = {
                    "team": f"{team.get('city')} {team.get('name')}",
                    "rotation_minutes_out": latest.get("minutes"),
                    "players_out": latest.get("players") or [],
                }
        return {
            "ok": bool(defense_teams or injury_teams),
            "defense_data_as_of": defense.get("dataAsOf"),
            "injury_data_as_of": injury.get("dataAsOf"),
            "defense_vs_position": defense_teams,
            "injury_wave": injury_teams,
            "attribution": "Hoops Nightly (CC BY 4.0), hoopsnightly.com",
        }

    # -- Contrastes comunitarios -------------------------------------------
    def openfootball_coverage(self, season_year: int) -> dict:
        season = f"{season_year}-{str(season_year + 1)[-2:]}"
        coverage = {}
        for competition_id, code in OPENFOOTBALL_FILES.items():
            url = ("https://raw.githubusercontent.com/openfootball/"
                   f"football.json/master/{season}/{code}.json")
            try:
                payload = self.http.get_json(url, ttl_seconds=12 * 3600)
                matches = payload.get("matches") or []
                played = sum(
                    1 for m in matches if isinstance(m, dict)
                    and isinstance(m.get("score"), dict)
                    and m["score"].get("ft"))
                coverage[competition_id] = {
                    "matches": len(matches), "played": played,
                    "name": payload.get("name"), "ok": True,
                }
            except Exception as exc:
                coverage[competition_id] = {"ok": False, "error": str(exc)}
        return coverage

    def openligadb_bundesliga(self, season_year: int) -> dict:
        try:
            table = self.http.get_json(
                f"https://api.openligadb.de/getbltable/bl1/{season_year}",
                ttl_seconds=12 * 3600)
            scorers = self.http.get_json(
                "https://api.openligadb.de/getgoalgetters/bl1/"
                f"{season_year}", ttl_seconds=12 * 3600)
            return {
                "ok": True,
                "teams": len(table) if isinstance(table, list) else 0,
                "leader": (table[0].get("teamName")
                           if isinstance(table, list) and table else None),
                "top_scorers": [
                    {"player": row.get("goalGetterName"),
                     "goals": row.get("goalCount")}
                    for row in (scorers[:5] if isinstance(scorers, list)
                                else [])],
                "attribution": "OpenLigaDB (ODbL)",
            }
        except Exception as exc:
            return {"ok": False, "error": str(exc)}

    # -- Foto de contexto ----------------------------------------------------
    def build_context(self, *, hours: float = 36,
                      now: datetime | None = None,
                      max_matches: int = 24) -> dict:
        now = now or datetime.now(timezone.utc)
        until = now + timedelta(hours=hours)
        errors: list[str] = []
        matches: list[dict] = []

        football_matches = []
        for competition_id in FOOTBALL_LEAGUES:
            seen = set()
            for offset in range(0, int(hours // 24) + 2):
                day = (now + timedelta(days=offset)).date()
                try:
                    rows = self.football.scoreboard(competition_id, day)
                except Exception as exc:
                    errors.append(f"ESPN {competition_id}: {exc}")
                    continue
                for row in rows:
                    start = _parse_dt(row.get("start_utc"))
                    if (start is None or not (now - timedelta(hours=6)
                                              <= start <= until)):
                        continue
                    key = str(row.get("event_id"))
                    if key not in seen:
                        seen.add(key)
                        football_matches.append(row)
        football_matches.sort(key=lambda r: r.get("start_utc") or "")

        for row in football_matches[:max_matches]:
            item = {
                "sport": "football",
                "competition_id": row["competition_id"],
                "competition": COMPETITION_LABELS[row["competition_id"]],
                "event_id": row.get("event_id"),
                "event": (f"{row['home'].get('team')} vs "
                          f"{row['away'].get('team')}"),
                "start_utc": row.get("start_utc"),
                "state": row.get("state"),
            }
            try:
                summary = self.football_summary(
                    row["competition_id"], row["event_id"])
                item.update(summary)
                if summary.get("city"):
                    try:
                        item["weather"] = self.weather_for_city(
                            summary["city"], summary.get("country"),
                            row["start_utc"],
                            country_code=COMPETITION_COUNTRY_CODES.get(
                                row["competition_id"]))
                    except Exception as exc:
                        item["weather"] = None
                        errors.append(f"Open-Meteo {item['event']}: {exc}")
            except Exception as exc:
                item["context_error"] = str(exc)
                errors.append(f"ESPN summary {item['event']}: {exc}")
            matches.append(item)

        nba_matches = []
        for offset in range(0, int(hours // 24) + 2):
            day = (now + timedelta(days=offset)).date()
            try:
                rows = self.nba.scoreboard(day)
            except Exception as exc:
                errors.append(f"ESPN NBA: {exc}")
                continue
            for row in rows:
                start = _parse_dt(row.get("start_utc"))
                if start is not None and now - timedelta(hours=6) <= start <= until:
                    nba_matches.append(row)
        unique_nba = {str(r.get("event_id")): r for r in nba_matches}
        try:
            hoops_menu = self.hoops_menu_travel()
        except Exception as exc:
            hoops_menu = {"ok": False, "error": str(exc), "teams": {}}
            errors.append(f"Hoops Menu: {exc}")
        try:
            hoops_nightly = self.hoops_nightly_context()
        except Exception as exc:
            hoops_nightly = {"ok": False, "error": str(exc)}
            errors.append(f"Hoops Nightly: {exc}")
        for row in sorted(unique_nba.values(),
                          key=lambda r: r.get("start_utc") or "")[:max_matches]:
            item = {
                "sport": "nba",
                "competition_id": "nba",
                "competition": "NBA",
                "event_id": row.get("event_id"),
                "event": (f"{row['away'].get('team_name')} @ "
                          f"{row['home'].get('team_name')}"),
                "start_utc": row.get("start_utc"),
                "state": row.get("state"),
                "away_code": NBA_CODE_ALIASES.get(
                    row["away"].get("team"), row["away"].get("team")),
                "home_code": NBA_CODE_ALIASES.get(
                    row["home"].get("team"), row["home"].get("team")),
            }
            item["travel_fatigue"] = {
                side: (hoops_menu.get("teams") or {}).get(code)
                for side, code in (("away", item["away_code"]),
                                   ("home", item["home_code"]))}
            item["defense_vs_position"] = {
                side: (hoops_nightly.get("defense_vs_position") or {}).get(code)
                for side, code in (("away", item["away_code"]),
                                   ("home", item["home_code"]))}
            item["injury_wave"] = {
                side: (hoops_nightly.get("injury_wave") or {}).get(code)
                for side, code in (("away", item["away_code"]),
                                   ("home", item["home_code"]))}
            try:
                item.update(self.nba_summary(row["event_id"]))
            except Exception as exc:
                item["context_error"] = str(exc)
                errors.append(f"ESPN summary NBA {item['event']}: {exc}")
            matches.append(item)

        season_year = now.year if now.month >= 7 else now.year - 1
        return {
            "generated_at": now.isoformat(),
            "window_hours": hours,
            "purpose": (
                "Contexto y contraste en sombra. No crea alertas ni "
                "sustituye Winamax ES ni la doble confirmación."),
            "sources": SOURCE_REGISTRY,
            "matches": matches,
            "coverage": {
                "football_matches": sum(
                    1 for m in matches if m["sport"] == "football"),
                "nba_matches": sum(1 for m in matches if m["sport"] == "nba"),
                "football_lineups_published": sum(
                    1 for m in matches
                    if m["sport"] == "football" and m.get("lineups_published")),
                "football_weather": sum(
                    1 for m in matches if m.get("weather")),
                "nba_officials_published": sum(
                    1 for m in matches
                    if m["sport"] == "nba" and m.get("officials")),
                "nba_injuries_listed": sum(
                    len(m.get("injuries") or []) for m in matches
                    if m["sport"] == "nba"),
                "nba_travel_context": sum(
                    1 for m in matches if m["sport"] == "nba"
                    and any((m.get("travel_fatigue") or {}).values())),
                "nba_defense_context": sum(
                    1 for m in matches if m["sport"] == "nba"
                    and any((m.get("defense_vs_position") or {}).values())),
            },
            "hoops_menu": {k: v for k, v in hoops_menu.items()
                           if k != "teams"},
            "hoops_nightly": {k: v for k, v in hoops_nightly.items()
                              if k not in ("defense_vs_position",
                                           "injury_wave")},
            "openfootball": self.openfootball_coverage(season_year),
            "openligadb_bundesliga": self.openligadb_bundesliga(season_year),
            "errors": errors,
        }


def export_free_context(base: Path, *, hours: float = 36,
                        now: datetime | None = None,
                        transport=None) -> tuple[Path, dict]:
    service = FreeContextService(base, transport=transport)
    context = service.build_context(hours=hours, now=now)
    path = Path(base) / "data" / "contexto-fuentes.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(context, ensure_ascii=False, indent=2)
    path.write_text(text, encoding="utf-8")
    archive_snapshot(base, "contexto-fuentes", text,
                     str(context.get("generated_at") or ""))
    return path, context


def format_free_context_es(context: dict) -> str:
    cov = context.get("coverage") or {}
    lines = [
        "Fuentes gratuitas de contexto (sombra, no crean alertas):",
        f"- Partidos con contexto: {cov.get('football_matches', 0)} de "
        f"fútbol y {cov.get('nba_matches', 0)} NBA.",
        f"- Alineaciones de fútbol ya publicadas por ESPN: "
        f"{cov.get('football_lineups_published', 0)}; clima Open-Meteo: "
        f"{cov.get('football_weather', 0)}.",
        f"- NBA: árbitros publicados en "
        f"{cov.get('nba_officials_published', 0)} partidos; "
        f"{cov.get('nba_injuries_listed', 0)} lesiones listadas.",
        f"- NBA fatiga/viaje Hoops Menu en "
        f"{cov.get('nba_travel_context', 0)} partidos; defensa por "
        f"posición Hoops Nightly en {cov.get('nba_defense_context', 0)} "
        "(CC BY 4.0).",
        "- Contraste: OpenFootball (cinco ligas, CC0) y OpenLigaDB "
        "(Bundesliga, ODbL).",
        "- Regla intacta: Winamax ES es la única cuota apostable y la "
        "alerta sigue exigiendo doble confirmación.",
    ]
    if context.get("errors"):
        lines.append(
            f"Avisos de fuente: {len(context['errors'])} fallo(s) "
            "controlado(s); el resto sigue.")
    return "\n".join(lines)
