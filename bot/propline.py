"""Capa de rastreo PropLine (gratuita): preselección, nunca alertas.

PropLine (plan gratuito verificado el 2026-12-16: 1.000 peticiones/día,
clave por vía segura `custom.propline`, header X-API-Key, host
api.prop-line.com) devuelve en UNA llamada por deporte todos los
partidos con props NBA (puntos/rebotes/asistencias/triples/PRA) y
líneas de partido de las cinco grandes ligas y UEFA, de decenas de casas.

Uso honesto: es una REFERENCIA de mercado para decidir dónde gastar
las pocas peticiones de OddsPapi confirmando la cuota real de
Winamax ES. Su «Winamax» es el francés y no trae props NBA, así que
ninguna cuota de aquí es apostable en España ni crea alertas: la
doble confirmación de siempre (Winamax ES + referencia sharp /
frecuencia) no cambia.

Método de preselección:
- Solo casas tradicionales: fuera DFS pick'em (PrizePicks, Underdog,
  Sleeper, Dabble, ParlayPlay, DraftKings Pick6), exchanges/mercados
  de predicción y el Winamax francés.
- Fuera libros placeholder: una casa con cobertura ridícula en el
  partido (p. ej. Pinnacle con 2 outcomes por mercado el 2026-12-16)
  no entra en el consenso de ese partido.
- Consenso no-vig por jugador+mercado+línea (NBA) y por
  mercado+línea+selección (fútbol h2h/totales): de-vig proporcional
  por casa y mediana entre casas (mínimo 3 casas).
- Candidato = selección donde alguna casa tradicional paga muy por
  encima del consenso (EV de referencia alto): señal de que el
  mercado está desalineado ahí y merece confirmación en Winamax ES.
- Puntuación de partido = suma de sus 3 mejores candidatos (EV
  recortado) + pequeña prima por cobertura. Solo ordena fixtures.

Fallo blando siempre: sin clave, con error de red o con el tope
diario propio alcanzado, el escaneo sigue como hasta ahora.
Límite propio conservador: caché corta por deporte y máximo de
llamadas reales al día muy por debajo de la cuota gratuita.
"""
from __future__ import annotations

import json
import statistics
import sys
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path

BASE_URL = "https://api.prop-line.com/v1"
API_HOST = "api.prop-line.com"
CREDENTIAL_NAME = "custom.propline"
_DYNAMIC_CREDENTIALS_DIR = "/opt/muse/skills/custom-connector-setup/bin"

# Competición del proyecto -> sport key PropLine (verificadas el
# 2026-12-16 en /sports).
SPORT_KEYS = {
    "nba": "basketball_nba",
    "laliga": "soccer_la_liga",
    "premier_league": "soccer_epl",
    "bundesliga": "soccer_bundesliga",
    "serie_a": "soccer_serie_a",
    "ligue_1": "soccer_ligue_1",
    "champions_league": "soccer_uefa_champions_league",
    "europa_league": "soccer_uefa_europa_league",
    "conference_league": "soccer_uefa_conference_league",
}
NBA_PROP_MARKETS = (
    "player_points", "player_rebounds", "player_assists",
    "player_threes", "player_points_rebounds_assists",
)
FOOTBALL_MARKETS = ("h2h", "totals")
MARKET_LABELS_ES = {
    "player_points": "puntos",
    "player_rebounds": "rebotes",
    "player_assists": "asistencias",
    "player_threes": "triples",
    "player_points_rebounds_assists": "puntos+rebotes+asistencias",
    "h2h": "1X2",
    "totals": "goles totales",
}

