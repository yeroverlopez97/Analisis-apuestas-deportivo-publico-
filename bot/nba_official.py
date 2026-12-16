"""Cliente de fuentes oficiales gratuitas de la NBA (sin clave).

Fuentes:
- CDN oficial de la liga: marcador del día, calendario, box score y
  play-by-play en directo.
- NBA Stats (stats.nba.com): ritmo/eficiencia de equipos y medias de
  jugadores, con caché diaria en disco para no martillear el servicio.
- Informe oficial de lesiones: se localiza el PDF más reciente enlazado
  desde la página índice oficial de la temporada. No se parsea el PDF
  con stdlib (frágil); se devuelve su URL para revisión/parseo posterior.

OJO: son endpoints públicos de la liga, pero NO una API pública oficial
soportada: sin SLA, pueden cambiar o bloquear sin aviso (en especial
desde IP de cloud) y rigen los términos de NBA.com. Todo fallo se
convierte en NbaOfficialError con mensaje claro, sin volcar cuerpos.
"""
from __future__ import annotations

import hashlib
import json
import re
import urllib.error
import urllib.parse
import urllib.request
from datetime import date
from pathlib import Path

CDN_BASE = "https://cdn.nba.com/static/json"
STATS_BASE = "https://stats.nba.com/stats"
INJURY_INDEX_TEMPLATE = "https://official.nba.com/nba-injury-report-{season}-season/"

_CDN_HEADERS = {
    "User-Agent": "Mozilla/5.0 (compatible; QuilloAlertas/1.0)",
    "Accept": "application/json",
    "Referer": "https://www.nba.com/",
}
_STATS_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0 Safari/537.36"
    ),
    "Accept": "application/json, text/plain, */*",
    "Accept-Language": "en-US,en;q=0.9",
    "Referer": "https://www.nba.com/",
    "Origin": "https://www.nba.com",
    "x-nba-stats-origin": "stats",
    "x-nba-stats-token": "true",
    "Connection": "keep-alive",
}


class NbaOfficialError(RuntimeError):
    """Fallo controlado al consultar una fuente oficial de la NBA."""


def current_season(today: date | None = None) -> str:
    """Temporada NBA en formato '2026-27' para la fecha dada."""
    today = today or date.today()
    start = today.year if today.month >= 10 else today.year - 1
    return f"{start}-{str(start + 1)[-2:]}"


def _default_transport(url: str, headers: dict, timeout: float) -> tuple[int, bytes]:
    request = urllib.request.Request(url, headers=headers)
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return response.status, response.read()
    except urllib.error.HTTPError as exc:
        return exc.code, b""


