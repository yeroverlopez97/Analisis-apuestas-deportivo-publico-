"""Escaneo real de cuotas OddsPapi contra el detector de valor.

Verificado en vivo el 2026-12-13 con la clave gratuita (credencial
segura custom.odds-papi): /bookmakers trae winamax.es entre 326 casas;
un /odds prepartido trae winamax.es y pinnacle en la misma respuesta;
los partidos ya empezados devuelven HTTP 403 en el plan gratuito
(directo NO incluido: se salta el partido, no se reintenta en bucle).

Flujo de un escaneo (solo alertas, nunca apuesta):
1. Descubrimiento con caché local (data/cache/oddspapi/catalog.json):
   tournamentId de las 9 competiciones y mapeo de mercados necesarios.
   El catálogo /markets es enorme (~74k): se cachea solo lo que usa el
   bot y no se pide en cada escaneo (TTL configurable, 30 días).
2. Fixtures próximos en la ventana (48 h por defecto), solo no
   empezados y con hasOdds. El escaneo los reparte entre las 6
   competiciones sin gastar más peticiones: primero lo inminente
   (empieza en <=6 h, por hora) y después rondas de un partido por
   competición, con el orden de competiciones rotando por día y
   tramo (mañana/noche) para que ninguna liga quede siempre fuera
   cuando el tope es menor que 6. Se piden
   por deporte (sportId 10 fútbol / 11 baloncesto, verificado en
   vivo el 2026-12-13 que /fixtures acepta sportId y devuelve
   tournamentId en cada fixture): 2 peticiones para las 6
   competiciones filtrando localmente, en vez de 6. La lista se
   cachea (TTL 6 h por defecto) para que el segundo escaneo del día
   reutilice fixtures y gaste solo en /odds.
3. /odds por partido (límite configurable de partidos y de peticiones
   por escaneo, sobre la guarda mensual de 250, con tope automático
   según presupuesto restante y días del mes para sostener 2
   escaneos/día): se compara
   winamax.es contra las referencias sharp Pinnacle y Polymarket
   (slug verificado en vivo; Polymarket SOLO como referencia
   informativa, nunca como casa donde apostar: en España no tiene
   licencia DGOJ). Probabilidad justa combinada = media ponderada
   de las probabilidades de-vig Shin de cada referencia (Pinnacle
   70 % / Polymarket 30 % por defecto, configurable; mejora 3 del
   departamento 2026-12-13), renormalizada; si falta una se sigue
   con la otra y la alerta dice qué referencias y pesos se usaron.
   El desacuerdo entre referencias sigue vetando en precision.py.
   EV con umbral +3 %.
4. Mercados de jugador NBA: solo props ACTIVAS de winamax.es (nunca
   de otra casa como si fueran suyas), evaluadas con el modelo de
   proyección (medias de temporada ESPN) y el hit-rate de últimos
   5/10/20 partidos como contexto. La cobertura se cuenta por tipo
   (puntos, rebotes, asistencias, triples, PRA y cualquier otro
   tipo activo o inactivo que traiga el feed, p. ej. tapones):
   vistas, activas y evaluadas. Si un mercado acordado no trae
   línea activa, se dice «sin línea activa en el feed»; no se
   inventan líneas ni se evalúan tipos fuera del alcance.

Mercados de partido comparados (misma línea en ambas casas, solo
líneas .5 en hándicap/totales para que sean binarios sin empate, y
solo líneas principales en hándicap/totales NBA y hándicap de fútbol
para no inundar de alertas correlacionadas):
- Fútbol: 1X2, más/menos 1,5/2,5/3,5 goles, ambos marcan,
  hándicap asiático. Los totales extra salen del mismo payload
  /odds (cero peticiones más) y solo alerta una selección por
  familia de mercado y partido (la de mayor calidad), para no
  duplicar señales correlacionadas de goles.
- NBA: ganador (con prórroga), hándicap de puntos, total de puntos.
"""
from __future__ import annotations

import calendar
import itertools
import json
import statistics
import unicodedata
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from .core import (Alert, combine_references, devig, evaluate_market,
                   expected_value)
from .hit_rate import hit_rate as compute_hit_rate
from .oddspapi import OddsPapiBudgetExceeded, OddsPapiClient, OddsPapiError
from .propline import format_tracking_notes
from .shadow_confirmation import (classify_shadow_external,
                                  external_reference_for_prop,
                                  shadow_summary_es)
from .precision import (
    Assessment, PrecisionConfig, classify_combinada, classify_game_pick,
    classify_prop_pick, game_confirmation_blockers, quality_sort_key,
)
from .player_props import (
    STAT_LABELS_ES,
    STAT_UNIT_ES,
    prop_expected_value,
    shrink_probability,
)
from .prop_model import (PropContext, calibrated_probabilities,
                         project_prop_v2)

# Competiciones del proyecto en OddsPapi (verificadas el 2026-12-13:
# fútbol sportId 10, baloncesto sportId 11, NBA tournamentId 132).
COMPETITIONS = {
    "laliga": {"name": "LaLiga", "sport": "football", "sport_id": 10,
               "tournament_id": 8, "slug": "laliga", "category": "spain"},
    "premier_league": {"name": "Premier League", "sport": "football",
                       "sport_id": 10, "tournament_id": 17,
                       "slug": "premier-league", "category": "england"},
    "bundesliga": {"name": "Bundesliga", "sport": "football", "sport_id": 10,
                   "tournament_id": 35, "slug": "bundesliga",
                   "category": "germany"},
    "serie_a": {"name": "Serie A", "sport": "football", "sport_id": 10,
                "tournament_id": 23, "slug": "serie-a", "category": "italy"},
    "ligue_1": {"name": "Ligue 1", "sport": "football", "sport_id": 10,
                "tournament_id": 34, "slug": "ligue-1", "category": "france"},
    # UEFA verificadas 2026-12-17: OddsPapi tournamentId 7/679/34480.
    "champions_league": {"name": "Champions League", "sport": "football",
                         "sport_id": 10, "tournament_id": 7,
                         "slug": "uefa-champions-league",
                         "category": "international-clubs"},
    "europa_league": {"name": "Europa League", "sport": "football",
                      "sport_id": 10, "tournament_id": 679,
                      "slug": "uefa-europa-league",
                      "category": "international-clubs"},
    "conference_league": {"name": "Conference League", "sport": "football",
                          "sport_id": 10, "tournament_id": 34480,
                          "slug": "uefa-conference-league",
                          "category": "international-clubs"},
    "nba": {"name": "NBA", "sport": "basketball", "sport_id": 11,
            "tournament_id": 132, "slug": "nba", "category": "usa"},
}

# Tipo de mercado OddsPapi de jugador -> estadística del proyecto.
PROP_TYPE_TO_STAT = {
    "playertotals-points": "player_points",
    "playertotals-rebounds": "player_rebounds",
    "playertotals-assists": "player_assists",
    "playertotals-3pointers": "player_threes",
    "playertotals-ptsassreb": "player_points_rebounds_assists",
}

# Orden y etiquetas de cobertura de props. Los cinco primeros son
# el alcance acordado; cualquier otro tipo que traiga el feed se
# cuenta como cobertura (vista/activa) pero no se evalúa ni alerta.
PROP_COVERAGE_ORDER = (
    "player_points", "player_rebounds", "player_assists",
    "player_threes", "player_points_rebounds_assists",
)
PROP_COVERAGE_LABELS = {
    "player_points": "puntos",
    "player_rebounds": "rebotes",
    "player_assists": "asistencias",
    "player_threes": "triples",
    "player_points_rebounds_assists": "puntos+rebotes+asistencias",
    "playertotals-blocks": "tapones",
    "playertotals-steals": "robos",
    "playertotals-turnovers": "pérdidas",
    "playertotals-ptsreb": "puntos+rebotes",
    "playertotals-ptsass": "puntos+asistencias",
    "playertotals-rebass": "rebotes+asistencias",
    "playertotals-blockssteals": "tapones+robos",
}
# v2: el catálogo cachea también tipos de prop fuera del alcance
# para poder contar su cobertura; una caché v1 no los conoce.
CATALOG_VERSION = 2
# Reparto de partidos del escaneo (fase 2): inminente manda; el
# resto rota por competición. Ver _balanced_fixtures.
SCAN_IMMINENT_HOURS = 6.0
SCAN_LAST_CHANCE_HOURS = 14.0
# Noches europeas (2026-12-17): la tanda UEFA principal empieza a
# las 20:00 hora canaria (21:00 CET) y el escaneo de noche es a
# las 21:15, ya empezados y sin directo en el plan gratuito. El
# tope de noche se parte en dos fases dentro del MISMO pacing:
# fase «uefa» (~19:15) reserva 1-2 huecos solo para UEFA y fase
# «noche» (21:15) gasta el resto (NBA y demás) descontando lo ya
# gastado, registrado en un fichero de estado por día canario.
UEFA_COMPETITION_IDS = ("champions_league", "europa_league",
                        "conference_league")
UEFA_RESERVE_SLOTS = 2


def uefa_reserve_slots(night_cap: int,
                       configured: int = UEFA_RESERVE_SLOTS) -> int:
    """Huecos del tope de noche reservados a la fase UEFA previa.

    Con tope >=4 se reservan 2 (quedan >=2 para la NBA de noche);
    con tope 2-3, 1; con tope 1, ese hueco va a UEFA porque es
    última oportunidad (la NBA de madrugada aún la caza el
    escaneo de mañana en parte, la UEFA empezada ya no).
    """
    if night_cap <= 0:
        return 0
    if night_cap >= 4:
        return min(configured, night_cap - 2)
    return 1

_STAT_FIELD = {
    "player_points": "points",
    "player_rebounds": "rebounds",
    "player_assists": "assists",
    "player_threes": "threes",
}


def _relevant_market(market: dict) -> bool:
    """¿Es un mercado que el bot compara? (para cachear solo el mapeo útil)."""
    sport, mtype, period = (market.get("sportId"), market.get("marketType"),
                            market.get("period"))
    if sport == 10:
        return period == "fulltime" and mtype in (
            "1x2", "totals", "bothteamsscore", "spreads",
            "doublechance", "drawnobet",
            "teamtotals-team1", "teamtotals-team2")
    if sport == 11:
        if market.get("playerProp"):
            # Todos los tipos de prop: los cinco acordados se
            # evalúan; el resto solo se cuenta en cobertura.
            return period == "result"
        return period == "result" and mtype in ("moneyline", "spreads", "totals")
    return False


def normalize_player_name(name: str) -> str:
    """'Jokic, Nikola' / 'Nikola Jokić' -> 'nikola jokic' para cruzar fuentes."""
    text = (name or "").strip()
    if "," in text:
        last, first = [part.strip() for part in text.split(",", 1)]
        text = f"{first} {last}"
    text = unicodedata.normalize("NFKD", text)
    text = "".join(c for c in text if not unicodedata.combining(c))
    text = text.lower().replace(".", " ").replace("-", " ").replace("'", "")
    parts = [p for p in text.split() if p not in ("jr", "sr", "ii", "iii", "iv")]
    # Iniciales: "P.J." y "PJ" deben casar ("p j" -> "pj").
    merged: list[str] = []
    for part in parts:
        if len(part) == 1 and merged and len(merged[-1]) <= 2 and merged[-1].isalpha() and len(merged) == 1:
            merged[-1] += part
        else:
            merged.append(part)
    return " ".join(merged)


class EspnPropContext:
    """Medias de temporada + gamelog ESPN para props (sin clave, caché diaria)."""

    def __init__(self, espn_client) -> None:
        self.espn = espn_client
        self._stats: dict[str, list[dict]] | None = None
        self.last_lookup_reason: str | None = None
        self._gamelogs: dict[str, list[dict]] = {}

    def player_stats(self, player_name: str) -> dict | None:
        if self._stats is None:
            self._stats = {}
            # Todos los jugadores ESPN, no solo 300 cualificados por
            # puntos: especialistas/retornados también traen líneas.
            # Los filtros de precisión (minutos/muestra/lesión) mandan.
            try:
                rows = self.espn.player_per_game_stats(
                    limit=1000, qualified=False)
            except TypeError:
                rows = self.espn.player_per_game_stats(limit=1000)
            for row in rows:
                if row.get("player"):
                    self._stats.setdefault(
                        normalize_player_name(row["player"]), []).append(row)
        candidates = self._stats.get(normalize_player_name(player_name), [])
        if not candidates:
            self.last_lookup_reason = "sin fila ESPN"
            return None
        ids = {str(r.get("player_id") or r.get("player")) for r in candidates}
        if len(ids) > 1:
            self.last_lookup_reason = "nombre ambiguo en ESPN"
            return None
        self.last_lookup_reason = None
        return candidates[0]

    def prefetch_gamelogs(self, player_names) -> None:
        """Gamelogs en paralelo (8 hilos): con los 5 mercados de
        PulseScore son ~150 jugadores por pasada y secuencial
        tardaba minutos; la caché diaria ESPN hace el resto."""
        ids = []
        for name in dict.fromkeys(player_names):
            try:
                row = self.player_stats(name)
            except Exception:
                continue
            athlete_id = (row or {}).get("player_id")
            if athlete_id and athlete_id not in self._gamelogs:
                ids.append(athlete_id)
        if len(ids) < 2:
            return
        from concurrent.futures import ThreadPoolExecutor
        def fetch(athlete_id):
            try:
                return athlete_id, self.espn.player_gamelog(athlete_id)
            except Exception:
                return athlete_id, []
        with ThreadPoolExecutor(max_workers=8) as pool:
            for athlete_id, games in pool.map(fetch, ids):
                self._gamelogs[athlete_id] = games

    def hit_rate_data(self, row: dict, stat: str, line: float):
        """HitRate estructurado (ventanas 5/10/20) o None."""
        athlete_id = row.get("player_id")
        if not athlete_id:
            return None
        if athlete_id not in self._gamelogs:
            self._gamelogs[athlete_id] = self.espn.player_gamelog(athlete_id)
        rate = compute_hit_rate(self._gamelogs[athlete_id], stat, line)
        return rate if rate.sample else None

    def recent_values(self, row: dict, stat: str,
                      window: int = 20) -> list[dict]:
        """Últimos partidos del gamelog con valor y minutos (mejora 2).

        La proyección ya no usa solo la media de temporada: mezcla
        temporada y forma reciente y estima la dispersión real del
        jugador en esa estadística.
        """
        athlete_id = row.get("player_id")
        if not athlete_id:
            return []
        if athlete_id not in self._gamelogs:
            self._gamelogs[athlete_id] = self.espn.player_gamelog(athlete_id)
        games = [g for g in self._gamelogs[athlete_id]
                 if g.get(stat) is not None]
        return games[-window:]

    def injury_status(self, player_name: str) -> str | None:
        """Estado en el parte ESPN (Out/Day-To-Day/...) o None."""
        if not hasattr(self, "_injuries"):
            try:
                self._injuries = {
                    normalize_player_name(r["player"]): r.get("status")
                    for r in self.espn.injuries() if r.get("player")}
            except Exception:
                self._injuries = {}
        return self._injuries.get(normalize_player_name(player_name))

    def hit_rate_text(self, row: dict, stat: str, line: float,
                      side: str) -> str | None:
        rate = self.hit_rate_data(row, stat, line)
        return rate.describe_es(side) if rate else None