# Nunca entran en el consenso: DFS pick'em (precio de una sola cara,
# no comparable), exchanges/predicción y Winamax FR (no es Winamax ES).
EXCLUDED_BOOKS = {
    "prizepicks", "underdog", "sleeper", "dabble", "parlayplay",
    "draftkings_pick6", "draftkings-pick6", "pick6",
    "kalshi", "polymarket", "polymarket_us", "matchbook", "smarkets",
    "novig", "prophetx", "sx_bet", "sxbet", "betfair_ex",
    "betfair_exchange", "betdex", "underdog_predictions", "pred",
    "hyperliquid", "winamax",
}
# Una casa con menos outcomes que esto en el partido es placeholder
# o cobertura testimonial: fuera del consenso de ese partido.
MIN_BOOK_OUTCOMES = 10
# Cobertura testimonial frente a la mediana del partido (p. ej.
# Pinnacle con ~80 outcomes frente a mediana ~400 en props NBA el
# 2026-12-16): fuera del consenso de ese partido.
MIN_BOOK_MEDIAN_RATIO = 0.25
MIN_CONSENSUS_BOOKS = 3
# EV de referencia mínimo para contar como candidato prometedor, y
# máximo creíble: por encima es precio viejo o error del feed, no
# una desalineación aprovechable.
CANDIDATE_MIN_EV = 0.03
CANDIDATE_MAX_EV = 0.35
# Totales de fútbol de preselección: líneas principales del bot.
FOOTBALL_TOTAL_LINES = (1.5, 2.5, 3.5)


class PropLineError(RuntimeError):
    """Fallo controlado de PropLine (sin clave en el mensaje)."""


def _norm(text: str) -> str:
    text = unicodedata.normalize("NFKD", str(text or ""))
    text = "".join(c for c in text if not unicodedata.combining(c))
    text = text.lower().replace(".", " ").replace("-", " ").replace("'", "")
    return " ".join(text.split())


_TEAM_STOP = {"fc", "cf", "sc", "ac", "as", "ss", "us", "rc", "cd",
              "ud", "sd", "real", "club", "de", "the"}


def _team_tokens(name: str) -> set[str]:
    return {t for t in _norm(name).split() if t not in _TEAM_STOP}


def _team_match(a: str, b: str) -> bool:
    """¿Mismo equipo entre OddsPapi y PropLine? (nombres variantes)."""
    if _norm(a) == _norm(b):
        return True
    ta, tb = _team_tokens(a), _team_tokens(b)
    if not ta or not tb:
        return False
    if ta <= tb or tb <= ta:
        return True
    # Apodo distintivo compartido (p. ej. «bayern» en München/Munich,
    # «celtics»): token largo común y solape razonable.
    shared = {t for t in ta & tb if len(t) >= 4}
    return bool(shared) and len(ta & tb) / min(len(ta), len(tb)) >= 0.5


def american_to_decimal(price) -> float | None:
    """Precio PropLine (americano, p. ej. -115) -> decimal; None si no vale."""
    try:
        value = float(price)
    except (TypeError, ValueError):
        return None
    if value >= 100:
        return 1.0 + value / 100.0
    if value <= -100:
        return 1.0 + 100.0 / abs(value)
    if 1.01 < value < 100:  # ya viene decimal
        return value
    return None


@dataclass
class Candidate:
    competition_id: str
    event: str
    market: str
    selection: str
    line: float | None
    fair_probability: float
    best_odds: float
    best_book: str
    books: int

    @property
    def reference_ev(self) -> float:
        return self.fair_probability * self.best_odds - 1.0

    def describe_es(self) -> str:
        line = (f" {str(self.line).replace('.', ',')}"
                if self.line is not None else "")
        return (f"{self.event} · {self.selection}{line} "
                f"({MARKET_LABELS_ES.get(self.market, self.market)}): "
                f"consenso {self.fair_probability:.0%} entre "
                f"{self.books} casas, mejor referencia "
                f"@{self.best_odds:.2f} ({self.best_book}), "
                f"EV de referencia {self.reference_ev:+.1%} "
                f"(no es cuota Winamax ES)")


@dataclass
class TrackedEvent:
    competition_id: str
    home: str
    away: str
    start: datetime | None
    score: float = 0.0
    candidates: list[Candidate] = field(default_factory=list)
    books_used: int = 0
    books_excluded: int = 0

    @property
    def label(self) -> str:
        return f"{self.home} vs {self.away}"


@dataclass
class TrackingReport:
    tracked_by_competition: dict = field(default_factory=dict)
    candidates: list[Candidate] = field(default_factory=list)
    # Referencias externas NBA del MISMO payload ya pagado en
    # llamadas PropLine (cero llamadas extra): consenso two-way
    # de-vig y milestones, para la clasificación en sombra de
    # bot/shadow_confirmation.py. Nunca crean alertas.
    prop_consensus: dict = field(default_factory=dict)
    prop_milestones: dict = field(default_factory=dict)
    calls_used: int = 0
    quota_used: int | None = None
    quota_limit: int | None = None
    notes: list[str] = field(default_factory=list)
    # fixtureId OddsPapi -> puntuación de preselección
    fixture_scores: dict = field(default_factory=dict)
    matched_fixtures: int = 0

    @property
    def tracked_total(self) -> int:
        return sum(self.tracked_by_competition.values())