class NbaOfficialClient:
    """Cliente stdlib; `transport` inyectable para tests sin red."""

    def __init__(
        self,
        *,
        cache_dir: str | Path | None = None,
        timeout: float = 20.0,
        transport=None,
        today: date | None = None,
    ) -> None:
        self.cache_dir = Path(cache_dir) if cache_dir else (
            Path(__file__).resolve().parent.parent / "data" / "cache" / "nba"
        )
        self.timeout = timeout
        self.transport = transport or _default_transport
        self.today = today

    # -- transporte / caché -------------------------------------------------
    def _fetch(self, url: str, headers: dict) -> bytes:
        try:
            status, body = self.transport(url, headers, self.timeout)
        except Exception as exc:  # timeout, DNS, conexión...
            raise NbaOfficialError(
                f"NBA oficial no respondió ({type(exc).__name__}): {exc}"
            ) from exc
        if status != 200:
            raise NbaOfficialError(
                f"NBA oficial devolvió HTTP {status} para {urllib.parse.urlparse(url).path}. "
                "Puede ser bloqueo temporal de IP o cambio del endpoint; "
                "reintentar más tarde y no insistir en bucle."
            )
        return body

    def _fetch_json(self, url: str, headers: dict) -> dict:
        body = self._fetch(url, headers)
        try:
            payload = json.loads(body.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise NbaOfficialError("NBA oficial devolvió algo que no es JSON válido.") from exc
        if not isinstance(payload, dict):
            raise NbaOfficialError("NBA oficial devolvió JSON inesperado (no es un objeto).")
        return payload

    def _cached_json(self, url: str, headers: dict) -> dict:
        """Caché diaria: una descarga por URL y día natural."""
        day = (self.today or date.today()).isoformat()
        key = hashlib.sha256(url.encode()).hexdigest()[:24]
        path = self.cache_dir / f"{day}-{key}.json"
        if path.exists():
            try:
                return json.loads(path.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError):
                pass  # caché corrupta: se vuelve a descargar
        payload = self._fetch_json(url, headers)
        try:
            self.cache_dir.mkdir(parents=True, exist_ok=True)
            path.write_text(json.dumps(payload), encoding="utf-8")
        except OSError:
            pass  # sin caché se sigue funcionando
        return payload

    # -- CDN: calendario y directo ------------------------------------------
    def todays_scoreboard(self) -> list[dict]:
        """Partidos de hoy (marcador/reloj si están en juego)."""
        payload = self._fetch_json(
            f"{CDN_BASE}/liveData/scoreboard/todaysScoreboard_00.json", _CDN_HEADERS
        )
        games = payload.get("scoreboard", {}).get("games")
        if not isinstance(games, list):
            raise NbaOfficialError("Marcador NBA sin lista de partidos (formato inesperado).")
        return [self._summarize_game(g) for g in games if isinstance(g, dict)]

    @staticmethod
    def _summarize_game(game: dict) -> dict:
        def side(name: str) -> dict:
            team = game.get(name) or {}
            return {
                "team": team.get("teamTricode") or team.get("teamName"),
                "score": team.get("score"),
                "wins": team.get("wins"),
                "losses": team.get("losses"),
            }

        return {
            "game_id": game.get("gameId"),
            "status": game.get("gameStatusText"),
            "status_code": game.get("gameStatus"),  # 1 por jugar, 2 en juego, 3 final
            "start_utc": game.get("gameTimeUTC"),
            "period": game.get("period"),
            "clock": game.get("gameClock"),
            "home": side("homeTeam"),
            "away": side("awayTeam"),
        }

    def schedule(self) -> list[dict]:
        """Calendario de la temporada (caché diaria): descanso/back-to-back."""
        payload = self._cached_json(
            f"{CDN_BASE}/staticData/scheduleLeagueV2_1.json", _CDN_HEADERS
        )
        dates = payload.get("leagueSchedule", {}).get("gameDates")
        if not isinstance(dates, list):
            raise NbaOfficialError("Calendario NBA en formato inesperado.")
        games: list[dict] = []
        for entry in dates:
            if not isinstance(entry, dict):
                continue
            for game in entry.get("games") or []:
                if isinstance(game, dict):
                    summary = self._summarize_game(game)
                    summary["date"] = entry.get("gameDate")
                    games.append(summary)
        return games

    def box_score(self, game_id: str) -> dict:
        return self._fetch_json(
            f"{CDN_BASE}/liveData/boxscore/boxscore_{game_id}.json", _CDN_HEADERS
        )

    def play_by_play(self, game_id: str) -> dict:
        return self._fetch_json(
            f"{CDN_BASE}/liveData/playbyplay/playbyplay_{game_id}.json", _CDN_HEADERS
        )

    # -- NBA Stats: equipos y jugadores (caché diaria) -----------------------
    @staticmethod
    def _result_rows(payload: dict) -> list[dict]:
        sets = payload.get("resultSets")
        if not isinstance(sets, list) or not sets:
            raise NbaOfficialError("NBA Stats sin resultSets (formato inesperado).")
        first = sets[0]
        headers, rows = first.get("headers"), first.get("rowSet")
        if not isinstance(headers, list) or not isinstance(rows, list):
            raise NbaOfficialError("NBA Stats sin headers/rowSet (formato inesperado).")
        return [dict(zip(headers, row)) for row in rows if isinstance(row, list)]

    def _stats(self, endpoint: str, params: dict) -> list[dict]:
        url = f"{STATS_BASE}/{endpoint}?" + urllib.parse.urlencode(params)
        return self._result_rows(self._cached_json(url, _STATS_HEADERS))

    @staticmethod
    def _base_params(season: str) -> dict:
        return {
            "LeagueID": "00", "Season": season, "SeasonType": "Regular Season",
            "PerMode": "PerGame", "Conference": "", "DateFrom": "", "DateTo": "",
            "Division": "", "GameScope": "", "GameSegment": "", "LastNGames": 0,
            "Location": "", "Month": 0, "OpponentTeamID": 0, "Outcome": "",
            "PORound": 0, "PaceAdjust": "N", "PlusMinus": "N", "Rank": "N",
            "SeasonSegment": "", "ShotClockRange": "", "StarterBench": "",
            "TeamID": 0, "TwoWay": 0, "VsConference": "", "VsDivision": "",
        }

    def team_advanced_stats(self, season: str | None = None) -> list[dict]:
        """Ritmo y eficiencia por equipo: pace, ORtg, DRtg, net rating."""
        params = {**self._base_params(season or current_season(self.today)),
                  "MeasureType": "Advanced"}
        rows = self._stats("leaguedashteamstats", params)
        return [{
            "team": r.get("TEAM_NAME"), "team_id": r.get("TEAM_ID"),
            "games": r.get("GP"), "pace": r.get("PACE"),
            "off_rating": r.get("OFF_RATING"), "def_rating": r.get("DEF_RATING"),
            "net_rating": r.get("NET_RATING"),
        } for r in rows]

    def player_per_game_stats(
        self, season: str | None = None, last_n_games: int = 0
    ) -> list[dict]:
        """Medias por partido: minutos, puntos, rebotes, asistencias, triples."""
        params = {
            **self._base_params(season or current_season(self.today)),
            "MeasureType": "Base", "LastNGames": last_n_games,
            "College": "", "Country": "", "DraftPick": "", "DraftYear": "",
            "Height": "", "PlayerExperience": "", "PlayerPosition": "", "Weight": "",
        }
        rows = self._stats("leaguedashplayerstats", params)
        return [{
            "player": r.get("PLAYER_NAME"), "player_id": r.get("PLAYER_ID"),
            "team": r.get("TEAM_ABBREVIATION"), "games": r.get("GP"),
            "minutes": r.get("MIN"), "points": r.get("PTS"),
            "rebounds": r.get("REB"), "assists": r.get("AST"),
            "threes": r.get("FG3M"),
        } for r in rows]

    # -- Informe oficial de lesiones -----------------------------------------
    def latest_injury_report_url(self, season: str | None = None) -> str:
        """URL del PDF oficial más reciente enlazado desde el índice NBA.

        El informe se publica como PDFs fechados (sin JSON público). Aquí
        solo se localiza el último; parsearlo queda fuera (stdlib no trae
        lector PDF fiable) y se documenta como hueco.
        """
        season = season or current_season(self.today)
        index = INJURY_INDEX_TEMPLATE.format(season=season)
        html = self._fetch(index, _CDN_HEADERS).decode("utf-8", "replace")
        pattern = re.compile(
            r"https://ak-static\.cms\.nba\.com/referee/injury/"
            r"Injury-Report_(\d{4}-\d{2}-\d{2})_(\d{2})_(\d{2})(AM|PM)\.pdf"
        )
        found = pattern.findall(html)
        if not found:
            raise NbaOfficialError(
                "No se encontró ningún PDF de lesiones en el índice oficial "
                f"de la temporada {season}; puede haber cambiado la página."
            )

        def stamp(item: tuple) -> tuple:
            day, hour, minute, ampm = item
            hour24 = int(hour) % 12 + (12 if ampm == "PM" else 0)
            return day, hour24, int(minute)

        day, hour, minute, ampm = max(found, key=stamp)
        return (
            "https://ak-static.cms.nba.com/referee/injury/"
            f"Injury-Report_{day}_{hour}_{minute}{ampm}.pdf"
        )
