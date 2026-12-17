"""ESPN fútbol sin clave: marcador, resultados y clasificación.

Verificado en vivo el 2026-12-13 (lectura, sin clave ni registro):
las cinco grandes ligas responden HTTP 200 en
  GET site.api.espn.com/apis/site/v2/sports/soccer/{liga}/scoreboard
  GET site.api.espn.com/apis/site/v2/sports/soccer/{liga}/scoreboard?dates=AAAAMMDD
  GET site.api.espn.com/apis/v2/sports/soccer/{liga}/standings
con ligas esp.1 (LaLiga), eng.1 (Premier), ger.1 (Bundesliga),
ita.1 (Serie A) y fra.1 (Ligue 1). El marcador del día y el de una
fecha pasada traen equipos, marcador y estado (pre/in/post); la
clasificación trae posición, partidos, victorias/empates/derrotas,
goles a favor/en contra, diferencia y puntos por equipo. No trae
una cadena de forma (últimos 5) en la clasificación: la forma se
deriva de resultados por fecha, y los goles a favor/en contra por
partido son la materia prima para estimar goles esperados cuando
el modelo en sombra (bot/football_model.py) se conecte.

OJO: es la API pública NO oficial de ESPN (la que usa su web): sin
SLA, sin clave ni registro, puede cambiar o bloquear sin aviso y
rigen los términos de ESPN. Por eso todo va con caché diaria y
ninguna alerta depende todavía de esta fuente: es contexto y
preparación de datos, igual que ESPN NBA en su día.
"""
from __future__ import annotations

import hashlib
import json
import urllib.error
import urllib.parse
import urllib.request
from datetime import date
from pathlib import Path
from bot.daily_cache import prune_daily_cache

# competition_id del proyecto -> slug ESPN verificado.
LEAGUES = {
    "laliga": "esp.1",
    "premier_league": "eng.1",
    "bundesliga": "ger.1",
    "serie_a": "ita.1",
    "ligue_1": "fra.1",
    "champions_league": "uefa.champions",
    "europa_league": "uefa.europa",
    "conference_league": "uefa.europa.conf",
}
# El modelo de goles validado es doméstico: en UEFA no veta.
DOMESTIC_LEAGUES = ("laliga", "premier_league", "bundesliga",
                    "serie_a", "ligue_1")

SITE_BASE = "https://site.api.espn.com/apis/site/v2/sports/soccer"
STANDINGS_BASE = "https://site.api.espn.com/apis/v2/sports/soccer"

_HEADERS = {
    "User-Agent": "Mozilla/5.0 (compatible; QuilloAlertas/1.0)",
    "Accept": "application/json",
}


class EspnFootballError(RuntimeError):
    """Fallo controlado al consultar ESPN fútbol."""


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


def _int(value):
    number = _num(value)
    return int(number) if number is not None else None