def pacing_cap(remaining: int, today: date, scans_per_day: int = 2,
               configured_max: int = 6) -> int:
    """Peticiones por escaneo sostenibles hasta fin de mes.

    250/mes con 2 escaneos/día da ~4 por escaneo en un mes completo
    (250 / 30 / 2 = 4,16): el objetivo de 6 solo cabe cuando queda
    presupuesto de sobra para los días restantes. Se reparte lo que
    queda entre los escaneos que faltan del mes (hoy incluido),
    redondeando al entero más cercano: con suelo, el resto se
    acumula y los escaneos de 5 quedan para fin de mes, cuando ya
    no sirven para las alertas de hoy; redondeando, los huecos de
    5 se reparten por el mes y el total gastado no cambia (el tope
    se recalcula en cada escaneo sobre lo que quede).
    """
    days_left = calendar.monthrange(today.year, today.month)[1] - today.day + 1
    slots = max(1, days_left * max(1, scans_per_day))
    if remaining <= 0:
        return 0
    # Redondeo mitad hacia arriba sin flotantes.
    cap = (2 * remaining + slots) // (2 * slots)
    return max(0, min(configured_max, remaining, cap))


def ev_status(ev: float, threshold: float = 0.03) -> str:
    """Etiqueta básica por EV (la clasificación fina es precision.py).

    ALERTA ya no es solo EV >= umbral: bot/precision.py exige doble
    confirmación (referencias de acuerdo en partidos; frecuencia
    reciente en props). Esta función queda como etiqueta mínima.
    """
    if ev >= threshold:
        return "alerta"
    if ev >= 0:
        return "cerca"
    return "sin valor"


def _frequency(rate, side: str, window: int) -> tuple[float | None, int]:
    """(frecuencia del lado, muestra) de una ventana del HitRate."""
    if rate is None or window not in rate.windows:
        return None, 0
    over, under, push, sample = rate.windows[window]
    if not sample:
        return None, 0
    hits = over if side == "over" else under
    return hits / sample, sample


@dataclass
class StudySelection:
    """Una selección de mercado de partido evaluada para el estudio."""

    competition: str
    event: str
    market: str
    outcome: str
    odds: float
    fair_probability: float
    ev: float
    reference: str
    threshold: float = 0.03
    fixture_id: str = ""  # para no combinar selecciones del mismo partido
    # Registro completo (bot/storage.py): deporte/liga, inicio,
    # familia de mercado y cuota de cada referencia por separado.
    sport: str = ""
    competition_id: str = ""
    start_time: datetime | None = None
    market_family: str = ""
    reference_odds: dict[str, float] = field(default_factory=dict)
    # Precisión: cuántas referencias sharp confirman y cuánto discrepan.
    reference_count: int = 2
    reference_spread: float | None = None
    minutes_to_start: float | None = None
    # Probabilidad del modelo de goles (solo fútbol totales/ambos
    # marcan); segunda confirmación/veto en precision.py.
    model_probability: float | None = None
    precision_cfg: PrecisionConfig = field(
        default_factory=PrecisionConfig, repr=False, compare=False)

    @property
    def assessment(self) -> Assessment:
        return classify_game_pick(
            ev=self.ev, odds=self.odds,
            fair_probability=self.fair_probability,
            threshold=self.threshold,
            reference_count=self.reference_count,
            reference_spread=self.reference_spread,
            minutes_to_start=self.minutes_to_start,
            model_probability=self.model_probability,
            cfg=self.precision_cfg)

    @property
    def status(self) -> str:
        return self.assessment.status

    @property
    def confidence(self) -> str:
        return self.assessment.confidence

    @property
    def reason_es(self) -> str:
        return self.assessment.reason_es

    @property
    def quality(self) -> float:
        return self.assessment.quality

    @property
    def fixture_key(self) -> str:
        return self.fixture_id or f"{self.competition}|{self.event}"

    def combinada_leg_blockers(self) -> list[str]:
        """Doble confirmación de esta selección como pata.

        La misma criba que en solitario salvo la cuota corta (la
        combinada junta patas probables hasta superar 1,50) y el
        umbral de EV por pata (≥ +1 % acordado, en precision.py).
        Sin esto, una pata de una sola referencia bloqueada en
        solitario se volvía ALERTA al combinarla.
        """
        blockers, _ = game_confirmation_blockers(
            odds=self.odds, reference_count=self.reference_count,
            reference_spread=self.reference_spread,
            minutes_to_start=self.minutes_to_start,
            model_probability=self.model_probability,
            cfg=self.precision_cfg, include_short_odds=False)
        return blockers

    def to_alert(self, candidate_label: str) -> Alert:
        """Alerta registrable desde la selección ya clasificada.

        El escaneo alerta desde las selecciones evaluadas (con veto
        del modelo de goles y referencia ponderada ya aplicados),
        no recalculando por otro camino.
        """
        return Alert(
            competition=self.competition, event=self.event,
            market=self.market, outcome=self.outcome,
            bookmaker=candidate_label, candidate_odds=self.odds,
            fair_probability=self.fair_probability, ev=self.ev,
            threshold=self.threshold, source="oddspapi", is_demo=False,
            phase="pre_match", reference=self.reference,
            confidence=self.confidence, reason=self.reason_es,
            quality=self.quality, market_family=self.market_family,
            start_time=(self.start_time.isoformat(timespec="seconds")
                        if self.start_time else None))


@dataclass
class CombinadaDoble:
    """Dos selecciones de partidos distintos combinadas (cuota >1,50).

    Pedido por el usuario el 2026-12-13: no le importa combinar dos
    partidos si la estadística es muy favorable. «Muy favorable» se
    traduce en probabilidad justa alta en cada pata (≥65 % por
    defecto, configurable), no en cuota alta: combinar multiplica
    también el margen de la casa, así que la combinada solo tiene
    valor si las patas ya están bien pagadas por separado.
    """

    legs: tuple[StudySelection, StudySelection]
    combined_odds: float
    joint_probability: float
    ev: float
    threshold: float = 0.03
    precision_cfg: PrecisionConfig = field(
        default_factory=PrecisionConfig, repr=False, compare=False)

    @property
    def assessment(self) -> Assessment:
        return classify_combinada(
            ev=self.ev, leg_evs=[leg.ev for leg in self.legs],
            leg_blockers=[leg.combinada_leg_blockers()
                          for leg in self.legs],
            threshold=self.threshold, cfg=self.precision_cfg)

    @property
    def status(self) -> str:
        return self.assessment.status

    @property
    def confidence(self) -> str:
        return self.assessment.confidence

    @property
    def reason_es(self) -> str:
        return self.assessment.reason_es

    @property
    def quality(self) -> float:
        return self.assessment.quality

    def to_alert(self, candidate_label: str) -> Alert:
        """Alerta registrable como las demás, identificada como combinada."""
        leg1, leg2 = self.legs
        references = " + ".join(dict.fromkeys(
            leg.reference for leg in self.legs if leg.reference))
        return Alert(
            competition="Combinada doble",
            event=f"{leg1.event} + {leg2.event}",
            market="Combinada doble (2 partidos)",
            outcome=(f"{leg1.outcome} ({leg1.market}) + "
                     f"{leg2.outcome} ({leg2.market})"),
            bookmaker=candidate_label,
            candidate_odds=self.combined_odds,
            fair_probability=self.joint_probability,
            ev=self.ev, threshold=self.threshold,
            source="oddspapi", is_demo=False, phase="pre_match",
            reference=references or None,
            confidence=self.confidence, reason=self.reason_es,
            quality=self.quality,
        )


def find_combinadas(
    selections: list[StudySelection], *,
    min_combined_odds: float = 1.50,
    min_leg_probability: float = 0.65,
    top: int = 5,
    threshold: float = 0.03,
    precision_cfg: PrecisionConfig | None = None,
) -> list[CombinadaDoble]:
    """Mejores combinadas dobles de partidos distintos, por EV.

    Filtros: cada pata con probabilidad justa ≥ min_leg_probability
    (estadística muy favorable) y cuota combinada Winamax
    estrictamente mayor que min_combined_odds. Partidos distintos
    siempre: dos selecciones del mismo partido están correlacionadas
    y el producto de probabilidades dejaría de ser válido.
    EV combinado = p1·p2 · cuota1·cuota2 − 1 (independencia entre
    partidos). Devuelve hasta `top`, ordenadas por EV descendente,
    aunque la mejor sea negativa: el estudio lo dice tal cual.
    """
    if min_combined_odds <= 1.0:
        raise ValueError("La cuota combinada mínima debe ser > 1,0")
    if not 0.0 < min_leg_probability < 1.0:
        raise ValueError("La probabilidad mínima por pata debe estar en (0, 1)")
    legs = [s for s in selections
            if s.fair_probability >= min_leg_probability and s.odds > 1.0]
    combinadas: list[CombinadaDoble] = []
    for leg1, leg2 in itertools.combinations(legs, 2):
        if leg1.fixture_key == leg2.fixture_key:
            continue  # mismo partido: correlación, fuera
        combined_odds = leg1.odds * leg2.odds
        if combined_odds <= min_combined_odds:
            continue
        joint = leg1.fair_probability * leg2.fair_probability
        combinadas.append(CombinadaDoble(
            legs=(leg1, leg2), combined_odds=combined_odds,
            joint_probability=joint,
            ev=joint * combined_odds - 1.0, threshold=threshold,
            precision_cfg=precision_cfg or PrecisionConfig()))
    combinadas.sort(key=lambda c: (*quality_sort_key(c.assessment),
                                   c.combined_odds), reverse=True)
    return combinadas[:max(0, top)]


@dataclass
class StudyProp:
    """Un lado (más/menos) de una prop activa de Winamax ES."""

    player: str
    stat: str
    stat_label: str
    line: float
    side: str  # "over" / "under"
    outcome: str
    odds: float
    projection_mean: float
    probability: float
    ev: float
    hit_rate: str | None = None
    threshold: float = 0.03
    # Precisión: frecuencia estructurada y minutos para la doble
    # confirmación (modelo + frecuencia) de bot/precision.py.
    frequency_20: float | None = None
    frequency_10: float | None = None
    sample_20: int = 0
    minutes: float | None = None
    injury_status: str | None = None
    raw_probability: float | None = None  # modelo antes de encoger
    raw_ev: float | None = None
    # Registro completo y conversión a alerta sin recalcular.
    team: str = ""
    projection_sd: float | None = None
    fixture_id: str = ""
    competition: str = "NBA"
    competition_id: str = "nba"
    sport: str = "basketball"
    event: str = ""
    start_time: datetime | None = None
    minutes_to_start: float | None = None
    # Probabilidad del modelo de goles (solo fútbol totales/ambos
    # marcan); segunda confirmación/veto en precision.py.
    model_probability: float | None = None
    # Confirmación externa PropLine (auditoría 2026-12-18):
    # veredicto y estado hipotético si fuera obligatoria. La
    # clasificación es en sombra, pero alert_veto_reason sí baja
    # una alerta contradicha a observación (ver _prop_studies).
    external_shadow: dict | None = None
    odds_source: str = "oddspapi"  # oddspapi | pulsescore (cuota Winamax ES)
    # Veto posterior: confirmación externa que contradice o línea
    # correlacionada duplicada. Baja alerta a cerca sin tocar EV.
    alert_veto_reason: str | None = None
    betfair_odds: float | None = None  # solo referencia/comparación
    precision_cfg: PrecisionConfig = field(
        default_factory=PrecisionConfig, repr=False, compare=False)

    @property
    def assessment(self) -> Assessment:
        base = classify_prop_pick(
            model_ev=self.ev, odds=self.odds,
            model_probability=self.probability,
            threshold=self.threshold,
            frequency_20=self.frequency_20,
            frequency_10=self.frequency_10,
            sample_20=self.sample_20, minutes=self.minutes,
            injury_status=self.injury_status,
            minutes_to_start=self.minutes_to_start,
            cfg=self.precision_cfg)
        if self.alert_veto_reason and base.status == "alerta":
            return Assessment(
                "cerca", "baja", base.quality - 0.02,
                [*base.reasons, self.alert_veto_reason],
                conservative_ev=base.conservative_ev)
        return base

    @property
    def status(self) -> str:
        return self.assessment.status

    @property
    def confidence(self) -> str:
        return self.assessment.confidence

    @property
    def reason_es(self) -> str:
        return self.assessment.reason_es

    @property
    def quality(self) -> float:
        return self.assessment.quality

    @property
    def conservative_ev(self) -> float:
        value = self.assessment.conservative_ev
        return self.ev if value is None else value


@dataclass
class StudyFixture:
    competition: str
    competition_id: str
    sport: str
    event: str
    team1: str
    team2: str
    start: datetime
    selections: list[StudySelection] = field(default_factory=list)
    props: list[StudyProp] = field(default_factory=list)
    props_seen: int = 0
    # Cobertura por tipo de prop en este partido y si se pudo
    # observar el libro de Winamax (sin libro no es «cero líneas»).
    prop_coverage: dict = field(default_factory=dict)
    prop_coverage_observed: bool = False
    notes: list[str] = field(default_factory=list)

    @property
    def best_ev(self) -> float | None:
        evs = [s.ev for s in self.selections] + [p.ev for p in self.props]
        return max(evs) if evs else None