def _book_outcome_count(book: dict) -> int:
    return sum(len(m.get("outcomes") or [])
               for m in book.get("markets") or [])


def _usable_books(event: dict) -> tuple[list[dict], int]:
    books = event.get("bookmakers") or []
    counts = [_book_outcome_count(b) for b in books]
    median_count = statistics.median(counts) if counts else 0
    floor = max(MIN_BOOK_OUTCOMES,
                MIN_BOOK_MEDIAN_RATIO * median_count)
    usable, excluded = [], 0
    for book in books:
        key = _norm(book.get("key")).replace(" ", "_")
        if key in EXCLUDED_BOOKS or _book_outcome_count(book) < floor:
            excluded += 1
            continue
        usable.append(book)
    return usable, excluded


def _consensus_candidates(competition_id: str, event: dict,
                          books: list[dict]) -> list[Candidate]:
    """Candidatos por desalineación frente al consenso no-vig.

    Agrupa por (mercado, jugador/selección base, línea). En props la
    pareja es Over/Under del mismo jugador y línea; en fútbol, las
    selecciones del mismo mercado y línea (1X2 o totales).
    """
    label = f"{event.get('home_team', '?')} vs {event.get('away_team', '?')}"
    # grupo -> {book: {lado: cuota decimal}}
    groups: dict[tuple, dict[str, dict[str, float]]] = {}
    for book in books:
        book_key = str(book.get("key") or "?")
        for market in book.get("markets") or []:
            market_key = market.get("key")
            if market.get("line_type") not in (None, "main", "alternate"):
                continue  # milestone de una cara: ver milestone_reference
            if market.get("suspended_at"):
                continue
            for outcome in market.get("outcomes") or []:
                if outcome.get("line_type") not in (None, "main", "alternate"):
                    continue
                odds = american_to_decimal(outcome.get("price"))
                if odds is None:
                    continue
                point = outcome.get("point")
                try:
                    point = float(point) if point is not None else None
                except (TypeError, ValueError):
                    continue
                if market_key in NBA_PROP_MARKETS:
                    player = outcome.get("description") or ""
                    side = _norm(outcome.get("name"))
                    if side not in ("over", "under") or not player:
                        continue
                    # player_id estable: «VJ Edgecombe» y «VJ Edgecombe
                    # (PHI)» son el mismo jugador y no deben partir
                    # el consenso en dos grupos.
                    group = (market_key,
                             outcome.get("player_id") or _norm(player),
                             point)
                    side_label = ("Más de" if side == "over" else "Menos de")
                    selection = f"{player} · {side_label}"
                elif market_key in FOOTBALL_MARKETS:
                    name = outcome.get("name") or ""
                    if not name:
                        continue
                    if (market_key == "totals"
                            and point not in FOOTBALL_TOTAL_LINES):
                        continue
                    group = (market_key, "", point)
                    side = _norm(name)
                    selection = name
                else:
                    continue
                # El feed a veces trae el mismo mercado repetido por
                # casa con precios distintos: se guarda la lista y
                # manda la mediana, no el último que pase.
                groups.setdefault(group, {}).setdefault(
                    book_key, {}).setdefault(side, []).append(odds)
                groups[group].setdefault("_labels", {})[side] = selection
    candidates: list[Candidate] = []
    for (market_key, _player, point), per_book in groups.items():
        labels = per_book.pop("_labels", {})
        # Probabilidad justa por casa (de-vig proporcional del grupo
        # completo: pareja Over/Under o 1X2 entero).
        fair_by_side: dict[str, list[float]] = {}
        best_by_side: dict[str, tuple[float, str]] = {}
        for book_key, raw_sides in per_book.items():
            sides = {side: statistics.median(prices)
                     for side, prices in raw_sides.items()}
            if len(sides) < 2:
                continue
            total_implied = sum(1.0 / o for o in sides.values())
            if total_implied <= 0:
                continue
            for side, odds in sides.items():
                fair_by_side.setdefault(side, []).append(
                    (1.0 / odds) / total_implied)
                if odds > best_by_side.get(side, (0.0, ""))[0]:
                    best_by_side[side] = (odds, book_key)
        for side, fairs in fair_by_side.items():
            if len(fairs) < MIN_CONSENSUS_BOOKS:
                continue
            fair = statistics.median(fairs)
            if not 0.05 < fair < 0.95:
                continue
            best_odds, best_book = best_by_side[side]
            candidate = Candidate(
                competition_id=competition_id, event=label,
                market=market_key,
                selection=labels.get(side, side), line=point,
                fair_probability=fair, best_odds=best_odds,
                best_book=best_book, books=len(fairs))
            if CANDIDATE_MIN_EV <= candidate.reference_ev <= CANDIDATE_MAX_EV:
                candidates.append(candidate)
    candidates.sort(key=lambda c: c.reference_ev, reverse=True)
    return candidates


