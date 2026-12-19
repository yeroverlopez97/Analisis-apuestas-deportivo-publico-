"""ESPN como fuente de respaldo NBA (sin clave).

Motivo: verificado el 2026-12-13 que la NBA oficial devuelve HTTP 403
(CDN) y timeout (Stats) desde este entorno. ESPN respondió OK sin clave
en marcador, clasificación, lesiones, estadísticas de equipo y medias
de jugadores, así que actúa de respaldo automático cuando la oficial
falla (ver NbaWithEspnFallback).

OJO: es la API pública NO oficial de ESPN (la que usa su web): sin SLA,
sin clave ni registro, puede cambiar o bloquear sin aviso y rigen los
términos de ESPN. Datos lentos (clasificación, lesiones, medias) se
cachean a diario; el marcador no, para que el directo sea fresco.
Todo fallo se convierte en EspnNbaError con mensaje claro.
"""
from __future__ import annotations

import hashlib
import json
import urllib.error
import urllib.parse
import urllib.request
from datetime import date
from pathlib import Path

from bot.nba_official import NbaOfficialError
from bot.daily_cache import prune_daily_cache

SITE_BASE = "https://site.api.espn.com/apis/site/v2/sports/basketball/nba"
STANDINGS_URL = "https://site.api.espn.com/apis/v2/sports/basketball/nba/standings"
BY_ATHLETE_URL = (
    "https://site.web.api.espn.com/apis/common/v3/sports/basketball/nba"
    "/statistics/byathlete"
)
GAMELOG_URL = (
    "https://site.web.api.espn.com/apis/common/v3/sports/basketball/nba"
    "/athletes/{athlete_id}/gamelog"
)

_HEADERS = {
    "User-Agent": "Mozilla/5.0 (compatible; QuilloAlertas/1.0)",
    "Accept": "application/json",
}


class EspnNbaError(RuntimeError):
    """Fallo controlado al consultar ESPN."""


def _default_transport(url: str, headers: dict, timeout: float) -> tuple[int, bytes]:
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