@dataclass
class StudyResult:
    fixtures: list[StudyFixture] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    fixtures_seen: int = 0
    requests_used: int = 0
    budget_before: int = 0
    budget_after: int = 0
    budget_limit: int = 250
    effective_max_requests: int = 0
    ev_threshold: float = 0.03
    combinadas: list[CombinadaDoble] = field(default_factory=list)
    propline_tracked: int = 0
    propline_candidates: list = field(default_factory=list)
    propline_calls: int = 0
    pulsescore_fixtures: int = 0
    pulsescore_requests: int = 0
    combinada_min_odds: float = 1.50
    combinada_min_leg_probability: float = 0.65

    @property
    def all_selections(self) -> list[StudySelection]:
        # Ranking por calidad/precisión, no por EV bruto.
        rows = [s for f in self.fixtures for s in f.selections]
        return sorted(rows, key=lambda s: quality_sort_key(s.assessment),
                      reverse=True)

    @property
    def evaluations(self) -> list:
        """Todo lo evaluado en el estudio, para el registro completo.

        Registrar no envía alertas: el estudio sigue sin avisar de
        nada, solo deja constancia auditable de lo que miró.
        """
        return [*self.all_selections, *self.all_props]

    @property
    def prop_coverage(self) -> dict:
        """Cobertura de props agregada de los partidos NBA mirados."""
        merged: dict = {}
        for fixture in self.fixtures:
            if fixture.prop_coverage_observed:
                _merge_prop_coverage(merged, fixture.prop_coverage)
        return merged

    @property
    def basketball_fixtures_observed(self) -> int:
        return sum(f.prop_coverage_observed for f in self.fixtures)

    @property
    def all_props(self) -> list[StudyProp]:
        rows = [p for f in self.fixtures for p in f.props]
        return sorted(rows, key=lambda p: quality_sort_key(p.assessment),
                      reverse=True)


@dataclass
class ScanResult:
    alerts: list[Alert] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    fixtures_seen: int = 0
    fixtures_scanned: int = 0
    requests_used: int = 0
    budget_before: int = 0
    budget_after: int = 0
    budget_limit: int = 250
    effective_max_requests: int = 0
    winamax_props_seen: int = 0
    props_evaluated: int = 0
    # Fase 2: reparto por competición y cobertura de props por tipo.
    fixtures_by_competition_seen: dict = field(default_factory=dict)
    fixtures_by_competition_selected: dict = field(default_factory=dict)
    basketball_fixtures_scanned: int = 0
    prop_coverage: dict = field(default_factory=dict)
    # Selecciones de partido ya calculadas (sin peticiones extra) y
    # combinadas dobles derivadas; solo la mejor, si supera el
    # umbral, entra en alerts como una alerta más.
    selections: list[StudySelection] = field(default_factory=list)
    combinadas: list[CombinadaDoble] = field(default_factory=list)
    # Todo lo evaluado en el escaneo (incluye hándicap de fútbol y
    # props que no alertaron), para el registro completo.
    evaluations: list = field(default_factory=list)
    propline_tracked: int = 0
    propline_candidates: list = field(default_factory=list)
    propline_calls: int = 0
    pulsescore_fixtures: int = 0
    pulsescore_requests: int = 0