MILESTONE_VIG = 1.07          # implícita = justa x 1,07 (medido 2026-12-18)
MILESTONE_VIG_CONSERVATIVE = 1.10


def milestone_reference(payload) -> dict:
    """Referencia de mercado de líneas bajas milestone N+ (una cara).

    Caso Edgecombe +2,5 asistencias (2026-12-18): esas líneas ya
    venían en el payload PropLine y se descartaban. Devuelve
    {(jugador_norm, mercado, línea): {...}} con probabilidad justa
    estimada = implícita mediana / 1,07 y conservadora / 1,10
    (vig milestone medido cruzando 248 grupos con el consenso
    two-way de-vig de la misma línea). Exige >=3 precios distintos
    (clústeres: varias casas comparten proveedor y precio idéntico).
    Referencia, nunca cuota Winamax ES ni alerta por sí sola.
    """
    import re
    groups: dict[tuple, list[float]] = {}
    labels: dict[tuple, str] = {}
    for event in payload or []:
        if not isinstance(event, dict):
            continue
        books, _ = _usable_books(event)
        for book in books:
            for market in book.get("markets") or []:
                if market.get("line_type") != "milestone":
                    continue
                if market.get("suspended_at"):
                    continue
                market_key = market.get("key")
                if market_key not in NBA_PROP_MARKETS:
                    continue
                for outcome in market.get("outcomes") or []:
                    m = re.match(r"^(\d+)\+", str(outcome.get("name") or ""))
                    player = outcome.get("description") or ""
                    odds = american_to_decimal(outcome.get("price"))
                    if not m or not player or odds is None:
                        continue
                    line = int(m.group(1)) - 0.5
                    key = (_norm(player), market_key, line)
                    groups.setdefault(key, []).append(odds)
                    labels[key] = player
    out = {}
    for key, prices in groups.items():
        clusters = sorted(set(round(p, 3) for p in prices))
        if len(clusters) < 3:
            continue
        median_odds = statistics.median(prices)
        implied = 1.0 / median_odds
        out[key] = {
            "player": labels[key], "market": key[1], "line": key[2],
            "median_odds": round(median_odds, 3),
            "books": len(prices), "price_clusters": len(clusters),
            "implied_probability": round(implied, 4),
            "fair_probability": round(min(implied / MILESTONE_VIG, 0.99), 4),
            "conservative_probability": round(
                min(implied / MILESTONE_VIG_CONSERVATIVE, 0.99), 4),
        }
    return out