class EspnFootballClient:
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
            Path(__file__).resolve().parent.parent
            / "data" / "cache" / "espn-football"
        )
        self.timeout = timeout
        self.transport = transport or _default_transport
        self.today = today

    # -- transporte / caché (mismo patrón que bot/espn_nba.py) --------------
    def _fetch_json(self, url: str) -> dict:
        try:
            status, body = self.transport(url, _HEADERS, self.timeout)
        except Exception as exc:  # timeout, DNS, conexión...
            raise EspnFootballError(
                f"ESPN fútbol no respondió ({type(exc).__name__}): {exc}"
            ) from exc
        if status != 200:
            raise EspnFootballError(
                f"ESPN fútbol devolvió HTTP {status} para "
                f"{urllib.parse.urlparse(url).path}. Puede haber cambiado "
                "el endpoint; no insistir en bucle."
            )
        try:
            payload = json.loads(body.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise EspnFootballError(
                "ESPN fútbol devolvió algo que no es JSON válido.") from exc
        if not isinstance(payload, dict):
            raise EspnFootballError(
                "ESPN fútbol devolvió JSON inesperado (no es un objeto).")
        return payload

    def _cached_json(self, url: str) -> dict:
        """Caché diaria: una descarga por URL y día."""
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

    @staticmethod
    def _slug(competition_id: str) -> str:
        try:
            return LEAGUES[competition_id]
        except KeyError:
            raise EspnFootballError(
                f"Competición no soportada en ESPN fútbol: "
                f"{competition_id} (válidas: {', '.join(sorted(LEAGUES))})"
            ) from None

    # -- marcador / resultados ----------------------------------------------
    def scoreboard(self, competition_id: str,
                   on_date: date | None = None) -> list[dict]:
        """Partidos de una liga en una fecha (hoy por defecto).

        Con `on_date` pasado devuelve resultados ya jugados, que es
        de donde saldrá la forma reciente. Caché diaria: el marcador
        de una fecha no necesita más de una descarga al día para el
        uso de análisis prepartido de este proyecto.
        """
        slug = self._slug(competition_id)
        url = f"{SITE_BASE}/{slug}/scoreboard"
        if on_date is not None:
            url += f"?dates={on_date.strftime('%Y%m%d')}"
        return self._parse_scoreboard(
            competition_id, self._cached_json(url))

    def season_matches(self, competition_id: str,
                       season_year: int) -> list[dict]:
        """Todos los partidos de una temporada (p. ej. 2025 = 2025-26).

        Verificado en vivo el 2026-12-13: `scoreboard?dates=AAAA`
        devuelve los partidos de ese año natural (segunda mitad de
        una temporada y primera de la siguiente), cada evento con
        `season.year`. Una temporada europea abarca dos años
        naturales, así que se piden ambos y se filtra por
        `season.year`. Es la materia prima del backtest del modelo
        en sombra: resultados reales sin clave ni coste OddsPapi.
        Caché diaria por URL, como el resto del cliente.
        """
        slug = self._slug(competition_id)
        matches: dict[str, dict] = {}
        for year in (season_year, season_year + 1):
            url = (f"{SITE_BASE}/{slug}/scoreboard"
                   f"?dates={year}&limit=500")
            payload = self._cached_json(url)
            for match in self._parse_scoreboard(competition_id, payload):
                if match["season_year"] != season_year:
                    continue
                key = match["event_id"] or (
                    f"{match['start_utc']}|{match['home']['team']}"
                    f"|{match['away']['team']}")
                matches[key] = match
        return sorted(matches.values(),
                      key=lambda m: m["start_utc"] or "")

    @staticmethod
    def _parse_scoreboard(competition_id: str, payload: dict) -> list[dict]:
        events = payload.get("events")
        if not isinstance(events, list):
            raise EspnFootballError(
                "Marcador ESPN fútbol sin lista de partidos "
                "(formato inesperado).")
        matches = []
        for event in events:
            if not isinstance(event, dict):
                continue
            competitions = event.get("competitions") or [{}]
            competition = (competitions[0]
                           if isinstance(competitions[0], dict) else {})
            sides = {}
            for competitor in competition.get("competitors") or []:
                if not isinstance(competitor, dict):
                    continue
                team = competitor.get("team") or {}
                sides[competitor.get("homeAway")] = {
                    "team": team.get("displayName"),
                    "team_id": team.get("id"),
                    "abbreviation": team.get("abbreviation"),
                    "score": _int(competitor.get("score")),
                }
            status = (event.get("status") or {}).get("type") or {}
            matches.append({
                "event_id": event.get("id"),
                "competition_id": competition_id,
                "season_year": _int((event.get("season") or {}).get("year")),
                "start_utc": event.get("date"),
                "state": status.get("state"),  # pre | in | post
                "status_name": status.get("name"),
                "status": status.get("shortDetail")
                or status.get("description"),
                "home": sides.get("home") or {
                    "team": None, "team_id": None,
                    "abbreviation": None, "score": None},
                "away": sides.get("away") or {
                    "team": None, "team_id": None,
                    "abbreviation": None, "score": None},
            })
        return matches

    # -- clasificación --------------------------------------------------------
    def standings(self, competition_id: str) -> list[dict]:
        """Clasificación con goles a favor/en contra por equipo."""
        slug = self._slug(competition_id)
        payload = self._cached_json(f"{STANDINGS_BASE}/{slug}/standings")
        entries: list[dict] = []
        for child in payload.get("children") or []:
            if isinstance(child, dict):
                entries += (child.get("standings") or {}).get("entries") or []
        if not entries:
            entries = (payload.get("standings") or {}).get("entries") or []
        rows = []
        for entry in entries:
            if not isinstance(entry, dict):
                continue
            stats = {}
            for stat in entry.get("stats") or []:
                if isinstance(stat, dict) and stat.get("name"):
                    stats[stat["name"]] = stat.get("value")
            team = entry.get("team") or {}
            played = _int(stats.get("gamesPlayed"))
            goals_for = _int(stats.get("pointsFor"))
            goals_against = _int(stats.get("pointsAgainst"))
            rows.append({
                "competition_id": competition_id,
                "rank": _int(stats.get("rank")),
                "team": team.get("displayName"),
                "team_id": team.get("id"),
                "abbreviation": team.get("abbreviation"),
                "played": played,
                "wins": _int(stats.get("wins")),
                "draws": _int(stats.get("ties")),
                "losses": _int(stats.get("losses")),
                "goals_for": goals_for,
                "goals_against": goals_against,
                "goal_difference": _int(stats.get("pointDifferential")),
                "points": _int(stats.get("points")),
                # Ritmos por partido: entrada natural para estimar
                # goles esperados cuando el modelo salga de sombra.
                "goals_for_per_game": (
                    goals_for / played
                    if played and goals_for is not None else None),
                "goals_against_per_game": (
                    goals_against / played
                    if played and goals_against is not None else None),
            })
        if not rows:
            raise EspnFootballError(
                "Clasificación ESPN fútbol vacía (formato inesperado).")
        rows.sort(key=lambda r: (r["rank"] is None, r["rank"] or 0))
        return rows