class OddsPapiScanner:
    def __init__(
        self,
        client: OddsPapiClient,
        *,
        cache_path: str | Path,
        catalog_ttl_days: int = 30,
        candidate_slug: str = "winamax.es",
        candidate_label: str = "Winamax ES",
        reference_slugs: tuple[str, ...] = ("pinnacle", "polymarket"),
        ev_threshold: float = 0.03,
        prop_context=None,  # EspnPropContext o compatible; None = sin props
        max_alerts_per_fixture: int = 5,
        fixtures_cache_path: str | Path | None = None,
        fixtures_cache_ttl_hours: float = 6,
        scans_per_day: int = 2,
        combinadas_enabled: bool = True,
        combinada_min_odds: float = 1.50,
        combinada_min_leg_probability: float = 0.65,
        combinada_top: int = 5,
        precision_cfg: PrecisionConfig | None = None,
        reference_weights: dict | None = None,
        devig_method: str = "shin",
        football_model=None,  # FootballShadowModel o compatible
        recent_fixture_ids: set[str] | None = None,
        propline_tracker=None,  # PropLineTracker o compatible; None = sin rastreo
        pulsescore_feed=None,  # PulseScorePropFeed; cuota real 5 mercados
        night_split_state_path: str | Path | None = None,
        uefa_reserve: int = UEFA_RESERVE_SLOTS,
        now: datetime | None = None,
    ) -> None:
        self.client = client
        self.cache_path = Path(cache_path)
        self.catalog_ttl_days = catalog_ttl_days
        # Caché de fixtures junto a la de catálogo si no se indica otra.
        self.fixtures_cache_path = (
            Path(fixtures_cache_path) if fixtures_cache_path
            else self.cache_path.parent / "fixtures.json")
        self.fixtures_cache_ttl_hours = fixtures_cache_ttl_hours
        self.scans_per_day = scans_per_day
        self.candidate_slug = candidate_slug
        self.candidate_label = candidate_label
        self.reference_slugs = reference_slugs
        self.ev_threshold = ev_threshold
        self.prop_context = prop_context
        self.max_alerts_per_fixture = max_alerts_per_fixture
        self.combinadas_enabled = combinadas_enabled
        self.combinada_min_odds = combinada_min_odds
        self.combinada_min_leg_probability = combinada_min_leg_probability
        self.combinada_top = combinada_top
        self.precision_cfg = precision_cfg or PrecisionConfig()
        self.reference_weights = reference_weights
        self.devig_method = devig_method
        self.football_model = football_model
        self.recent_fixture_ids = {str(x) for x in (recent_fixture_ids or set())}
        self.propline_tracker = propline_tracker
        self.pulsescore_feed = pulsescore_feed
        self._pulse_loaded = False
        self._pulse_evaluated_events: set = set()
        # Estado del reparto UEFA/NBA junto a la caché de fixtures.
        self.night_split_state_path = (
            Path(night_split_state_path) if night_split_state_path
            else self.fixtures_cache_path.parent / "night-split.json")
        self.uefa_reserve = uefa_reserve
        self.now = now or datetime.now(timezone.utc)
        self._catalog: dict | None = None
        # Referencias PropLine en sombra del rastreo de esta pasada
        # (mismo payload, cero llamadas extra).
        self._prop_consensus: dict = {}
        self._prop_milestones: dict = {}
        self._requests = 0
        self._max_requests: int | None = None
        self._notes: list[str] = []

    def _combined_reference(self, fair_by_ref: dict) -> tuple[dict, str]:
        """Referencia ponderada (Pinnacle manda) + etiqueta auditable."""
        combined = combine_references(fair_by_ref, self.reference_weights)
        from .core import DEFAULT_REFERENCE_WEIGHTS
        weights = dict(DEFAULT_REFERENCE_WEIGHTS)
        if self.reference_weights:
            weights.update(self.reference_weights)
        total = sum(max(0.0, weights.get(s, 0.0)) for s in fair_by_ref) or 1.0
        parts = []
        for slug in fair_by_ref:
            pct = max(0.0, weights.get(slug, 0.0)) / total
            label = _REFERENCE_LABELS.get(slug, slug)
            parts.append(f"{label} {pct:.0%}" if len(fair_by_ref) > 1
                         else label)
        reference_label = " + ".join(parts)
        if "polymarket" in fair_by_ref:
            reference_label += " (solo referencia)"
        return combined, reference_label

    def _combinadas(self, selections) -> list[CombinadaDoble]:
        if not self.combinadas_enabled:
            return []
        return find_combinadas(
            selections, min_combined_odds=self.combinada_min_odds,
            min_leg_probability=self.combinada_min_leg_probability,
            top=self.combinada_top, threshold=self.ev_threshold,
            precision_cfg=self.precision_cfg)

    # -- presupuesto por escaneo -------------------------------------------
    def _call(self, fn, *args, **kwargs):
        if (self._max_requests is not None
                and self._requests + 1 > self._max_requests):
            raise OddsPapiBudgetExceeded(
                f"Límite de peticiones del escaneo alcanzado "
                f"({self._max_requests}); se para sin gastar más.")
        self._requests += 1
        return fn(*args, **kwargs)

    # -- descubrimiento con caché -------------------------------------------
    def catalog(self) -> dict:
        if self._catalog is not None:
            return self._catalog
        cached = self._load_cache()
        if cached is not None:
            if cached.get("catalog_version") != CATALOG_VERSION:
                self._notes.append(
                    "Catálogo OddsPapi antiguo reutilizado en modo "
                    "degradado: evalúa los mercados acordados sin "
                    "gastar peticiones en redescubrirlo; la cobertura "
                    "fuera de alcance puede quedar incompleta.")
            self._catalog = cached
            return cached
        # Si solo caducó el catálogo, los torneos cacheados siguen
        # valiendo: refrescar mercados cuesta 1 petición, no 3.
        tournaments: dict[str, dict] = self._cached_tournaments()
        for sport_id in (() if tournaments else (10, 11)):
            for item in self._call(self.client.tournaments, sport_id) or []:
                if not isinstance(item, dict):
                    continue
                for comp_id, comp in COMPETITIONS.items():
                    if (comp["sport_id"] == sport_id
                            and item.get("tournamentSlug") == comp["slug"]
                            and item.get("categorySlug") == comp["category"]):
                        tournaments[comp_id] = {
                            "sport_id": sport_id,
                            "tournament_id": item.get("tournamentId"),
                            "slug": comp["slug"], "category": comp["category"],
                            "name": item.get("tournamentName"),
                        }
        missing = [c for c in COMPETITIONS if c not in tournaments]
        for comp_id in missing:
            comp = COMPETITIONS[comp_id]
            tournaments[comp_id] = {
                "sport_id": comp["sport_id"],
                "tournament_id": comp["tournament_id"],
                "slug": comp["slug"], "category": comp["category"],
                "name": comp["name"]}
        if missing:
            self._notes.append(
                "Torneos completados con IDs verificados sin gasto: "
                + ", ".join(missing))
        markets = {}
        for market in self._call(self.client.markets) or []:
            if isinstance(market, dict) and _relevant_market(market):
                markets[str(market["marketId"])] = {
                    "marketName": market.get("marketName"),
                    "marketType": market.get("marketType"),
                    "handicap": market.get("handicap"),
                    "period": market.get("period"),
                    "playerProp": bool(market.get("playerProp")),
                    "sportId": market.get("sportId"),
                    "outcomes": market.get("outcomes") or [],
                }
        catalog = {
            "catalog_version": CATALOG_VERSION,
            "fetched_at": self.now.isoformat(timespec="seconds"),
            "tournaments": tournaments,
            "markets": markets,
        }
        try:
            self.cache_path.parent.mkdir(parents=True, exist_ok=True)
            self.cache_path.write_text(
                json.dumps(catalog, ensure_ascii=False), encoding="utf-8")
        except OSError as exc:
            self._notes.append(f"No se pudo guardar la caché de catálogo: {exc}")
        self._catalog = catalog
        self._notes.append(
            f"Catálogo OddsPapi descargado y cacheado "
            f"({len(markets)} mercados útiles de {len(COMPETITIONS)} competiciones).")
        return catalog

    def _load_cache(self) -> dict | None:
        try:
            catalog = json.loads(self.cache_path.read_text(encoding="utf-8"))
            fetched = datetime.fromisoformat(catalog["fetched_at"])
        except (OSError, ValueError, KeyError, json.JSONDecodeError):
            return None
        if fetched.tzinfo is None:
            fetched = fetched.replace(tzinfo=timezone.utc)
        if self.now - fetched > timedelta(days=self.catalog_ttl_days):
            return None
        if catalog.get("catalog_version") not in (None, 1, CATALOG_VERSION):
            return None
        if not catalog.get("tournaments") or not catalog.get("markets"):
            return None
        # Competiciones añadidas tras cachear: completar con IDs
        # verificados sin gastar una petición de redescubrimiento.
        tournaments = catalog.setdefault("tournaments", {})
        for comp_id, comp in COMPETITIONS.items():
            tournaments.setdefault(comp_id, {
                "sport_id": comp["sport_id"],
                "tournament_id": comp["tournament_id"],
                "slug": comp["slug"], "category": comp["category"],
                "name": comp["name"]})
        return catalog

    def _cached_tournaments(self) -> dict:
        try:
            catalog = json.loads(self.cache_path.read_text(encoding="utf-8"))
            tournaments = catalog.get("tournaments") or {}
        except (OSError, ValueError, json.JSONDecodeError):
            return {}
        return tournaments if all(c in tournaments for c in COMPETITIONS) else {}

    def _propline_rank(self, fixtures, window_hours, result):
        """Preselección PropLine (fallo blando): puntuaciones por fixture."""
        if self.propline_tracker is None or not fixtures:
            return {}
        report = self.propline_tracker.rank_fixtures(
            fixtures, now=self.now, window_hours=window_hours)
        result.propline_tracked = report.tracked_total
        result.propline_candidates = report.candidates
        result.propline_calls = report.calls_used
        result._propline_report = report
        self._prop_consensus = getattr(report, "prop_consensus", {}) or {}
        self._prop_milestones = getattr(
            report, "prop_milestones", {}) or {}
        return report.fixture_scores

    def _propline_notes(self, result, chosen):
        report = getattr(result, "_propline_report", None)
        if report is None:
            return
        labels = [
            f"{f.get('participant1Name', '?')} vs "
            f"{f.get('participant2Name', '?')} "
            f"({COMPETITIONS[f['_competition_id']]['name']})"
            for f in chosen]
        names = {c: COMPETITIONS[c]["name"] for c in COMPETITIONS}
        result.notes.extend(format_tracking_notes(report, labels, names))

    # -- PulseScore: cuota real Winamax ES, 5 mercados -------------------
    def _pulse_load(self, result):
        """Foto PulseScore (1 petición, caché 3 h) o nota de fallo."""
        if self.pulsescore_feed is None or self._pulse_loaded:
            return
        self._pulse_loaded = True
        self.pulsescore_feed.load(now=self.now)
        result.pulsescore_requests = self.pulsescore_feed.spent
        if self.pulsescore_feed.error:
            result.notes.append(
                "PulseScore no disponible en esta pasada "
                f"({self.pulsescore_feed.error}); props solo con el "
                "feed OddsPapi (rebotes/triples).")
        elif self.pulsescore_feed.context:
            cov = self.pulsescore_feed.context.get(
                "coverage_active_markets", {})
            result.notes.append(
                "PulseScore Winamax ES: cuota real en los 5 mercados "
                f"(puntos {cov.get('points', 0)}, rebotes "
                f"{cov.get('rebounds', 0)}, asistencias "
                f"{cov.get('assists', 0)}, triples {cov.get('threes', 0)}, "
                f"PRA {cov.get('pra', 0)} mercados activos; "
                f"{self.pulsescore_feed.spent} petición(es)). "
                "Misma doble confirmación que OddsPapi.")
            comp_bf = self.pulsescore_feed.comparison_summary()
            if comp_bf and comp_bf.get("matched"):
                result.notes.append(
                    "Comparación Winamax ES vs Betfair (PulseScore, "
                    "solo referencia, sin apostar en Betfair): "
                    f"{comp_bf['matched']} líneas idénticas, Winamax "
                    f"paga más en {comp_bf['winamax_better']}, Betfair "
                    f"en {comp_bf['betfair_better']}, iguales "
                    f"{comp_bf['equal']}, diferencia mediana "
                    f"{comp_bf['median_diff']:+.2f}.")
            elif self.pulsescore_feed.betfair_error:
                result.notes.append(
                    "Betfair vía PulseScore no disponible en esta "
                    f"pasada ({self.pulsescore_feed.betfair_error}); "
                    "comparación omitida.")

    def _pulse_props(self, fixture, result):
        """Props PulseScore del partido o ([], {}) si no casa."""
        if self.pulsescore_feed is None:
            return [], {}
        self._pulse_load(result)
        if not self.pulsescore_feed.context:
            return [], {}
        start = fixture.get("_start")
        return self.pulsescore_feed.props_for_fixture(
            fixture.get("participant1Name", ""),
            fixture.get("participant2Name", ""),
            start if isinstance(start, datetime) else None,
            now=self.now)

    def _pulse_only_fixtures(self, window_hours, competition_ids):
        """Partidos NBA PulseScore aún no evaluados en esta pasada."""
        if self.pulsescore_feed is None or not self.pulsescore_feed.context:
            return []
        if competition_ids and "nba" not in competition_ids:
            return []
        fixtures = []
        for event in self.pulsescore_feed.events(
                now=self.now, window_hours=window_hours):
            key = (normalize_player_name(event["home"]),
                   normalize_player_name(event["away"]))
            if key in self._pulse_evaluated_events or \
                    (key[1], key[0]) in self._pulse_evaluated_events:
                continue
            fixtures.append({
                "fixtureId": f"pulsescore:{event['home']}|{event['away']}|"
                             f"{event['start'].isoformat()}",
                "participant1Name": event["home"],
                "participant2Name": event["away"],
                "_competition_id": "nba", "_start": event["start"],
                "_pulse_lines": event["lines"]})
        return fixtures

    # -- reparto UEFA/NBA de noches europeas -------------------------------
    def _canary_date(self) -> str:
        try:
            from zoneinfo import ZoneInfo
            return self.now.astimezone(
                ZoneInfo("Atlantic/Canary")).date().isoformat()
        except Exception:
            return self.now.date().isoformat()

    def _load_night_split(self) -> dict | None:
        """Estado de hoy (día canario) o None si no hay fase UEFA."""
        try:
            state = json.loads(self.night_split_state_path.read_text(
                encoding="utf-8"))
        except (OSError, ValueError, json.JSONDecodeError):
            return None
        if not isinstance(state, dict) \
                or state.get("date") != self._canary_date():
            return None
        return state

    def _save_night_split(self, state: dict) -> None:
        try:
            self.night_split_state_path.parent.mkdir(
                parents=True, exist_ok=True)
            self.night_split_state_path.write_text(
                json.dumps(state, ensure_ascii=False), encoding="utf-8")
        except OSError:
            pass  # sin estado, la fase noche usa su tope normal

    # -- escaneo -------------------------------------------------------------
    def scan(self, *, competition_ids: list[str] | None = None,
             window_hours: float = 48, max_fixtures: int = 4,
             max_requests: int = 6, apply_pacing: bool = True,
             phase: str | None = None) -> ScanResult:
        """Escaneo completo o una fase del reparto de noche europea.

        phase="uefa": solo Champions/Europa/Conference que empiezan
        en la ventana (la tanda de las 20:00 canarias), con los
        huecos reservados del tope de noche. phase="noche": el
        escaneo de las 21:15 con el tope de noche ya descontado de
        lo gastado en la fase UEFA de hoy y sin recomprar esos
        partidos. Sin phase, comportamiento de siempre. El total
        uefa+noche nunca supera el tope que daría el pacing a un
        único escaneo de noche.
        """
        result = ScanResult()
        self._pulse_evaluated_events = set()
        self._pulse_loaded = False
        budget = self.client.budget
        result.budget_before = budget.used_this_month() if budget else 0
        result.budget_limit = budget.monthly_limit if budget else 250
        self._requests = 0
        self._notes = result.notes
        effective = max_requests
        if apply_pacing:
            remaining = result.budget_limit - result.budget_before
            effective = pacing_cap(remaining, self.now.date(),
                                   self.scans_per_day, max_requests)
            if effective < max_requests:
                result.notes.append(
                    f"Tope por presupuesto: {effective} peticiones en este "
                    f"escaneo (quedan {remaining}/{result.budget_limit} "
                    f"para el resto del mes a {self.scans_per_day} "
                    "escaneos/día); se miran menos partidos.")
        # Reparto noche europea: el pacing de arriba da el tope de
        # la noche entera; cada fase se queda solo su parte.
        night_cap = effective
        split_state = self._load_night_split() if phase else None
        if phase == "uefa" and split_state \
                and split_state.get("uefa_done"):
            result.notes.append(
                "Fase UEFA de hoy ya ejecutada ("
                f"{split_state.get('uefa_used', 0)} peticiones); "
                "no se repite ni se gasta de nuevo.")
            result.effective_max_requests = 0
            result.budget_after = result.budget_before
            return result
        if phase == "uefa":
            competition_ids = list(UEFA_COMPETITION_IDS)
            effective = uefa_reserve_slots(night_cap, self.uefa_reserve)
            result.notes.append(
                f"Reparto noche europea: fase UEFA reserva {effective} "
                f"de {night_cap} peticiones del tope de noche; el "
                "resto queda para la fase noche de las 21:15.")
        elif phase == "noche" and split_state:
            uefa_used = int(split_state.get("uefa_used") or 0)
            stored_cap = int(split_state.get("night_cap") or night_cap)
            effective = min(effective, max(0, stored_cap - uefa_used))
            result.notes.append(
                f"Reparto noche europea: la fase UEFA gastó "
                f"{uefa_used} de {stored_cap} peticiones del tope de "
                f"noche; esta fase dispone de {effective}.")
        result.effective_max_requests = effective
        self._max_requests = effective
        chosen: list[dict] = []
        try:
            if effective <= 0:
                raise OddsPapiBudgetExceeded(
                    "Presupuesto mensual agotado para el ritmo de "
                    f"{self.scans_per_day} escaneos/día; escaneo omitido "
                    "sin gastar peticiones.")
            catalog = self.catalog()
            fixtures = self._fixtures(catalog, competition_ids, window_hours)
            result.fixtures_seen = len(fixtures)
            result.fixtures_by_competition_seen = _count_by_competition(
                fixtures)
            # Lo que quede tras fixtures manda sobre max_fixtures.
            # Reparto justo entre competiciones dentro del mismo
            # tope: inminente primero, luego rondas con rotación.
            odds_room = max(0, effective - self._requests)
            scores = self._propline_rank(fixtures, window_hours, result)
            chosen = _balanced_fixtures(
                fixtures, min(max_fixtures, odds_room), self.now,
                recent_ids=self.recent_fixture_ids, scores=scores)
            self._propline_notes(result, chosen)
            result.fixtures_by_competition_selected = \
                _count_by_competition(chosen)
            if fixtures:
                result.notes.append(
                    "Reparto de partidos: "
                    + _format_competition_counts(
                        result.fixtures_by_competition_selected)
                    + f" de {len(chosen)} mirados "
                    f"({len(fixtures)} en ventana: "
                    + _format_competition_counts(
                        result.fixtures_by_competition_seen) + ").")
            for fixture in chosen:
                if not self._scan_fixture(catalog, fixture, result):
                    break  # 429 o límite del escaneo: parar
        except OddsPapiBudgetExceeded as exc:
            result.notes.append(str(exc))
        except OddsPapiError as exc:
            result.notes.append(f"Escaneo interrumpido: {exc}")
        # PulseScore: partidos NBA que el reparto OddsPapi no eligió
        # también se evalúan (1 foto, 5 mercados, cuota real). En
        # fase UEFA no: esa reserva es solo fútbol europeo.
        if phase != "uefa":
            self._pulse_load(result)
            for fixture in self._pulse_only_fixtures(
                    window_hours, competition_ids):
                event = (f"{fixture['participant1Name']} vs "
                         f"{fixture['participant2Name']}")
                alerts = self._prop_alerts(
                    None, fixture, COMPETITIONS["nba"], event, {}, result)
                result.basketball_fixtures_scanned += 1
                result.pulsescore_fixtures += 1
                alerts.sort(key=lambda a: (a.quality or 0.0, a.ev),
                            reverse=True)
                result.alerts.extend(alerts[:self.max_alerts_per_fixture])
            if result.pulsescore_fixtures:
                result.notes.append(
                    f"PulseScore evaluó {result.pulsescore_fixtures} "
                    "partido(s) NBA extra que OddsPapi no miró, con "
                    "los 5 mercados y cuota real Winamax ES.")
        if phase == "uefa":
            if not result.fixtures_seen:
                result.notes.append(
                    "Sin partidos UEFA en la ventana de esta noche; "
                    "la fase noche conserva el resto del tope.")
            self._save_night_split({
                "date": self._canary_date(),
                "night_cap": night_cap,
                "uefa_used": self._requests,
                "uefa_fixtures_seen": result.fixtures_seen,
                "uefa_fixture_ids": [str(f.get("fixtureId"))
                                     for f in chosen],
                "uefa_done": True,
            })
        # Combinadas dobles desde las selecciones ya calculadas: cero
        # peticiones extra. Solo la mejor, y solo si supera el mismo
        # umbral que el resto, entra como alerta (una por escaneo
        # para no inundar); el contrato de aviso no cambia.
        if result.basketball_fixtures_scanned:
            result.notes.append(
                "Cobertura de props de "
                f"{self.candidate_label}: "
                + format_prop_coverage(result.prop_coverage) + ".")
        elif result.fixtures_scanned:
            result.notes.append(
                "Cobertura de props no observada: el reparto no "
                "incluyó ningún partido NBA con libro de "
                f"{self.candidate_label} en esta pasada.")
        result.combinadas = self._combinadas(result.selections)
        if result.combinadas and result.combinadas[0].status == "alerta":
            result.alerts.append(
                result.combinadas[0].to_alert(self.candidate_label))
        result.requests_used = self._requests
        result.budget_after = budget.used_this_month() if budget else 0
        result.alerts.sort(key=lambda a: (a.quality or 0.0, a.ev),
                           reverse=True)
        return result

    # -- estudio (todas las selecciones, no solo alertas) -------------------
    def study(self, *, competition_ids: list[str] | None = None,
              window_hours: float = 36, max_fixtures: int = 6,
              max_requests: int = 6) -> StudyResult:
        """Informe de estudio: EV de cada selección, ordenado.

        Mismo presupuesto y tope automático que scan() (siempre se
        aplica el pacing; max_requests solo puede bajar el objetivo).
        No registra alertas ni envía nada: es material de análisis.
        Los partidos se eligen repartiendo entre competiciones
        (round-robin por cercanía) para que el estudio mezcle fútbol
        y NBA en vez de quedarse solo con lo más inmediato.
        """
        self._pulse_evaluated_events = set()
        self._pulse_loaded = False
        result = StudyResult(
            ev_threshold=self.ev_threshold,
            combinada_min_odds=self.combinada_min_odds,
            combinada_min_leg_probability=(
                self.combinada_min_leg_probability))
        budget = self.client.budget
        result.budget_before = budget.used_this_month() if budget else 0
        result.budget_limit = budget.monthly_limit if budget else 250
        self._requests = 0
        self._notes = result.notes
        remaining = result.budget_limit - result.budget_before
        effective = pacing_cap(remaining, self.now.date(),
                               self.scans_per_day, max_requests)
        if effective < max_requests:
            result.notes.append(
                f"Tope por presupuesto: {effective} peticiones en este "
                f"estudio (quedan {remaining}/{result.budget_limit} "
                f"para el resto del mes a {self.scans_per_day} "
                "escaneos/día); se miran menos partidos.")
        result.effective_max_requests = effective
        self._max_requests = effective
        try:
            if effective <= 0:
                raise OddsPapiBudgetExceeded(
                    "Presupuesto mensual agotado para el ritmo de "
                    f"{self.scans_per_day} escaneos/día; estudio omitido "
                    "sin gastar peticiones.")
            catalog = self.catalog()
            fixtures = self._fixtures(catalog, competition_ids, window_hours)
            result.fixtures_seen = len(fixtures)
            odds_room = max(0, effective - self._requests)
            scores = self._propline_rank(fixtures, window_hours, result)
            ordered = _round_robin_fixtures(fixtures, scores=scores)
            # No repetir odds compradas hace poco si hay partidos
            # nuevos; última oportunidad sí puede repetirse.
            ordered.sort(key=lambda f: (
                str(f.get("fixtureId")) in self.recent_fixture_ids
                and (f["_start"] - self.now).total_seconds()
                > SCAN_LAST_CHANCE_HOURS * 3600))
            chosen = ordered[:min(max_fixtures, odds_room)]
            self._propline_notes(result, chosen)
            for fixture in chosen:
                if not self._study_fixture(catalog, fixture, result):
                    break  # 429 o límite: parar
        except OddsPapiBudgetExceeded as exc:
            result.notes.append(str(exc))
        except OddsPapiError as exc:
            result.notes.append(f"Estudio interrumpido: {exc}")
        self._pulse_load(result)
        for fixture in self._pulse_only_fixtures(
                window_hours, competition_ids):
            event = (f"{fixture['participant1Name']} vs "
                     f"{fixture['participant2Name']}")
            study_fixture = StudyFixture(
                competition="NBA", competition_id="nba",
                sport="basketball", event=event,
                team1=fixture["participant1Name"],
                team2=fixture["participant2Name"],
                start=fixture["_start"])
            (study_fixture.props, study_fixture.props_seen,
             study_fixture.prop_coverage) = self._prop_studies(
                None, fixture, COMPETITIONS["nba"], event, {},
                study_fixture.notes, result=result)
            study_fixture.prop_coverage_observed = True
            study_fixture.notes.append(
                "Props con cuota real Winamax ES vía PulseScore "
                "(5 mercados); mercados de partido no comparados "
                "en este partido (sin gasto OddsPapi).")
            result.fixtures.append(study_fixture)
            result.pulsescore_fixtures += 1
        if result.pulsescore_fixtures:
            result.notes.append(
                f"PulseScore añadió {result.pulsescore_fixtures} "
                "partido(s) NBA al estudio con los 5 mercados.")
        result.combinadas = self._combinadas(result.all_selections)
        result.requests_used = self._requests
        result.budget_after = budget.used_this_month() if budget else 0
        return result

    def _study_fixture(self, catalog, fixture, result: StudyResult) -> bool:
        comp = COMPETITIONS[fixture["_competition_id"]]
        team1 = fixture.get("participant1Name", "?")
        team2 = fixture.get("participant2Name", "?")
        event = f"{team1} vs {team2}"
        study_fixture = StudyFixture(
            competition=comp["name"],
            competition_id=fixture["_competition_id"],
            sport=comp["sport"], event=event, team1=team1, team2=team2,
            start=fixture["_start"])
        try:
            payload = self._call(self.client.odds, fixture["fixtureId"])
        except OddsPapiBudgetExceeded as exc:
            result.notes.append(str(exc))
            return False
        except OddsPapiError as exc:
            if "429" in str(exc):
                result.notes.append(f"{exc} Estudio detenido.")
                return False
            if "403" in str(exc):
                study_fixture.notes.append(
                    "HTTP 403 (directo no incluido en el plan gratuito o "
                    "partido empezado); se salta sin reintentar.")
            else:
                study_fixture.notes.append(str(exc))
            result.fixtures.append(study_fixture)
            return True
        books = (payload or {}).get("bookmakerOdds") or {}
        candidate = _active_book(books.get(self.candidate_slug))
        references = {
            slug: markets for slug in self.reference_slugs
            if (markets := _active_book(books.get(slug))) is not None
        }
        if candidate is None:
            study_fixture.notes.append(
                f"Sin cuotas activas de {self.candidate_label} en "
                "OddsPapi; props vía PulseScore si trae el partido.")
            if comp["sport"] == "basketball":
                (study_fixture.props, study_fixture.props_seen,
                 study_fixture.prop_coverage) = self._prop_studies(
                    catalog, fixture, comp, event, {},
                    study_fixture.notes, result=result)
                study_fixture.prop_coverage_observed = True
        else:
            if not references:
                study_fixture.notes.append(
                    "Sin referencias sharp activas "
                    f"({'/'.join(self.reference_slugs)}); los mercados "
                    "de partido no se comparan (las props sí se "
                    "estudian: no dependen de la referencia sharp).")
            else:
                study_fixture.selections = self._match_selections(
                    catalog, fixture, comp, event, candidate, references)
            (study_fixture.props, study_fixture.props_seen,
             study_fixture.prop_coverage) = self._prop_studies(
                catalog, fixture, comp, event, candidate,
                study_fixture.notes, result=result)
            study_fixture.prop_coverage_observed = (
                comp["sport"] == "basketball")
        result.fixtures.append(study_fixture)
        return True

    def _match_selections(self, catalog, fixture, comp, event,
                          candidate, references: dict, *,
                          include_football_spreads: bool = False
                          ) -> list[StudySelection]:
        """Todas las selecciones comparables con su EV (no solo alertas)."""
        selections: list[StudySelection] = []
        team1 = fixture.get("participant1Name", "Equipo 1")
        team2 = fixture.get("participant2Name", "Equipo 2")
        for market_id, cand_market in candidate.items():
            info = catalog["markets"].get(str(market_id))
            if info is None or info["playerProp"]:
                continue
            ref_markets = {
                slug: markets[market_id]
                for slug, markets in references.items()
                if market_id in markets
            }
            if not ref_markets:
                continue
            if not _market_wanted(comp["sport"], info, cand_market,
                                  *ref_markets.values()):
                continue
            # Estudio de fútbol: mercados principales (1X2, totales
            # 1,5/2,5/3,5, ambos marcan). El hándicap asiático trae
            # muchas líneas correlacionadas y ensucia el informe; el
            # escaneo sí lo evalúa (alertas y registro completo).
            if (comp["sport"] == "football"
                    and info["marketType"] == "spreads"
                    and not include_football_spreads):
                continue
            cand = _outcome_prices(info, cand_market)
            if cand is None:
                continue
            fair_by_ref: dict[str, dict[str, float]] = {}
            raw_by_ref: dict[str, dict[str, float]] = {}
            for slug, ref_market in ref_markets.items():
                ref = _outcome_prices(info, ref_market)
                if ref is not None:
                    fair_by_ref[slug] = devig(ref, method=self.devig_method)
                    raw_by_ref[slug] = ref
            if not fair_by_ref:
                continue
            combined, reference_label = self._combined_reference(fair_by_ref)
            label, outcome_labels = _market_labels(info, team1, team2)
            start = fixture.get("_start")
            minutes_to_start = (
                (start - self.now).total_seconds() / 60.0
                if isinstance(start, datetime) else None)
            for outcome, odds in cand.items():
                fair = combined[outcome]
                model_probability = None
                if (self.football_model is not None
                        and comp["sport"] == "football"
                        and _market_family(info) in
                        ("totals", "both_teams_score")):
                    try:
                        model_probability = self.football_model.probability(
                            competition_id=fixture.get(
                                "_competition_id", ""),
                            home_team=team1, away_team=team2,
                            market_family=_market_family(info),
                            outcome=outcome_labels[outcome],
                            start_time=start if isinstance(
                                start, datetime) else None)
                    except Exception:
                        model_probability = None  # fallar abierto
                ref_probs = [fair_ref[outcome]
                             for fair_ref in fair_by_ref.values()]
                selections.append(StudySelection(
                    competition=comp["name"], event=event, market=label,
                    outcome=outcome_labels[outcome], odds=float(odds),
                    fair_probability=fair,
                    ev=expected_value(fair, odds),
                    reference=reference_label,
                    threshold=self.ev_threshold,
                    fixture_id=str(fixture.get("fixtureId") or ""),
                    reference_count=len(fair_by_ref),
                    reference_spread=(max(ref_probs) - min(ref_probs)
                                      if len(ref_probs) > 1 else None),
                    minutes_to_start=minutes_to_start,
                    sport=comp["sport"],
                    competition_id=fixture.get("_competition_id", ""),
                    start_time=start if isinstance(start, datetime) else None,
                    market_family=_market_family(info),
                    reference_odds={
                        slug: float(raw[outcome])
                        for slug, raw in raw_by_ref.items()
                        if outcome in raw},
                    model_probability=model_probability,
                    precision_cfg=self.precision_cfg))
        selections.sort(key=lambda s: quality_sort_key(s.assessment),
                        reverse=True)
        # Alternas: conservar mejores 6 lados por familia (3 líneas)
        # para no inundar panel/registro con correlacionadas.
        kept: list[StudySelection] = []
        per_family: dict[str, int] = {}
        for sel in selections:
            family = sel.market_family or sel.market
            if per_family.get(family, 0) >= 6:
                continue
            per_family[family] = per_family.get(family, 0) + 1
            kept.append(sel)
        return kept

    def _study_prop_row(self, prop, side, p_raw, p_push, projection,
                        expected_minutes, injury, row, event, fixture,
                        market_probs, rate_cache):
        stat = prop["stat"]
        odds = float(prop["odds"][side])
        word = "Más" if side == "over" else "Menos"
        key = (prop["player"], stat, float(prop["line"]))
        if key not in rate_cache:
            try:
                rate_cache[key] = self.prop_context.hit_rate_data(
                    row, stat, prop["line"])
            except Exception:
                rate_cache[key] = None
        rate = rate_cache[key]
        hit = rate.describe_es(side) if rate else None
        freq20, sample20 = _frequency(rate, side, 20)
        freq10, _ = _frequency(rate, side, 10)
        # Frecuencia = confirmación separada en precision.py; no
        # encoger también hacia ella (doble conteo). Milestone sin
        # lado contrario: sin prior de mercado, encoge hacia 0,5.
        p_win = shrink_probability(p_raw, market_p=market_probs.get(side))
        start = fixture.get("_start")
        return StudyProp(
            player=prop["player"], stat=stat,
            stat_label=STAT_LABELS_ES[stat], line=prop["line"],
            side=side,
            outcome=(f"{word} de {_fmt_num(prop['line'])} "
                     f"{STAT_UNIT_ES[stat]}"),
            odds=odds, projection_mean=projection.mean,
            probability=p_win,
            ev=prop_expected_value(p_win, p_push, odds),
            hit_rate=hit, threshold=self.ev_threshold,
            frequency_20=freq20, frequency_10=freq10,
            sample_20=sample20, minutes=expected_minutes,
            injury_status=injury, raw_probability=p_raw,
            raw_ev=prop_expected_value(p_raw, p_push, odds),
            team=row.get("team") or "",
            projection_sd=projection.sd,
            fixture_id=str(fixture.get("fixtureId") or ""),
            competition="NBA", competition_id="nba",
            sport="basketball", event=event,
            start_time=start if isinstance(start, datetime) else None,
            minutes_to_start=(
                (start - self.now).total_seconds() / 60.0
                if isinstance(start, datetime) else None),
            odds_source=prop.get("source", "oddspapi"),
            betfair_odds=(prop.get("betfair_odds") or {}).get(side),
            precision_cfg=self.precision_cfg)

    def _team_context(self):
        """Foto DunkAPI (ritmo/defensa) si es fresca; si no, {}.

        Antes el contexto existía en data/ pero la proyección lo
        ignoraba (factores 1,0). Foto >36 h no se usa: contexto
        viejo es peor que ninguno.
        """
        if hasattr(self, "_team_context_cache"):
            return self._team_context_cache
        teams = {}
        try:
            path = Path(__file__).resolve().parent.parent / \
                "data" / "dunkapi-contexto.json"
            payload = json.loads(path.read_text(encoding="utf-8"))
            generated = datetime.fromisoformat(
                str(payload.get("generated_at")).replace("Z", "+00:00"))
            age_h = (self.now - generated).total_seconds() / 3600.0
            if age_h <= 36:
                for team in payload.get("team_stats") or []:
                    teams[normalize_player_name(
                        team.get("display_name", ""))] = team
                    teams[str(team.get("abbrev", "")).lower()] = team
                # DunkAPI dice «LA Clippers» y PulseScore/OddsPapi
                # «Los Angeles Clippers»: sin alias el contexto v2
                # de ese partido quedaba en 1,0 en silencio.
                if "la clippers" in teams:
                    teams.setdefault("los angeles clippers",
                                     teams["la clippers"])
        except Exception:
            teams = {}
        self._team_context_cache = teams
        return teams

    def _prop_context_for(self, fixture, row, stat, recent_games):
        teams = self._team_context()
        home_name = fixture.get("participant1Name", "")
        away_name = fixture.get("participant2Name", "")
        home = teams.get(normalize_player_name(home_name))
        away = teams.get(normalize_player_name(away_name))
        if away is None and normalize_player_name(away_name) == \
                "los angeles clippers":
            away = teams.get("la clippers")
        player_team = str(row.get("team") or "")
        is_home = None
        opponent = None
        if player_team:
            key = normalize_player_name(player_team)
            if home and (key == normalize_player_name(home_name)
                         or player_team.lower()
                         == str(home.get("abbrev", "")).lower()):
                is_home, opponent = True, away
            elif away and (key == normalize_player_name(away_name)
                           or player_team.lower()
                           == str(away.get("abbrev", "")).lower()):
                is_home, opponent = False, home
        game_pace = league_pace = opponent_factor = None
        if home and away and teams:
            unique = {id(t): t for t in teams.values()}
            league_pace = statistics.fmean(
                t["pace"] for t in unique.values() if t.get("pace"))
            game_pace = statistics.fmean(
                [home["pace"], away["pace"]])
            if opponent and stat in ("player_points", "player_threes",
                                     "player_points_rebounds_assists"):
                league_def = statistics.fmean(
                    t["def_rating"] for t in unique.values()
                    if t.get("def_rating"))
                if opponent.get("def_rating") and league_def:
                    opponent_factor = opponent["def_rating"] / league_def
        rest_days = None
        start = fixture.get("_start")
        if recent_games and isinstance(start, datetime):
            try:
                last = datetime.fromisoformat(
                    str(recent_games[-1].get("date")).replace(
                        "Z", "+00:00"))
                rest_days = max(0, (start.date() - last.date()).days - 1)
            except Exception:
                rest_days = None
        return PropContext(
            game_pace=game_pace, league_pace=league_pace or 100.0,
            opponent_factor=opponent_factor, is_home=is_home,
            rest_days=rest_days)

    def _prop_studies(self, catalog, fixture, comp, event, candidate,
                      notes: list[str], result=None
                      ) -> tuple[list[StudyProp], int, dict]:
        """Props activas de Winamax ES con proyección, EV y frecuencia.

        Devuelve también la cobertura por tipo: líneas vistas,
        activas y evaluadas de los cinco mercados acordados y de
        cualquier otro tipo que traiga el feed (ese resto se cuenta,
        no se evalúa). Sin línea activa se dice, no desaparece.
        """
        if comp["sport"] != "basketball":
            return [], 0, {}
        self._pulse_evaluated_events.add((
            normalize_player_name(fixture.get("participant1Name", "")),
            normalize_player_name(fixture.get("participant2Name", ""))))
        props, coverage = ([], _empty_prop_coverage()) if not candidate \
            else _prop_feed(catalog, candidate)
        for prop in props:
            prop.setdefault("source", "oddspapi")
        # PulseScore: los 5 mercados con cuota real. Si trae el
        # partido, su cobertura manda (OddsPapi solo ve rebotes/
        # triples) y sus cuotas sustituyen a las duplicadas.
        if result is not None:
            pulse_props, pulse_coverage = self._pulse_props(fixture, result)
        elif fixture.get("_pulse_lines") and self.pulsescore_feed:
            pulse_props, pulse_coverage = \
                self.pulsescore_feed.props_for_event(fixture["_pulse_lines"])
        else:
            pulse_props, pulse_coverage = [], {}
        if pulse_props:
            merged = {}
            for prop in [*props, *pulse_props]:
                key = (normalize_player_name(prop["player"]),
                       prop["stat"], float(prop["line"]))
                current = merged.get(key)
                if current is None:
                    merged[key] = dict(prop, odds=dict(prop["odds"]))
                    continue
                # Two-way manda sobre milestone; PulseScore manda
                # sobre OddsPapi en el mismo lado (foto completa).
                for side, odds in prop["odds"].items():
                    if side not in current["odds"] or \
                            prop.get("source") == "pulsescore":
                        current["odds"][side] = odds
                        if prop.get("source") == "pulsescore":
                            current["source"] = "pulsescore"
                current["milestone"] = bool(
                    current.get("milestone") and prop.get("milestone"))
                for _side, _odds in (prop.get("betfair_odds")
                                     or {}).items():
                    current.setdefault("betfair_odds", {})[_side] = _odds
            props = list(merged.values())
            for stat, entry in pulse_coverage.items():
                entry.setdefault("label", PROP_COVERAGE_LABELS.get(stat, stat))
            coverage = {**_empty_prop_coverage(), **pulse_coverage}
            # Tipos fuera de alcance que solo vio OddsPapi se cuentan.
            for key, entry in list(coverage.items()):
                pass
        if not props:
            notes.append(
                f"{self.candidate_label} no trae props de jugador activas "
                "de los mercados acordados en los feeds (OddsPapi/"
                "PulseScore) para este partido; sin líneas que "
                "estudiar (no se inventan). Cobertura: "
                + format_prop_coverage(coverage) + ".")
            return [], 0, coverage
        if self.prop_context is None:
            notes.append(
                f"{len(props)} props activas de {self.candidate_label}, "
                "pero sin fuente de estadísticas de jugador conectada.")
            return [], len(props), coverage
        rows: list[StudyProp] = []
        dropped: dict[str, int] = {}
        _stats_cache: dict = {}
        _projection_cache: dict = {}
        _rate_cache: dict = {}
        if hasattr(self.prop_context, "prefetch_gamelogs"):
            try:
                self.prop_context.prefetch_gamelogs(
                    [p["player"] for p in props])
            except Exception:
                pass
        for prop in props:
            try:
                if prop["player"] not in _stats_cache:
                    _stats_cache[prop["player"]] = \
                        self.prop_context.player_stats(prop["player"])
                row = _stats_cache[prop["player"]]
            except Exception as exc:  # ESPN caído: contexto, no tumbar
                notes.append(f"Estadísticas ESPN no disponibles: {exc}")
                break
            if not row or not row.get("minutes"):
                reason = (getattr(self.prop_context,
                                  "last_lookup_reason", None)
                          or "sin minutos ESPN")
                dropped[reason] = dropped.get(reason, 0) + 1
                coverage[prop["stat"]].setdefault(
                    "dropped_reasons", {})[reason] = coverage[
                        prop["stat"]].setdefault(
                            "dropped_reasons", {}).get(reason, 0) + 1
                continue
            stat = prop["stat"]
            if stat == "player_points_rebounds_assists":
                recent = sum(row.get(f) or 0 for f in
                             ("points", "rebounds", "assists"))
            else:
                recent = row.get(_STAT_FIELD[stat])
            if recent is None:
                dropped["estadística ausente en ESPN"] = dropped.get(
                    "estadística ausente en ESPN", 0) + 1
                continue
            # Mejora 2: proyección con forma reciente + temporada,
            # dispersión real del gamelog, minutos recientes
            # encogidos hacia la temporada y parte de lesiones.
            season_mean = float(recent)
            season_minutes = float(row["minutes"])
            _proj_key = (prop["player"], stat)
            if _proj_key in _projection_cache:
                projection, expected_minutes, injury = \
                    _projection_cache[_proj_key]
                p_over, p_under, p_push = calibrated_probabilities(
                    projection.mean, projection.sd, prop["line"], stat)
                # salta al cálculo de lados reutilizando proyección
                market_probs = {}
                try:
                    if set(prop["odds"]) == {"over", "under"}:
                        market_probs = devig(
                            {"over": float(prop["odds"]["over"]),
                             "under": float(prop["odds"]["under"])},
                            method=self.devig_method)
                except Exception:
                    market_probs = {}
                for side, p_raw in (("over", p_over), ("under", p_under)):
                    if side not in prop["odds"] or not 0.0 < p_raw < 1.0:
                        continue
                    rows.append(self._study_prop_row(
                        prop, side, p_raw, p_push, projection,
                        expected_minutes, injury, row, event, fixture,
                        market_probs, _rate_cache))
                continue
            recent_games = []
            if hasattr(self.prop_context, "recent_values"):
                try:
                    recent_games = self.prop_context.recent_values(
                        row, stat) or []
                except Exception:
                    recent_games = []
            injury = None
            if hasattr(self.prop_context, "injury_status"):
                try:
                    injury = self.prop_context.injury_status(prop["player"])
                except Exception:
                    injury = None
            # Modelo v2 (auditoría 2026-12-18): tasa/minuto con
            # decaimiento encogida a temporada, minutos EWMA,
            # dispersión residual + incertidumbre de minutos y
            # contexto real rival/ritmo/localía/descanso encogido.
            context = self._prop_context_for(
                fixture, row, stat, recent_games)
            projection, expected_minutes = project_prop_v2(
                stat=stat, season_mean=season_mean,
                season_minutes=season_minutes,
                recent_games=recent_games, context=context,
                injury=injury)
            _projection_cache[_proj_key] = (
                projection, expected_minutes, injury)
            p_over, p_under, p_push = calibrated_probabilities(
                projection.mean, projection.sd, prop["line"], stat)
            # Probabilidad justa del propio mercado de la prop
            # (de-vig Shin más/menos): prior para encoger el modelo.
            market_probs = {}
            try:
                if set(prop["odds"]) == {"over", "under"}:
                    market_probs = devig(
                        {"over": float(prop["odds"]["over"]),
                         "under": float(prop["odds"]["under"])},
                        method=self.devig_method)
            except Exception:
                market_probs = {}
            for side, p_raw in (("over", p_over), ("under", p_under)):
                if side not in prop["odds"] or not 0.0 < p_raw < 1.0:
                    continue
                rows.append(self._study_prop_row(
                    prop, side, p_raw, p_push, projection,
                    expected_minutes, injury, row, event, fixture,
                    market_probs, _rate_cache))
        rows.sort(key=lambda p: quality_sort_key(p.assessment),
                  reverse=True)
        # Confirmación externa: contraste con el consenso PropLine
        # del mismo payload de rastreo. La clasificación es en
        # sombra; solo el veredicto «contradice» veta una alerta
        # ya clasificada (abajo). Sin rastreo PropLine no hay veto.
        if self._prop_consensus or self._prop_milestones:
            for row in rows:
                external = external_reference_for_prop(
                    self._prop_consensus, self._prop_milestones,
                    player=row.player, stat=row.stat, line=row.line,
                    side=row.side)
                row.external_shadow = classify_shadow_external(
                    status=row.status,
                    conservative_ev=row.conservative_ev,
                    odds=row.odds, stat=row.stat, side=row.side,
                    line=row.line, reasons=row.assessment.reasons,
                    external=external)
            summary = shadow_summary_es(
                [r.external_shadow for r in rows if r.external_shadow])
            if summary:
                notes.append(summary)
            # Con los 5 mercados PulseScore el volumen se multiplica
            # (~1.200 líneas): si el consenso externo PropLine
            # contradice la cuota (EV externo < -3 %), no es alerta.
            # Es subir el listón donde la auditoría lo pidió, no
            # bajarlo: modelo+frecuencia no son independientes.
            for row in rows:
                if row.status == "alerta" and row.external_shadow \
                        and row.external_shadow.get("verdict") == "contradice":
                    row.alert_veto_reason = (
                        "el consenso externo PropLine contradice la "
                        f"cuota (EV externo "
                        f"{row.external_shadow.get('external_ev', 0):+.1%}): "
                        "queda en observación")
        # Una alerta por jugador+estadística en evaluaciones/panel:
        # líneas correlacionadas de la misma señal no se multiplican.
        _seen_alert: set = set()
        for row in rows:
            if row.status != "alerta":
                continue
            _key = (normalize_player_name(row.player), row.stat)
            if _key in _seen_alert:
                row.alert_veto_reason = (
                    "línea correlacionada con otra alerta del mismo "
                    "jugador y estadística: manda la de mayor calidad")
            else:
                _seen_alert.add(_key)
        evaluated_lines: dict[str, set] = {}
        for row in rows:
            evaluated_lines.setdefault(row.stat, set()).add(
                (row.player, row.line))
            coverage[row.stat]["evaluated_sides"] += 1
        for stat, lines in evaluated_lines.items():
            coverage[stat]["evaluated_lines"] = len(lines)
        if dropped:
            notes.append(
                "Líneas de props activas no evaluadas: "
                + ", ".join(f"{n} por {r}" for r, n in
                            sorted(dropped.items())) + ".")
        return rows, len(props), coverage

    def _fixtures(self, catalog, competition_ids, window_hours) -> list[dict]:
        ids = competition_ids or list(COMPETITIONS)
        start = self.now
        end = start + timedelta(hours=window_hours)
        # /fixtures exige from/to (máx. 10 días); se filtra la ventana exacta.
        # Rango fijo de petición: mañana/noche/estudio comparten la
        # misma caché aunque pidan ventanas distintas.
        from_date = start.date().isoformat()
        to_date = (start.date() + timedelta(days=4)).isoformat()
        # Una petición por deporte (sportId), no por competición:
        # verificado en vivo que devuelve tournamentId para filtrar.
        by_sport: dict[int, dict[int, str]] = {}
        for comp_id in ids:
            comp = catalog["tournaments"][comp_id]
            by_sport.setdefault(comp["sport_id"], {})[
                comp["tournament_id"]] = comp_id
        fixtures: list[dict] = []
        for sport_id, tournament_to_comp in sorted(by_sport.items()):
            items = self._fixtures_for_sport(
                sport_id, tournament_to_comp, from_date, to_date)
            for item in items:
                if not item.get("hasOdds"):
                    continue
                if item.get("statusName") not in (None, "Upcoming"):
                    continue  # empezado: el plan gratuito no da directo
                start_time = _parse_time(item.get("startTime"))
                if start_time is None or not (start < start_time <= end):
                    continue
                item = dict(item)
                item["_start"] = start_time
                fixtures.append(item)
        fixtures.sort(key=lambda f: f["_start"])
        return fixtures

    def _fixtures_for_sport(self, sport_id, tournament_to_comp,
                            from_date, to_date) -> list[dict]:
        """Fixtures de nuestras competiciones de un deporte (con caché).

        Caché TTL configurable (6 h): el segundo escaneo del día
        reutiliza la lista si cubre el rango pedido y gasta solo en
        /odds. Se cachean solo los fixtures de nuestras competiciones.
        """
        cached = self._load_fixtures_cache(sport_id, from_date, to_date, set(tournament_to_comp.values()))
        if cached is not None:
            self._notes.append(
                f"Fixtures sportId {sport_id} desde caché "
                f"(<{self.fixtures_cache_ttl_hours:g} h), sin gastar petición.")
            return [dict(f) for f in cached
                    if f.get("_competition_id") in tournament_to_comp.values()]
        try:
            payload = self._call(
                self.client.fixtures, sportId=sport_id,
                **{"from": from_date, "to": to_date})
        except OddsPapiBudgetExceeded:
            raise
        except OddsPapiError as exc:
            self._notes.append(
                f"Fixtures sportId {sport_id} no disponibles ({exc})")
            return []
        items = []
        for item in payload or []:
            if not isinstance(item, dict):
                continue
            comp_id = tournament_to_comp.get(item.get("tournamentId"))
            if comp_id is None:
                continue  # otra competición del mismo deporte
            item = dict(item)
            item["_competition_id"] = comp_id
            items.append(item)
        self._save_fixtures_cache(
            sport_id, from_date, to_date, items,
            competition_ids=set(tournament_to_comp.values()))
        return items

    def _load_fixtures_cache(self, sport_id, from_date, to_date, competition_ids=None):
        try:
            data = json.loads(
                self.fixtures_cache_path.read_text(encoding="utf-8"))
            entry = data[str(sport_id)]
            fetched = datetime.fromisoformat(entry["fetched_at"])
        except (OSError, ValueError, KeyError, TypeError,
                json.JSONDecodeError):
            return None
        if fetched.tzinfo is None:
            fetched = fetched.replace(tzinfo=timezone.utc)
        if self.now - fetched > timedelta(
                hours=self.fixtures_cache_ttl_hours):
            return None
        # Solo sirve si el rango cacheado cubre el pedido.
        if entry.get("from", "9999") > from_date or entry.get("to", "") < to_date:
            return None
        items = entry.get("fixtures")
        if competition_ids is not None:
            covered = entry.get("competitions")
            if covered is None:
                # Caché antigua sin lista de competiciones (anterior a
                # guardar ese campo): se deduce de los fixtures que
                # trae. Si cubre lo pedido (p. ej. NBA), reutilizarla
                # ahorra una petición; si falta alguna competición
                # nueva, se descarta y se descarga fresca.
                covered = {f.get("_competition_id") for f in items or []
                           if isinstance(f, dict)}
            # Vale si cubre lo pedido aunque traiga más (p. ej. la
            # caché de la mañana sirve a la fase UEFA, que pide
            # solo tres competiciones: no gastar en redescubrir).
            if not set(competition_ids) <= set(covered):
                return None
        return items if isinstance(items, list) else None

    def _save_fixtures_cache(self, sport_id, from_date, to_date, items,
                             competition_ids=None):
        try:
            try:
                data = json.loads(
                    self.fixtures_cache_path.read_text(encoding="utf-8"))
                if not isinstance(data, dict):
                    data = {}
            except (OSError, json.JSONDecodeError):
                data = {}
            data[str(sport_id)] = {
                "fetched_at": self.now.isoformat(timespec="seconds"),
                "from": from_date, "to": to_date, "fixtures": items,
                # Solo lo pedido de verdad: una foto solo-UEFA no
                # debe hacerse pasar por cobertura de todo el fútbol.
                "competitions": sorted(competition_ids or {
                    f.get("_competition_id") for f in items}),
            }
            self.fixtures_cache_path.parent.mkdir(parents=True, exist_ok=True)
            self.fixtures_cache_path.write_text(
                json.dumps(data, ensure_ascii=False), encoding="utf-8")
        except OSError as exc:
            self._notes.append(f"No se pudo guardar la caché de fixtures: {exc}")

    def _scan_fixture(self, catalog, fixture, result: ScanResult) -> bool:
        """True = seguir escaneando; False = parar (429/límite)."""
        comp = COMPETITIONS[fixture["_competition_id"]]
        event = (f"{fixture.get('participant1Name', '?')} vs "
                 f"{fixture.get('participant2Name', '?')}")
        try:
            payload = self._call(self.client.odds, fixture["fixtureId"])
        except OddsPapiBudgetExceeded as exc:
            result.notes.append(str(exc))
            return False
        except OddsPapiError as exc:
            if "429" in str(exc):
                result.notes.append(f"{exc} Escaneo detenido.")
                return False
            if "403" in str(exc):
                result.notes.append(
                    f"{comp['name']} · {event}: HTTP 403 (directo no "
                    "incluido en el plan gratuito o partido empezado); "
                    "se salta sin reintentar.")
            else:
                result.notes.append(f"{comp['name']} · {event}: {exc}")
            return True
        result.fixtures_scanned += 1
        books = (payload or {}).get("bookmakerOdds") or {}
        candidate = _active_book(books.get(self.candidate_slug))
        references = {
            slug: markets for slug in self.reference_slugs
            if (markets := _active_book(books.get(slug))) is not None
        }
        if candidate is None:
            result.notes.append(
                f"{comp['name']} · {event}: sin cuotas activas de "
                f"{self.candidate_label} en OddsPapi.")
            if comp["sport"] == "basketball":
                result.basketball_fixtures_scanned += 1
                alerts = self._prop_alerts(
                    catalog, fixture, comp, event, {}, result)
                alerts.sort(key=lambda a: (a.quality or 0.0, a.ev),
                            reverse=True)
                result.alerts.extend(alerts[:self.max_alerts_per_fixture])
            return True
        if comp["sport"] == "basketball":
            result.basketball_fixtures_scanned += 1
        if not references:
            result.notes.append(
                f"{comp['name']} · {event}: sin referencias sharp activas "
                f"({'/'.join(self.reference_slugs)}); los mercados de "
                "partido no se comparan (las props NBA sí se evalúan).")
            alerts = self._prop_alerts(catalog, fixture, comp, event,
                                       candidate, result)
            alerts.sort(key=lambda a: (a.quality or 0.0, a.ev),
                        reverse=True)
            result.alerts.extend(alerts[: self.max_alerts_per_fixture])
            return True
        # Mismo payload, sin peticiones extra: todo lo evaluado va
        # al registro completo (incluido el hándicap de fútbol);
        # las combinadas dobles siguen usando solo mercados
        # principales, como en el estudio. Las alertas salen de
        # estas selecciones ya clasificadas (referencia ponderada
        # Shin + veto del modelo de goles), sin recalcular.
        evaluated = self._match_selections(
            catalog, fixture, comp, event, candidate, references,
            include_football_spreads=True)
        alerts = _cap_alerts_per_family([
            s.to_alert(self.candidate_label) for s in evaluated
            if s.status == "alerta"])
        result.evaluations.extend(evaluated)
        result.selections.extend(
            s for s in evaluated
            if not (s.sport == "football"
                    and s.market_family == "spreads"))
        alerts += self._prop_alerts(catalog, fixture, comp, event,
                                     candidate, result)
        alerts.sort(key=lambda a: (a.quality or 0.0, a.ev), reverse=True)
        result.alerts.extend(alerts[: self.max_alerts_per_fixture])
        return True

    # -- mercados de partido --------------------------------------------------
    def _match_alerts(self, catalog, fixture, comp, event,
                      candidate, references: dict) -> list[Alert]:
        alerts: list[Alert] = []
        team1 = fixture.get("participant1Name", "Equipo 1")
        team2 = fixture.get("participant2Name", "Equipo 2")
        for market_id, cand_market in candidate.items():
            info = catalog["markets"].get(str(market_id))
            if info is None or info["playerProp"]:
                continue
            ref_markets = {
                slug: markets[market_id]
                for slug, markets in references.items()
                if market_id in markets
            }
            if not ref_markets:
                continue
            if not _market_wanted(comp["sport"], info, cand_market,
                                  *ref_markets.values()):
                continue
            cand = _outcome_prices(info, cand_market)
            if cand is None:
                continue  # mercado incompleto o inactivo en Winamax
            fair_by_ref: dict[str, dict[str, float]] = {}
            for slug, ref_market in ref_markets.items():
                ref = _outcome_prices(info, ref_market)
                if ref is not None:
                    fair_by_ref[slug] = devig(ref, method=self.devig_method)
            if not fair_by_ref:
                continue
            combined, reference_label = self._combined_reference(fair_by_ref)
            label, outcome_labels = _market_labels(info, team1, team2)
            start = fixture.get("_start")
            minutes_to_start = (
                (start - self.now).total_seconds() / 60.0
                if isinstance(start, datetime) else None)
            found = evaluate_market(
                competition=comp["name"], event=event, market=label,
                reference_odds={outcome_labels[k]: 1.0 / v
                                for k, v in combined.items()},
                fair_probabilities={outcome_labels[k]: v
                                    for k, v in combined.items()},
                candidate_odds_by_bookmaker={
                    self.candidate_label: {
                        outcome_labels[k]: v for k, v in cand.items()}},
                ev_threshold=self.ev_threshold,
                source="oddspapi", is_demo=False, phase="pre_match",
                reference=reference_label,
            )
            # Precisión: EV sobre el umbral no basta; las referencias
            # deben confirmar. Lo que no confirma no es alerta.
            label_to_key = {v: k for k, v in outcome_labels.items()}
            for alert in found:
                key = label_to_key.get(alert.outcome)
                ref_probs = [fair_ref[key] for fair_ref in
                             fair_by_ref.values() if key in fair_ref]
                assessment = classify_game_pick(
                    ev=alert.ev, odds=alert.candidate_odds,
                    fair_probability=alert.fair_probability,
                    threshold=self.ev_threshold,
                    reference_count=len(fair_by_ref),
                    reference_spread=(max(ref_probs) - min(ref_probs)
                                      if len(ref_probs) > 1 else None),
                    minutes_to_start=minutes_to_start,
                    cfg=self.precision_cfg)
                if assessment.status != "alerta":
                    continue
                alert.confidence = assessment.confidence
                alert.reason = assessment.reason_es
                alert.quality = assessment.quality
                alert.market_family = _market_family(info)
                alerts.append(alert)
        return _cap_alerts_per_family(alerts)

    # -- mercados de jugador NBA ----------------------------------------------
    def _prop_alerts(self, catalog, fixture, comp, event,
                     candidate, result: ScanResult) -> list[Alert]:
        if comp["sport"] != "basketball":
            return []
        # Misma evaluación que el estudio (modelo + frecuencia): así
        # el registro completo guarda también las props que no
        # alertan, sin duplicar la lógica ni gastar peticiones. La
        # cobertura por tipo se agrega al resultado del escaneo.
        evaluated, seen, coverage = self._prop_studies(
            catalog, fixture, comp, event, candidate, result.notes,
            result=result)
        result.winamax_props_seen += seen
        _merge_prop_coverage(result.prop_coverage, coverage)
        result.evaluations.extend(evaluated)
        result.props_evaluated += len({
            (prop.player, prop.stat, prop.line) for prop in evaluated})
        alerts: list[Alert] = []
        _alerted: set = set()
        for prop in evaluated:
            # Sin doble confirmación (modelo + frecuencia) no hay
            # alerta de prop: el modelo sin validar no manda solo.
            # Con 5 mercados y milestones, una alerta por
            # jugador+estadística: líneas correlacionadas no
            # multiplican la misma señal.
            if prop.status != "alerta":
                continue
            _key = (normalize_player_name(prop.player), prop.stat)
            if _key in _alerted:
                continue
            _alerted.add(_key)
            alerts.append(Alert(
                competition=prop.competition, event=event,
                market=prop.stat_label, outcome=prop.outcome,
                bookmaker=self.candidate_label,
                candidate_odds=prop.odds,
                fair_probability=prop.probability, ev=prop.ev,
                threshold=self.ev_threshold,
                source=prop.odds_source,
                reference=("PulseScore Winamax ES (cuota real)"
                           if prop.odds_source == "pulsescore"
                           else "OddsPapi Winamax ES (cuota real)"),
                is_demo=False, phase="pre_match",
                player=prop.player, team=prop.team, line=prop.line,
                side=prop.side, projection_mean=prop.projection_mean,
                projection_sd=prop.projection_sd,
                hit_rate=prop.hit_rate,
                confidence=prop.confidence,
                reason=prop.reason_es + (
                    f"; Betfair referencia @{prop.betfair_odds:.2f} "
                    "(solo comparación, no apostar allí sin decisión)"
                    if prop.betfair_odds else ""),
                quality=prop.quality,
                market_family=f"prop:{prop.stat}",
                start_time=(prop.start_time.isoformat(timespec="seconds")
                            if getattr(prop, "start_time", None) else None),
            ))
        return alerts