def consensus_reference(payload) -> dict:
    """Consenso two-way de-vig de TODAS las props NBA del payload.

    {(jugador_norm, mercado, línea, lado): {...}} con probabilidad
    justa = mediana entre casas del de-vig proporcional de cada
    casa y conservadora = primer cuartil entre casas (la
    dispersión real castiga, sin vig inventado). Exige >=3 casas
    con la pareja completa. Es la referencia externa en sombra de
    bot/shadow_confirmation.py: antes solo se guardaban los
    candidatos desalineados y el resto del consenso se tiraba, así
    que una alerta Winamax no se podía contrastar con el mercado.
    Referencia, nunca cuota Winamax ES ni alerta por sí sola.
    """
    groups: dict[tuple, dict[str, dict[str, list[float]]]] = {}
    labels: dict[tuple, str] = {}
    for event in payload or []:
        if not isinstance(event, dict):
            continue
        books, _ = _usable_books(event)
        for book in books:
            book_key = str(book.get("key") or "?")
            for market in book.get("markets") or []:
                if market.get("line_type") not in (
                        None, "main", "alternate"):
                    continue
                if market.get("suspended_at"):
                    continue
                market_key = market.get("key")
                if market_key not in NBA_PROP_MARKETS:
                    continue
                for outcome in market.get("outcomes") or []:
                    if outcome.get("line_type") not in (
                            None, "main", "alternate"):
                        continue
                    player = outcome.get("description") or ""
                    side = _norm(outcome.get("name"))
                    odds = american_to_decimal(outcome.get("price"))
                    point = outcome.get("point")
                    try:
                        point = float(point) if point is not None else None
                    except (TypeError, ValueError):
                        continue
                    if side not in ("over", "under") or not player \
                            or odds is None or point is None:
                        continue
                    group = (market_key,
                             outcome.get("player_id") or _norm(player),
                             point)
                    groups.setdefault(group, {}).setdefault(
                        book_key, {}).setdefault(side, []).append(odds)
                    labels[group] = player
    out = {}
    for (market_key, _player_id, point), per_book in groups.items():
        fair_by_side: dict[str, list[float]] = {}
        for raw_sides in per_book.values():
            sides = {side: statistics.median(prices)
                     for side, prices in raw_sides.items()}
            if set(sides) != {"over", "under"}:
                continue
            total_implied = sum(1.0 / o for o in sides.values())
            if total_implied <= 0:
                continue
            for side, odds in sides.items():
                fair_by_side.setdefault(side, []).append(
                    (1.0 / odds) / total_implied)
        player = labels[(market_key, _player_id, point)]
        for side, fairs in fair_by_side.items():
            if len(fairs) < MIN_CONSENSUS_BOOKS:
                continue
            fair = statistics.median(fairs)
            if not 0.02 < fair < 0.98:
                continue
            conservative = (statistics.quantiles(fairs, n=4)[0]
                            if len(fairs) >= 4 else min(fairs))
            key = (_norm(player), market_key, point, side)
            # Mismo jugador en dos partidos del payload (no debería):
            # manda el consenso con más casas, no el último.
            if key in out and out[key]["books"] >= len(fairs):
                continue
            out[key] = {
                "player": player, "market": market_key,
                "line": point, "side": side,
                "fair_probability": round(fair, 4),
                "conservative_probability": round(
                    min(conservative, fair), 4),
                "books": len(fairs),
            }
    return out


def score_event(competition_id: str, event: dict) -> TrackedEvent:
    books, excluded = _usable_books(event)
    candidates = _consensus_candidates(competition_id, event, books)
    top = candidates[:3]
    # Candidatos con más casas en el consenso pesan más: una
    # desalineación vista por 4 casas vale menos que por 20.
    score = sum(min(c.reference_ev, 0.15) * min(c.books, 10) / 10
                for c in top)
    score += min(len(books), 30) / 1000.0  # prima pequeña por cobertura
    start = None
    raw_start = event.get("commence_time")
    if raw_start:
        try:
            start = datetime.fromisoformat(
                str(raw_start).replace("Z", "+00:00"))
            if start.tzinfo is None:
                start = start.replace(tzinfo=timezone.utc)
        except ValueError:
            start = None
    return TrackedEvent(
        competition_id=competition_id,
        home=str(event.get("home_team") or "?"),
        away=str(event.get("away_team") or "?"),
        start=start, score=score, candidates=candidates,
        books_used=len(books), books_excluded=excluded)


