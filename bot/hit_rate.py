"""Frecuencia histórica (hit-rate) de mercados de jugador NBA.

Para una línea concreta cuenta en cuántos de los últimos 5/10/20
partidos el jugador superó (o no superó) esa línea, usando el gamelog
público de ESPN (sin clave; ver EspnNbaClient.player_gamelog).

Es CONTEXTO junto a la proyección y el EV, no una señal por sí sola:
un hit-rate alto con una cuota baja puede no tener ningún valor (la
casa ya lo sabe y lo paga barato), y la muestra reciente no recoge
minutos esperados, rival, lesiones ni cambios de rol. La alerta sigue
exigiendo EV >= umbral según el modelo; la frecuencia solo ayuda a
auditarla («superó 24,5 puntos en 15 de sus últimos 20»).
"""
from __future__ import annotations

from dataclasses import dataclass

# Estadística del proyecto -> nombre(s) en el gamelog de ESPN.
# PRA se calcula sumando puntos+rebotes+asistencias de cada partido.
GAMELOG_FIELDS = {
    "player_points": ("points",),
    "player_rebounds": ("totalRebounds",),
    "player_assists": ("assists",),
    "player_threes": ("threePointFieldGoalsMade-threePointFieldGoalsAttempted",),
    "player_points_rebounds_assists": ("points", "totalRebounds", "assists"),
}

# Alias cortos para la CLI (--stat points|rebounds|assists|threes|pra).
STAT_ALIASES = {
    "points": "player_points",
    "rebounds": "player_rebounds",
    "assists": "player_assists",
    "threes": "player_threes",
    "pra": "player_points_rebounds_assists",
}

STAT_UNIT_ES = {
    "player_points": "puntos",
    "player_rebounds": "rebotes",
    "player_assists": "asistencias",
    "player_threes": "triples",
    "player_points_rebounds_assists": "puntos+rebotes+asistencias",
}

WINDOWS = (5, 10, 20)


def _stat_value(raw: str, field: str) -> float | None:
    """Valor numérico de una celda del gamelog ('3-10' en triples -> 3)."""
    if raw is None:
        return None
    text = str(raw).strip()
    if "-" in field and "-" in text:  # p. ej. triples hechos-intentados
        text = text.split("-", 1)[0]
    try:
        return float(text)
    except ValueError:
        return None


def parse_gamelog(payload: dict) -> list[dict]:
    """Partidos de temporada regular en orden cronológico ascendente.

    Devuelve [{date, minutes, player_points, player_rebounds, ...}].
    Se excluye pretemporada; si no hay temporada regular identificable
    se usan todas las categorías. La fecha sale del dict `events`
    (gameDate), porque las categorías por mes no vienen ordenadas.
    """
    names = payload.get("names") or []
    index = {name: i for i, name in enumerate(names)}
    events_meta = payload.get("events") or {}
    season_types = payload.get("seasonTypes") or []
    regular = [st for st in season_types
               if "regular" in str(st.get("displayName", "")).lower()]
    rows: list[dict] = []
    for season_type in regular or season_types:
        for category in season_type.get("categories") or []:
            for event in category.get("events") or []:
                stats = event.get("stats") or []
                meta = events_meta.get(str(event.get("eventId")), {})
                opponent = meta.get("opponent") or {}
                team = meta.get("team") or {}
                row: dict = {
                    "date": meta.get("gameDate") or meta.get("date") or "",
                    "event_id": str(event.get("eventId")),
                    # Rival/marcador para cerrar alertas ya jugadas
                    # (bot/nba_close.py); None si ESPN no lo trae.
                    "opponent": opponent.get("displayName"),
                    "opponent_abbr": opponent.get("abbreviation"),
                    "team_abbr": team.get("abbreviation"),
                    "home_score": _stat_value(
                        meta.get("homeTeamScore"), "homeTeamScore"),
                    "away_score": _stat_value(
                        meta.get("awayTeamScore"), "awayTeamScore"),
                    "is_home": (str(team.get("id")) == str(meta.get("homeTeamId"))
                                if team.get("id") and meta.get("homeTeamId")
                                else None),
                    "score": meta.get("score"),
                    "game_result": meta.get("gameResult"),
                }
                if "minutes" in index and index["minutes"] < len(stats):
                    row["minutes"] = _stat_value(stats[index["minutes"]], "minutes")
                for stat, fields in GAMELOG_FIELDS.items():
                    total = 0.0
                    ok = True
                    for field in fields:
                        pos = index.get(field)
                        if pos is None or pos >= len(stats):
                            ok = False
                            break
                        value = _stat_value(stats[pos], field)
                        if value is None:
                            ok = False
                            break
                        total += value
                    row[stat] = total if ok else None
                rows.append(row)
    rows.sort(key=lambda r: (r["date"], r["event_id"]))
    return rows


@dataclass
class HitRate:
    stat: str
    line: float
    # ventana -> (superó, no superó, empate, muestra real)
    windows: dict[int, tuple[int, int, int, int]]

    @property
    def sample(self) -> int:
        """Muestra real de la ventana mayor (puede ser < 20)."""
        return self.windows[max(self.windows)][3] if self.windows else 0

    def describe_es(self, side: str = "over") -> str:
        line = f"{self.line:.1f}".replace(".", ",")
        unit = STAT_UNIT_ES[self.stat]
        parts = []
        for window in sorted(self.windows):
            over, under, push, sample = self.windows[window]
            hits = over if side == "over" else under
            text = f"{hits} de {sample}"
            if push:
                text += f" (+{push} empate{'s' if push > 1 else ''})"
            parts.append((window, text))
        main_window, main_text = parts[-1]
        verb = "Superó" if side == "over" else "No superó"
        detail = ", ".join(f"últimos {w}: {t}" for w, t in parts[:-1])
        text = f"{verb} {line} {unit} en {main_text} de sus últimos {main_window} partidos"
        if detail:
            text += f" ({detail})"
        return text


def hit_rate(games: list[dict], stat: str, line: float,
             windows: tuple[int, ...] = WINDOWS) -> HitRate:
    """Cuenta superó/no superó/empate por ventana con la muestra real.

    `games` en orden cronológico ascendente (parse_gamelog). Con línea
    entera, igualar la línea es empate (la apuesta se devuelve), no
    cuenta como superada ni como no superada.
    """
    if stat not in GAMELOG_FIELDS:
        raise ValueError(f"Estadística no soportada: {stat}")
    values = [g[stat] for g in games if g.get(stat) is not None]
    result: dict[int, tuple[int, int, int, int]] = {}
    for window in windows:
        recent = values[-window:]
        over = sum(1 for v in recent if v > line)
        under = sum(1 for v in recent if v < line)
        push = sum(1 for v in recent if v == line)
        result[window] = (over, under, push, len(recent))
    return HitRate(stat=stat, line=float(line), windows=result)