def _count_by_competition(fixtures: list[dict]) -> dict:
    counts: dict[str, int] = {}
    for fixture in fixtures:
        comp_id = fixture.get("_competition_id") or "sin_competicion"
        counts[comp_id] = counts.get(comp_id, 0) + 1
    return counts


def _format_competition_counts(counts: dict) -> str:
    parts = []
    for comp_id in COMPETITIONS:
        if counts.get(comp_id):
            parts.append(
                f"{COMPETITIONS[comp_id]['name']} {counts[comp_id]}")
    for comp_id, count in sorted(counts.items()):
        if comp_id not in COMPETITIONS and count:
            parts.append(f"{comp_id} {count}")
    return ", ".join(parts) if parts else "ninguna competición"


def _competition_rotation(now: datetime) -> dict[str, int]:
    """Orden de competiciones rotando por día y tramo mañana/noche.

    Con tope menor que 6, alguna competición se queda fuera en cada
    escaneo; rotar el orden (2 tramos/día, como los escaneos
    programados) hace que en 3 días todas hayan tenido el primer
    turno, en vez de que la misma liga pierda siempre por la hora.
    """
    comp_ids = list(COMPETITIONS)
    slot = now.toordinal() * 2 + (1 if now.hour >= 15 else 0)
    offset = slot % len(comp_ids)
    rotated = comp_ids[offset:] + comp_ids[:offset]
    return {comp_id: rank for rank, comp_id in enumerate(rotated)}