class PropLineTracker:
    """Rastreo con caché corta y tope diario propio; fallo blando."""

    def __init__(self, *, cache_dir: str | Path,
                 cache_ttl_minutes: float = 30,
                 max_calls_per_day: int = 20,
                 timeout: float = 60,
                 fetcher=None) -> None:
        self.cache_dir = Path(cache_dir)
        self.cache_ttl = timedelta(minutes=cache_ttl_minutes)
        self.max_calls_per_day = max_calls_per_day
        self.timeout = timeout
        # fetcher(sport_key, markets_csv) -> (payload, quota dict);
        # inyectable en tests sin red.
        self._fetcher = fetcher or self._fetch_live
        self.calls_used = 0
        self.quota_used: int | None = None
        self.quota_limit: int | None = None

    # -- red (credencial segura, sin redirects, sin clave en errores)
    def _fetch_live(self, sport_key: str, markets_csv: str):
        if _DYNAMIC_CREDENTIALS_DIR not in sys.path:
            sys.path.insert(0, _DYNAMIC_CREDENTIALS_DIR)
        try:
            from dynamic_credentials import (add_surrogate_to_request,
                                             read_json_response)
        except Exception as exc:
            raise PropLineError(
                f"credencial segura no disponible: {exc}") from exc

        class NoRedirect(urllib.request.HTTPRedirectHandler):
            def redirect_request(self, *args):
                raise PropLineError("redirect rechazado en PropLine")

        url = (f"{BASE_URL}/sports/{sport_key}/odds?"
               + urllib.parse.urlencode({"markets": markets_csv}))
        request = urllib.request.Request(
            url, headers={"Accept-Encoding": "gzip"})
        add_surrogate_to_request(request, CREDENTIAL_NAME,
                                 allowed_hosts=[API_HOST])
        try:
            with urllib.request.build_opener(NoRedirect()).open(
                    request, timeout=self.timeout) as response:
                headers = {k.lower(): v
                           for k, v in response.headers.items()}
                payload = read_json_response(response)
        except PropLineError:
            raise
        except urllib.error.HTTPError as exc:
            raise PropLineError(f"HTTP {exc.code} en PropLine") from exc
        except Exception as exc:
            raise PropLineError(f"red PropLine: {exc}") from exc
        quota = {}
        for name, key in (("x-daily-used", "used"),
                          ("x-daily-limit", "limit")):
            try:
                quota[key] = int(headers[name])
            except (KeyError, TypeError, ValueError):
                pass
        return payload, quota

    # -- caché + tope diario propio -----------------------------------
    def _cache_path(self, sport_key: str) -> Path:
        return self.cache_dir / f"{sport_key}.json"

    def _usage_path(self) -> Path:
        return self.cache_dir / "usage.json"

    def _calls_today(self, today: str) -> int:
        try:
            data = json.loads(self._usage_path().read_text(
                encoding="utf-8"))
            return int(data.get(today, 0))
        except (OSError, ValueError, json.JSONDecodeError):
            return 0

    def _record_call(self, today: str) -> None:
        try:
            self.cache_dir.mkdir(parents=True, exist_ok=True)
            data = {}
            try:
                data = json.loads(self._usage_path().read_text(
                    encoding="utf-8"))
            except (OSError, ValueError, json.JSONDecodeError):
                data = {}
            data = {today: int(data.get(today, 0)) + 1}
            self._usage_path().write_text(
                json.dumps(data), encoding="utf-8")
        except OSError:
            pass

    def _sport_payload(self, sport_key: str, markets_csv: str,
                       now: datetime):
        """Payload de un deporte: caché corta o 1 llamada real."""
        path = self._cache_path(sport_key)
        try:
            cached = json.loads(path.read_text(encoding="utf-8"))
            fetched = datetime.fromisoformat(cached["fetched_at"])
            if fetched.tzinfo is None:
                fetched = fetched.replace(tzinfo=timezone.utc)
            if now - fetched <= self.cache_ttl:
                return cached["payload"], False
        except (OSError, ValueError, KeyError, json.JSONDecodeError):
            pass
        today = now.date().isoformat()
        if self._calls_today(today) >= self.max_calls_per_day:
            raise PropLineError(
                f"tope propio PropLine alcanzado "
                f"({self.max_calls_per_day} llamadas/día)")
        payload, quota = self._fetcher(sport_key, markets_csv)
        self.calls_used += 1
        self._record_call(today)
        if quota.get("used") is not None:
            self.quota_used = quota["used"]
        if quota.get("limit") is not None:
            self.quota_limit = quota["limit"]
        try:
            self.cache_dir.mkdir(parents=True, exist_ok=True)
            path.write_text(json.dumps(
                {"fetched_at": now.isoformat(timespec="seconds"),
                 "payload": payload}, ensure_ascii=False),
                encoding="utf-8")
        except OSError:
            pass
        return payload, True

    # -- rastreo completo ----------------------------------------------
    def track(self, competition_ids, *, now: datetime,
              window_hours: float) -> dict[str, list[TrackedEvent]]:
        """Eventos puntuados por competición (1 llamada por deporte)."""
        tracked: dict[str, list[TrackedEvent]] = {}
        horizon = now + timedelta(hours=window_hours)
        for comp_id in competition_ids:
            sport_key = SPORT_KEYS.get(comp_id)
            if sport_key is None:
                continue
            markets = (NBA_PROP_MARKETS if comp_id == "nba"
                       else FOOTBALL_MARKETS)
            payload, _live = self._sport_payload(
                sport_key, ",".join(markets), now)
            # Payload retenido en memoria para referencias en
            # sombra (consenso/milestones) sin llamadas extra.
            self._last_payloads = getattr(self, "_last_payloads", {})
            self._last_payloads[comp_id] = payload
            events = []
            for event in payload if isinstance(payload, list) else []:
                scored = score_event(comp_id, event)
                if scored.start is not None and not (
                        now - timedelta(hours=1) <= scored.start <= horizon):
                    continue
                events.append(scored)
            tracked[comp_id] = events
        return tracked

    def rank_fixtures(self, fixtures: list[dict], *, now: datetime,
                      window_hours: float) -> TrackingReport:
        """Puntúa fixtures OddsPapi según el rastreo PropLine.

        Nunca lanza: cualquier fallo devuelve informe vacío con nota
        y el escaneo sigue con el reparto de siempre.
        """
        report = TrackingReport()
        comp_ids = sorted({f.get("_competition_id") for f in fixtures
                           if f.get("_competition_id") in SPORT_KEYS})
        if not comp_ids:
            return report
        try:
            tracked = self.track(comp_ids, now=now,
                                 window_hours=window_hours)
        except Exception as exc:  # fallo blando: no tumbar el escaneo
            report.notes.append(
                f"Rastreo PropLine no disponible ({exc}); se sigue "
                "con el reparto habitual sin preselección.")
            report.calls_used = self.calls_used
            return report
        report.calls_used = self.calls_used
        report.quota_used = self.quota_used
        report.quota_limit = self.quota_limit
        for comp_id, events in tracked.items():
            report.tracked_by_competition[comp_id] = len(events)
            for event in events:
                report.candidates.extend(event.candidates[:2])
        report.candidates.sort(key=lambda c: c.reference_ev,
                               reverse=True)
        report.candidates = report.candidates[:10]
        nba_payload = getattr(self, "_last_payloads", {}).get("nba")
        if nba_payload:
            try:
                report.prop_consensus = consensus_reference(nba_payload)
                report.prop_milestones = milestone_reference(nba_payload)
            except Exception:  # sombra: nunca tumbar el escaneo
                report.prop_consensus = {}
                report.prop_milestones = {}
        for fixture in fixtures:
            comp_id = fixture.get("_competition_id")
            team1 = fixture.get("participant1Name", "")
            team2 = fixture.get("participant2Name", "")
            best = None
            for event in tracked.get(comp_id, []):
                if ((_team_match(team1, event.home)
                        and _team_match(team2, event.away))
                        or (_team_match(team1, event.away)
                            and _team_match(team2, event.home))):
                    if best is None or event.score > best.score:
                        best = event
            if best is not None:
                report.fixture_scores[str(fixture.get("fixtureId"))] = \
                    best.score
                report.matched_fixtures += 1
        return report


def format_tracking_notes(report: TrackingReport, chosen_labels: list[str],
                          competition_names: dict) -> list[str]:
    """Notas de salida del escaneo/estudio sobre el rastreo."""
    notes = list(report.notes)
    if report.tracked_total:
        detail = ", ".join(
            f"{competition_names.get(c, c)} {n}"
            for c, n in sorted(report.tracked_by_competition.items())
            if n)
        quota = ""
        if report.quota_used is not None and report.quota_limit:
            quota = (f"; cuota PropLine {report.quota_used}/"
                     f"{report.quota_limit} hoy")
        notes.append(
            f"Rastreo PropLine (gratuito, solo preselección): "
            f"{report.tracked_total} partidos rastreados ({detail}), "
            f"{report.calls_used} llamada(s) PropLine{quota}. "
            "No crea alertas: manda la cuota real de Winamax ES "
            "confirmada con OddsPapi.")
        for candidate in report.candidates[:3]:
            notes.append(
                "Candidato de rastreo: " + candidate.describe_es())
        if chosen_labels:
            notes.append(
                "Confirmados con OddsPapi en esta pasada: "
                + "; ".join(chosen_labels) + ".")
    return notes