class EspnNbaClient:
    """Cliente stdlib; `transport` inyectable para tests sin red."""

    def __init__(
        self,
        *,
        cache_dir: str | Path | None = None,
        timeout: float = 15.0,
        transport=None,
        today: date | None = None,
    ) -> None:
        self.cache_dir = Path(cache_dir) if cache_dir else (
            Path(__file__).resolve().parent.parent / "data" / "cache" / "espn-nba"
        )
        self.timeout = timeout
        self.transport = transport or _default_transport
        self.today = today

    # -- transporte / caché -------------------------------------------------
    def _fetch_json(self, url: str) -> dict:
        try:
            status, body = self.transport(url, _HEADERS, self.timeout)
        except Exception as exc:  # timeout, DNS, conexión...
            raise EspnNbaError(
                f"ESPN no respondió ({type(exc).__name__}): {exc}"
            ) from exc
        if status != 200:
            raise EspnNbaError(
                f"ESPN devolvió HTTP {status} para {urllib.parse.urlparse(url).path}. "
                "Puede haber cambiado el endpoint; no insistir en bucle."
            )
        try:
            payload = json.loads(body.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise EspnNbaError("ESPN devolvió algo que no es JSON válido.") from exc
        if not isinstance(payload, dict):
            raise EspnNbaError("ESPN devolvió JSON inesperado (no es un objeto).")
        return payload

    def _cached_json(self, url: str) -> dict:
        """Caché diaria para datos lentos: una descarga por URL y día."""
        day = (self.today or date.today()).isoformat()
        key = hashlib.sha256(url.encode()).hexdigest()[:24]
        path = self.cache_dir / f"{day}-{key}.json"
        if path.exists():
            try:
                return json.loads(path.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError):
                pass  # caché corrupta: se vuelve a descargar
        payload = self._fetch_json(url)
        try:
            self.cache_dir.mkdir(parents=True, exist_ok=True)
            path.write_text(json.dumps(payload), encoding="utf-8")
            prune_daily_cache(self.cache_dir, date.fromisoformat(day))
        except OSError:
            pass  # sin caché se sigue funcionando
        return payload

    # -- marcador / calendario ----------------------------------------------
    def scoreboard(self, on_date: date | None = None) -> list[dict]:
        """Partidos NBA de una fecha (hoy por defecto).

        El marcador de hoy va sin caché (directo fresco); una fecha
        pasada va con caché diaria, porque solo se usa para cerrar
        evaluaciones ya jugadas. Cada partido trae `state`
        (pre/in/post), `status_name` y nombre completo de equipo,
        además del resumen histórico de `todays_scoreboard`.
        """
        url = f"{SITE_BASE}/scoreboard"
        if on_date is None:
            payload = self._fetch_json(url)
        else:
            payload = self._cached_json(
                f"{url}?dates={on_date.strftime('%Y%m%d')}")
        events = payload.get("events")
        if not isinstance(events, list):
            raise EspnNbaError("Marcador ESPN sin lista de partidos (formato inesperado).")
        games = []
        for event in events:
            if not isinstance(event, dict):
                continue
            competitions = event.get("competitions") or [{}]
            competition = competitions[0] if isinstance(competitions[0], dict) else {}
            sides = {}
            for competitor in competition.get("competitors") or []:
                if not isinstance(competitor, dict):
                    continue
                team = competitor.get("team") or {}
                record = ((competitor.get("records") or [{}])[0] or {}).get("summary")
                wins = losses = None
                if isinstance(record, str) and "-" in record:
                    w, _, rest = record.partition("-")
                    wins, losses = _num(w), _num(rest.split("-")[0])
                    wins = int(wins) if wins is not None else None
                    losses = int(losses) if losses is not None else None
                sides[competitor.get("homeAway")] = {
                    "team": team.get("abbreviation") or team.get("displayName"),
                    "team_name": team.get("displayName"),
                    "team_id": team.get("id"),
                    "score": _num(competitor.get("score")),
                    "wins": wins,
                    "losses": losses,
                }
                if sides[competitor.get("homeAway")]["score"] is not None:
                    sides[competitor.get("homeAway")]["score"] = int(
                        sides[competitor.get("homeAway")]["score"])
            status = (event.get("status") or {}).get("type") or {}
            state = status.get("state")  # pre | in | post
            games.append({
                "game_id": event.get("id"),
                "event_id": event.get("id"),
                "state": state,
                "status_name": status.get("name"),
                "status": status.get("shortDetail") or status.get("description"),
                "status_code": {"pre": 1, "in": 2, "post": 3}.get(state),
                "start_utc": event.get("date"),
                "period": (event.get("status") or {}).get("period"),
                "clock": (event.get("status") or {}).get("displayClock"),
                "home": sides.get("home") or {"team": None, "score": None,
                                              "wins": None, "losses": None},
                "away": sides.get("away") or {"team": None, "score": None,
                                              "wins": None, "losses": None},
            })
        return games

    def todays_scoreboard(self) -> list[dict]:
        """Partidos de hoy en el mismo formato resumen que la NBA oficial."""
        return self.scoreboard()

    # -- clasificación (caché diaria) ----------------------------------------
    def standings(self) -> list[dict]:
        payload = self._cached_json(STANDINGS_URL)
        rows = []
        for conference in payload.get("children") or []:
            if not isinstance(conference, dict):
                continue
            entries = (conference.get("standings") or {}).get("entries") or []
            for entry in entries:
                if not isinstance(entry, dict):
                    continue
                stats = {}
                for s in entry.get("stats") or []:
                    if isinstance(s, dict) and s.get("name"):
                        value = s.get("value")
                        if isinstance(value, float) and value.is_integer():
                            value = int(value)
                        stats[s["name"]] = value
                team = entry.get("team") or {}
                rows.append({
                    "conference": conference.get("name"),
                    "team": team.get("abbreviation") or team.get("displayName"),
                    "team_name": team.get("displayName"),
                    "wins": stats.get("wins"),
                    "losses": stats.get("losses"),
                    "win_pct": stats.get("winPercent"),
                    "games_behind": stats.get("gamesBehind"),
                    "streak": stats.get("streak"),
                })
        if not rows:
            raise EspnNbaError("Clasificación ESPN vacía (formato inesperado).")
        return rows

    # -- lesiones (caché diaria) ---------------------------------------------
    def injuries(self) -> list[dict]:
        """Parte de lesiones por equipo/jugador según ESPN."""
        payload = self._cached_json(f"{SITE_BASE}/injuries")
        teams = payload.get("injuries")
        if not isinstance(teams, list):
            raise EspnNbaError("Lesiones ESPN en formato inesperado.")
        rows = []
        for team in teams:
            if not isinstance(team, dict):
                continue
            for injury in team.get("injuries") or []:
                if not isinstance(injury, dict):
                    continue
                athlete = injury.get("athlete") or {}
                details = injury.get("details") or {}
                rows.append({
                    "team": team.get("displayName"),
                    "player": athlete.get("displayName"),
                    "status": injury.get("status"),
                    "detail": details.get("type") or injury.get("shortComment"),
                    "return_date": details.get("returnDate"),
                    "date": injury.get("date"),
                })
        return rows

    # -- estadísticas de equipo (caché diaria, por equipo) -------------------
    def team_statistics(self, team_id: str | int) -> dict:
        """Medias básicas de un equipo (no ritmo/ratings: eso era NBA Stats)."""
        payload = self._cached_json(f"{SITE_BASE}/teams/{team_id}/statistics")
        categories = ((payload.get("results") or {}).get("stats") or {}).get(
            "categories") or []
        stats: dict[str, float | None] = {}
        for category in categories:
            if not isinstance(category, dict):
                continue
            for stat in category.get("stats") or []:
                if isinstance(stat, dict) and stat.get("name"):
                    stats[stat["name"]] = _num(stat.get("value"))
        if not stats:
            raise EspnNbaError("Estadísticas de equipo ESPN vacías (formato inesperado).")
        team = payload.get("team") or {}
        return {
            "team": team.get("abbreviation") or team.get("displayName"),
            "team_id": team.get("id") or str(team_id),
            "points_per_game": stats.get("avgPoints"),
            "rebounds_per_game": stats.get("avgRebounds"),
            "assists_per_game": stats.get("avgAssists"),
            "points_allowed_per_game": stats.get("avgPointsAgainst"),
            "raw": stats,
        }

    # -- medias de jugadores (caché diaria, una llamada) ---------------------
    def player_per_game_stats(self, limit: int = 100,
                              qualified: bool = True) -> list[dict]:
        """Medias por partido: minutos, puntos, rebotes, asistencias, triples.

        Ordenado por puntos. qualified=False incluye rotación baja y
        retornados (para casar líneas de props); es la foto de
        temporada, no últimos N partidos.
        """
        query = urllib.parse.urlencode({
            "region": "us", "lang": "en", "contentorigin": "espn",
            "isqualified": "true" if qualified else "false",
            "limit": limit,
            "sort": "offensive.avgPoints:desc",
        })
        payload = self._cached_json(f"{BY_ATHLETE_URL}?{query}")
        athletes = payload.get("athletes")
        if not isinstance(athletes, list):
            raise EspnNbaError("Medias de jugadores ESPN en formato inesperado.")
        # Definiciones: nombre de categoría -> lista ordenada de estadísticas.
        definitions = {}
        for category in payload.get("categories") or []:
            if isinstance(category, dict) and category.get("name"):
                definitions[category["name"]] = category.get("names") or []

        aliases = {
            "minutes": ("avgMinutes",),
            "points": ("avgPoints",),
            "rebounds": ("avgRebounds",),
            "assists": ("avgAssists",),
            "threes": ("avgThreePointFieldGoalsMade", "avg3PointFieldGoalsMade",
                       "threePointFieldGoalsMadePerGame"),
            "games": ("gamesPlayed",),
        }
        rows = []
        for entry in athletes:
            if not isinstance(entry, dict):
                continue
            flat: dict[str, float | None] = {}
            for category in entry.get("categories") or []:
                if not isinstance(category, dict):
                    continue
                names = definitions.get(category.get("name")) or []
                totals = category.get("totals") or category.get("values") or []
                for name, value in zip(names, totals):
                    flat[name] = _num(value)
                # Algunas respuestas traen dicts {name, value} en vez de totales.
                for stat in category.get("stats") or []:
                    if isinstance(stat, dict) and stat.get("name"):
                        flat[stat["name"]] = _num(stat.get("value"))
            athlete = entry.get("athlete") or {}
            row = {
                "player": athlete.get("displayName"),
                "player_id": athlete.get("id"),
                "team": athlete.get("teamShortName") or athlete.get("teamName"),
                "position": (athlete.get("position") or {}).get(
                    "abbreviation") if isinstance(
                        athlete.get("position"), dict)
                else athlete.get("position"),
            }
            for field, names in aliases.items():
                row[field] = next((flat[n] for n in names if flat.get(n) is not None),
                                  None)
            rows.append(row)
        return rows

    def player_gamelog(self, athlete_id: str | int) -> list[dict]:
        """Partidos de temporada regular del jugador, cronológicos.

        Endpoint público sin clave verificado el 2026-12-13 (Doncic,
        id 3945274: 21 partidos). Caché diaria por jugador: el
        hit-rate de una jornada no necesita más de una descarga.
        Cada fila trae minutos y las estadísticas del proyecto
        (puntos, rebotes, asistencias, triples y PRA); ver
        bot/hit_rate.py.
        """
        from bot.hit_rate import parse_gamelog

        payload = self._cached_json(
            GAMELOG_URL.format(athlete_id=athlete_id))
        games = parse_gamelog(payload)
        if not games:
            raise EspnNbaError(
                f"Gamelog ESPN sin partidos para el jugador {athlete_id}.")
        return games


class NbaWithEspnFallback:
    """NBA oficial primero; si falla (403/timeout), ESPN. Devuelve la fuente.

    Cada método devuelve (fuente, datos) con fuente "NBA oficial" o
    "ESPN (respaldo)" para que la salida deje registrado quién respondió.
    Si ambas fallan, el error nombra a las dos.
    """

    def __init__(self, official, espn: EspnNbaClient) -> None:
        self.official = official
        self.espn = espn

    def _fallback(self, official_call, espn_call, what: str):
        try:
            return "NBA oficial", official_call()
        except NbaOfficialError as official_exc:
            try:
                return "ESPN (respaldo)", espn_call()
            except EspnNbaError as espn_exc:
                raise EspnNbaError(
                    f"Sin {what}: la NBA oficial falló ({official_exc}) "
                    f"y ESPN también ({espn_exc})"
                ) from espn_exc

    def todays_scoreboard(self):
        return self._fallback(
            self.official.todays_scoreboard, self.espn.todays_scoreboard,
            "marcador NBA")

    def player_per_game_stats(self):
        return self._fallback(
            self.official.player_per_game_stats, self.espn.player_per_game_stats,
            "medias de jugadores NBA")

    def standings(self):
        # La oficial no expone clasificación en este cliente: ESPN directo.
        return "ESPN (respaldo)", self.espn.standings()

    def injuries(self):
        # La oficial solo da el PDF; la lista usable hoy es la de ESPN.
        return "ESPN (respaldo)", self.espn.injuries()

    def injury_report(self):
        """URL del PDF oficial; si la oficial falla, lista ESPN de lesiones."""
        return self._fallback(
            self.official.latest_injury_report_url, self.espn.injuries,
            "informe de lesiones NBA")

    def team_summary(self):
        """Ritmo/eficiencia oficial; si falla, clasificación ESPN (V-D)."""
        return self._fallback(
            self.official.team_advanced_stats, self.espn.standings,
            "resumen de equipos NBA")