def _balanced_fixtures(fixtures: list[dict], limit: int,
                       now: datetime,
                       recent_ids: set[str] | None = None,
                       scores: dict | None = None) -> list[dict]:
    """Reparte el tope del escaneo entre las 9 competiciones.

    Regla (fase 2, mismo max_fixtures y mismo presupuesto):
    1. Inminente manda: los partidos que empiezan en
       <=SCAN_IMMINENT_HOURS se eligen primero, por hora, aunque
       sean varios de la misma competición. Un partido a punto de
       empezar no queda tapado por la rotación.
    2. El resto va por rondas de un partido por competición (el
       más cercano de cada una). Dentro de cada ronda mandan antes
       las competiciones cuyo próximo partido es de «última
       oportunidad» (<=SCAN_LAST_CHANCE_HOURS, no habrá otro
       escaneo antes de que empiece) y después las de <=24 h;
       dentro del mismo tramo decide el orden rotativo del tramo.
    3. Una competición ya servida por un inminente no repite en la
       primera ronda hasta que las demás hayan tenido turno.
    4. Con puntuaciones PropLine (preselección gratuita), dentro de
       cada competición manda el partido más prometedor y, a igual
       urgencia, la competición con mejor candidato; inminentes y
       reparto por rondas siguen mandando como salvaguardas.
    """
    if limit <= 0 or not fixtures:
        return []
    recent_ids = recent_ids or set()
    scores = scores or {}

    def score(fixture) -> float:
        return float(scores.get(str(fixture.get("fixtureId")), 0.0))

    def recent_penalty(fixture) -> bool:
        return (str(fixture.get("fixtureId")) in recent_ids
                and (fixture["_start"] - now).total_seconds()
                > SCAN_LAST_CHANCE_HOURS * 3600)

    ordered = sorted(fixtures, key=lambda f: (
        recent_penalty(f), f["_start"]))
    imminent = [f for f in ordered
                if (f["_start"] - now).total_seconds()
                <= SCAN_IMMINENT_HOURS * 3600]
    # Última oportunidad antes que equidad lejana: si empieza antes
    # del siguiente escaneo, no esperar a rotar competiciones. Con
    # preselección PropLine, entre última oportunidad manda el más
    # prometedor; sin puntuaciones, el orden por hora de siempre.
    last_chance = [f for f in ordered
                   if (f["_start"] - now).total_seconds()
                   <= SCAN_LAST_CHANCE_HOURS * 3600
                   and f not in imminent]
    if scores:
        last_chance.sort(key=lambda f: (-score(f), f["_start"]))
    selected = (imminent + last_chance)[:limit]
    if len(selected) >= limit:
        return selected
    selected_ids = {id(f) for f in selected}
    queues: dict[str, list[dict]] = {}
    for fixture in ordered:
        if id(fixture) not in selected_ids:
            queues.setdefault(
                fixture["_competition_id"], []).append(fixture)
    # Dentro de cada competición: primero el más prometedor según
    # PropLine (sin puntuaciones, el orden por hora de siempre),
    # sin recomprar odds recientes si hay alternativa.
    for queue in queues.values():
        queue.sort(key=lambda f: (recent_penalty(f), -score(f),
                                  f["_start"]))
    rotation = _competition_rotation(now)

    def urgency_bucket(fixture) -> int:
        hours = (fixture["_start"] - now).total_seconds() / 3600
        if hours <= SCAN_LAST_CHANCE_HOURS:
            return 0
        if hours <= 24:
            return 1
        return 2

    served = {f["_competition_id"] for f in selected}
    while len(selected) < limit and any(queues.values()):
        eligible = [comp_id for comp_id, queue in queues.items()
                    if queue and comp_id not in served]
        if not eligible:
            served = set()
            continue
        eligible.sort(key=lambda comp_id: (
            urgency_bucket(queues[comp_id][0]),
            -score(queues[comp_id][0]),
            rotation.get(comp_id, len(rotation)),
            queues[comp_id][0]["_start"]))
        for comp_id in eligible:
            if len(selected) >= limit:
                break
            selected.append(queues[comp_id].pop(0))
            served.add(comp_id)
    return selected


def _round_robin_fixtures(fixtures: list[dict],
                          scores: dict | None = None) -> list[dict]:
    """Reparte por competición: el más cercano de cada una, luego el 2.º...

    Para el estudio, así un domingo de fútbol no tapa la NBA de la
    noche ni una liga tapa a las demás con el tope de partidos.
    """
    scores = scores or {}
    by_comp: dict[str, list[dict]] = {}
    for fixture in fixtures:  # ya vienen ordenados por hora
        by_comp.setdefault(fixture["_competition_id"], []).append(fixture)
    # Preselección PropLine: dentro de cada competición, el partido
    # más prometedor primero (sin puntuaciones, orden por hora).
    for queue in by_comp.values():
        queue.sort(key=lambda f: (
            -float(scores.get(str(f.get("fixtureId")), 0.0)),
            f["_start"]))
    # La NBA va primero en el reparto: con 5 huecos y 5 ligas de
    # fútbol, si mandara solo la hora la NBA de la noche quedaría
    # fuera del estudio casi siempre.
    queues = sorted(
        by_comp.values(),
        key=lambda q: (COMPETITIONS[q[0]["_competition_id"]]["sport"]
                       != "basketball", q[0]["_start"]))
    ordered: list[dict] = []
    while queues:
        queues = [q for q in queues if q]
        for queue in queues:
            ordered.append(queue.pop(0))
    return ordered


def _parse_time(value) -> datetime | None:
    try:
        parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except (TypeError, ValueError):
        return None
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)


def _active_book(book) -> dict | None:
    """Mercados de una casa si está activa y no suspendida."""
    if not isinstance(book, dict):
        return None
    if book.get("bookmakerIsActive") is False or book.get("suspended"):
        return None
    markets = book.get("markets")
    return markets if isinstance(markets, dict) else None


def _is_half_line(handicap) -> bool:
    try:
        doubled = float(handicap) * 2
    except (TypeError, ValueError):
        return False
    return abs(doubled - round(doubled)) < 1e-9 and int(round(doubled)) % 2 == 1


def _has_main_line(market_data) -> bool:
    return any(
        player.get("mainLine")
        for outcome in (market_data.get("outcomes") or {}).values()
        for player in (outcome.get("players") or {}).values()
        if isinstance(player, dict)
    )


_REFERENCE_LABELS = {"pinnacle": "Pinnacle", "polymarket": "Polymarket"}


def _market_wanted(sport: str, info: dict, cand_market, *ref_markets) -> bool:
    mtype, handicap = info["marketType"], info.get("handicap")
    main = _has_main_line(cand_market) or any(
        _has_main_line(m) for m in ref_markets)
    if sport == "football":
        if mtype in ("1x2", "bothteamsscore", "doublechance",
                     "drawnobet"):
            return True
        if mtype == "totals":
            return handicap in (0.5, 1.5, 2.5, 3.5, 4.5)
        if mtype in ("teamtotals-team1", "teamtotals-team2"):
            return _is_half_line(handicap)
        if mtype == "spreads":
            return _is_half_line(handicap)
        return False
    # Baloncesto: alternas del mismo payload, sin peticiones extra;
    # _match_selections retiene solo las mejores por familia.
    if mtype == "moneyline":
        return True
    if mtype in ("spreads", "totals"):
        return _is_half_line(handicap)
    return False


def _outcome_prices(info: dict, market_data) -> dict[str, float] | None:
    """{outcomeName: cuota} si el mercado está completo y activo."""
    if not isinstance(market_data, dict) or market_data.get("marketActive") is False:
        return None
    prices: dict[str, float] = {}
    outcomes = market_data.get("outcomes") or {}
    for outcome in info.get("outcomes") or []:
        data = outcomes.get(str(outcome["outcomeId"])) or {}
        player = (data.get("players") or {}).get("0") or {}
        price = player.get("price")
        if player.get("active") is False or not isinstance(price, (int, float)):
            return None
        if price <= 1.0:
            return None
        prices[outcome["outcomeName"]] = float(price)
    return prices or None


def _fmt_num(value: float) -> str:
    text = f"{value:g}".replace(".", ",")
    return text


def _fmt_signed(value: float) -> str:
    return ("+" if value > 0 else "") + _fmt_num(value)


def _market_labels(info: dict, team1: str, team2: str) -> tuple[str, dict]:
    mtype, handicap = info["marketType"], float(info.get("handicap") or 0)
    if mtype == "1x2":
        return "1X2", {"1": team1, "X": "Empate", "2": team2}
    if mtype == "moneyline":
        return "Ganador", {"1": team1, "2": team2}
    if mtype == "doublechance":
        return "Doble oportunidad", {
            "1X": f"{team1} o empate", "12": "Sin empate",
            "2X": f"Empate o {team2}"}
    if mtype == "drawnobet":
        return "Empate no válido", {"1": team1, "2": team2}
    if mtype in ("teamtotals-team1", "teamtotals-team2"):
        team = team1 if mtype.endswith("team1") else team2
        return f"Goles de {team}", {
            "Over": f"{team}: más de {_fmt_num(handicap)} goles",
            "Under": f"{team}: menos de {_fmt_num(handicap)} goles"}
    if mtype == "bothteamsscore":
        return "Ambos marcan", {"Yes": "Sí", "No": "No"}
    if mtype == "totals":
        unit = "goles" if info["sportId"] == 10 else "puntos"
        label = (f"Más/menos {_fmt_num(handicap)} goles"
                 if unit == "goles" else "Total de puntos")
        return label, {
            "Over": f"Más de {_fmt_num(handicap)} {unit}",
            "Under": f"Menos de {_fmt_num(handicap)} {unit}",
        }
    if mtype == "spreads":
        label = ("Hándicap asiático" if info["sportId"] == 10
                 else "Hándicap de puntos")
        # El handicap del catálogo se suma al participante 1.
        return label, {
            "1": f"{team1} {_fmt_signed(handicap)}",
            "2": f"{team2} {_fmt_signed(-handicap)}",
        }
    return info.get("marketName") or mtype, {}


def _market_family(info: dict) -> str:
    """Familia de mercado para el tope de alertas y el registro."""
    return {
        "1x2": "1x2",
        "moneyline": "moneyline",
        "bothteamsscore": "both_teams_score",
        "totals": "totals",
        "spreads": "spreads",
        "doublechance": "1x2", "drawnobet": "1x2",
        "teamtotals-team1": "team_totals",
        "teamtotals-team2": "team_totals",
    }.get(info.get("marketType"), info.get("marketType") or "otro")


def _cap_alerts_per_family(alerts: list[Alert]) -> list[Alert]:
    """Máximo una alerta por familia de mercado y partido.

    Más de 1,5, más de 2,5 y ambos marcan son en gran parte la
    misma señal de goles: alertar de todas infla el aviso sin
    añadir información. Se queda la de mayor calidad (y, a igual
    calidad, mayor EV). No cambia umbrales ni clasificaciones:
    solo deduplica la salida.
    """
    best: dict[str, Alert] = {}
    for alert in alerts:
        family = alert.market_family or alert.market
        current = best.get(family)
        if current is None or (alert.quality or 0.0, alert.ev) > \
                (current.quality or 0.0, current.ev):
            best[family] = alert
    return sorted(best.values(),
                  key=lambda a: (a.quality or 0.0, a.ev), reverse=True)


def _empty_prop_coverage() -> dict:
    """Cobertura a cero de los cinco mercados acordados."""
    return {
        stat: {
            "stat": stat,
            "label": PROP_COVERAGE_LABELS[stat],
            "in_scope": True,
            "seen_lines": 0,
            "active_lines": 0,
            "inactive_or_incomplete_lines": 0,
            "evaluated_lines": 0,
            "evaluated_sides": 0,
        }
        for stat in PROP_COVERAGE_ORDER
    }


def _merge_prop_coverage(target: dict, source: dict) -> dict:
    """Suma coberturas por tipo (escaneo/estudio agregados)."""
    for key, entry in (source or {}).items():
        merged = target.setdefault(key, {
            "stat": entry.get("stat", key),
            "label": entry.get("label", key),
            "in_scope": bool(entry.get("in_scope")),
            "seen_lines": 0, "active_lines": 0,
            "inactive_or_incomplete_lines": 0,
            "evaluated_lines": 0, "evaluated_sides": 0,
        })
        for field_name in ("seen_lines", "active_lines",
                           "inactive_or_incomplete_lines",
                           "evaluated_lines", "evaluated_sides"):
            merged[field_name] += int(entry.get(field_name) or 0)
    return target


def format_prop_coverage(coverage: dict) -> str:
    """«puntos 0 activas/0 vistas, 0 evaluadas (sin línea activa…)»."""
    if not coverage:
        return "sin observación de props en esta pasada"
    keys = [k for k in PROP_COVERAGE_ORDER if k in coverage]
    keys += sorted(k for k in coverage if k not in PROP_COVERAGE_ORDER)
    parts = []
    for key in keys:
        entry = coverage[key]
        text = (f"{entry.get('label', key)} "
                f"{entry.get('active_lines', 0)} activas/"
                f"{entry.get('seen_lines', 0)} vistas, "
                f"{entry.get('evaluated_lines', 0)} evaluadas")
        if entry.get("in_scope") and not entry.get("active_lines"):
            text += " (sin línea activa en el feed)"
        elif not entry.get("in_scope"):
            text += " (fuera del alcance: solo cobertura)"
        parts.append(text)
    return "; ".join(parts)


def _prop_feed(catalog, candidate_markets) -> tuple[list[dict], dict]:
    """Props evaluables + cobertura por tipo del libro candidato.

    Cuenta líneas jugador+línea vistas (activas, inactivas o
    incompletas) de todos los tipos de prop que traiga el feed.
    Solo los cinco mercados acordados con línea completa activa
    (más y menos) pasan a evaluación; el resto es cobertura.
    """
    coverage = _empty_prop_coverage()
    entries: dict[tuple, dict] = {}
    for market_id, market_data in candidate_markets.items():
        info = catalog["markets"].get(str(market_id))
        if not info or not info["playerProp"]:
            continue
        if not isinstance(market_data, dict):
            continue
        market_type = info.get("marketType") or "desconocido"
        stat = PROP_TYPE_TO_STAT.get(market_type)
        key = stat or market_type
        if key not in coverage:
            coverage[key] = {
                "stat": key,
                "label": PROP_COVERAGE_LABELS.get(
                    market_type, market_type),
                "in_scope": False,
                "seen_lines": 0, "active_lines": 0,
                "inactive_or_incomplete_lines": 0,
                "evaluated_lines": 0, "evaluated_sides": 0,
            }
        outcome_names = {str(o["outcomeId"]): o["outcomeName"]
                         for o in info.get("outcomes") or []}
        market_active = market_data.get("marketActive") is not False
        for outcome_id, outcome_data in \
                (market_data.get("outcomes") or {}).items():
            side_name = outcome_names.get(str(outcome_id))
            side = {"Over": "over", "Under": "under"}.get(
                side_name, side_name)
            if side is None:
                continue
            for player_id, player in \
                    (outcome_data.get("players") or {}).items():
                if not isinstance(player, dict):
                    continue
                name = player.get("playerName")
                if not name:
                    continue
                price = player.get("price")
                active = (market_active
                          and player.get("active") is not False
                          and isinstance(price, (int, float))
                          and price > 1.0)
                entry_key = (key, float(info.get("handicap") or 0),
                             str(player_id))
                entry = entries.setdefault(entry_key, {
                    "key": key, "stat": stat,
                    "line": float(info.get("handicap") or 0),
                    "player": _display_name(name), "odds": {},
                    "active_sides": set(), "seen_sides": set(),
                })
                entry["seen_sides"].add(side)
                if active:
                    entry["active_sides"].add(side)
                    if stat and side in ("over", "under"):
                        entry["odds"][side] = float(price)
    props: list[dict] = []
    for entry in entries.values():
        bucket = coverage[entry["key"]]
        bucket["seen_lines"] += 1
        if {"over", "under"} <= entry["seen_sides"]:
            complete_active = {"over", "under"} <= entry["active_sides"]
        else:
            # Mercados sí/no u otros formatos: activa si algún lado
            # del jugador está activo en el feed.
            complete_active = bool(entry["active_sides"])
        if complete_active:
            bucket["active_lines"] += 1
        else:
            bucket["inactive_or_incomplete_lines"] += 1
        if entry["stat"] and set(entry["odds"]) == {"over", "under"}:
            props.append({
                "stat": entry["stat"], "line": entry["line"],
                "player": entry["player"], "odds": entry["odds"],
            })
    return props, coverage


def _active_props(catalog, candidate_markets) -> list[dict]:
    """Props activas evaluables de la casa candidata."""
    props, _coverage = _prop_feed(catalog, candidate_markets)
    return props

def _display_name(name: str) -> str:
    if "," in name:
        last, first = [part.strip() for part in name.split(",", 1)]
        return f"{first} {last}"
    return name
