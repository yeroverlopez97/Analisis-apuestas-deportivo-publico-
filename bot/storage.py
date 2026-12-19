"""Registro en SQLite (stdlib): alertas y selecciones evaluadas.

Dos tablas con papeles distintos:
- `alerts`: solo lo que superó el filtro de precisión y se avisó
  (o se habría avisado), con hueco para cuota de cierre, CLV y
  resultado. Es la tabla histórica del proyecto.
- `evaluations`: TODAS las selecciones evaluadas en escaneo y
  estudio, alerten o no. Sin este registro completo no se puede
  medir calibración ni CLV sin sesgo de selección (solo mirar las
  alertas esconde cuántas veces el sistema vio valor donde no lo
  había, y viceversa). El estudio registra aquí sin enviar alertas.

Dedupe de evaluaciones: una fila por fixture + mercado + selección
+ ventana temporal (banda de minutos al inicio). Re-escanear el
mismo partido dentro de la misma banda no infla el registro; al
acercarse el inicio (banda más cercana) se guarda una foto nueva,
que es la que permite seguir cómo se mueve la cuota hacia el cierre.
"""
from __future__ import annotations

import json
import re
import sqlite3
import unicodedata
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path

from .core import Alert, closing_line_value

SCHEMA = """
CREATE TABLE IF NOT EXISTS alerts (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    created_at TEXT NOT NULL,
    competition TEXT NOT NULL,
    event TEXT NOT NULL,
    market TEXT NOT NULL,
    outcome TEXT NOT NULL,
    bookmaker TEXT NOT NULL,
    candidate_odds REAL NOT NULL,
    fair_probability REAL NOT NULL,
    fair_odds REAL NOT NULL,
    ev REAL NOT NULL,
    threshold REAL NOT NULL,
    source TEXT NOT NULL,
    is_demo INTEGER NOT NULL DEFAULT 1,
    closing_odds REAL,
    clv REAL,
    result TEXT,
    phase TEXT NOT NULL DEFAULT 'pre_match',
    event_minute INTEGER,
    score TEXT,
    player TEXT,
    team TEXT,
    line REAL,
    side TEXT,
    projection_mean REAL,
    projection_sd REAL,
    hit_rate TEXT,
    reference TEXT,
    confidence TEXT,
    reason TEXT,
    quality REAL
);
CREATE TABLE IF NOT EXISTS evaluations (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    created_at TEXT NOT NULL,
    source TEXT NOT NULL,
    fixture_id TEXT NOT NULL,
    competition TEXT NOT NULL,
    competition_id TEXT,
    sport TEXT,
    event TEXT NOT NULL,
    start_time TEXT,
    market TEXT NOT NULL,
    market_family TEXT,
    outcome TEXT NOT NULL,
    bookmaker TEXT NOT NULL,
    candidate_odds REAL NOT NULL,
    reference_odds TEXT,
    reference_label TEXT,
    fair_probability REAL NOT NULL,
    ev REAL NOT NULL,
    threshold REAL,
    status TEXT NOT NULL,
    confidence TEXT,
    reason TEXT,
    quality REAL,
    minutes_to_start REAL,
    window_bucket TEXT NOT NULL,
    dedupe_key TEXT NOT NULL UNIQUE,
    player TEXT,
    line REAL,
    side TEXT,
    closing_odds REAL,
    clv REAL,
    result TEXT
);
CREATE INDEX IF NOT EXISTS idx_evaluations_fixture
    ON evaluations (fixture_id, market_family);
CREATE INDEX IF NOT EXISTS idx_evaluations_created
    ON evaluations (created_at);
CREATE TABLE IF NOT EXISTS prop_coverage_snapshots (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    observed_at TEXT NOT NULL,
    source TEXT NOT NULL,
    basketball_fixtures_observed INTEGER NOT NULL DEFAULT 0,
    coverage_json TEXT NOT NULL
);
"""

# Columnas añadidas tras la primera versión: migración suave sobre
# bases existentes sin perder filas.
_ALERT_MIGRATIONS = (
    ("player", "TEXT"), ("team", "TEXT"), ("line", "REAL"),
    ("side", "TEXT"), ("projection_mean", "REAL"),
    ("projection_sd", "REAL"), ("hit_rate", "TEXT"),
    ("reference", "TEXT"),
    # Precisión (2026-12-13): antes se calculaba pero no se guardaba.
    ("confidence", "TEXT"), ("reason", "TEXT"), ("quality", "REAL"),
    # Cierre automático NBA (2026-12-15): hora de inicio y detalle
    # del resultado real (valor de la estadística vs línea).
    ("start_time", "TEXT"), ("result_detail", "TEXT"),
    # Precisión medible (2026-12-16): procedencia de la cuota de
    # cierre y motivo si una fila pasada sigue sin poder cerrarse.
    ("closing_source", "TEXT"), ("closing_snapshot_at", "TEXT"),
    ("closing_minutes_to_start", "REAL"), ("close_note", "TEXT"),
)

_EVALUATION_MIGRATIONS = (
    ("final_score", "TEXT"), ("result_detail", "TEXT"),
    ("closing_source", "TEXT"), ("closing_snapshot_at", "TEXT"),
    ("closing_minutes_to_start", "REAL"), ("close_note", "TEXT"),
    # Frecuencia 5/10/20 del prop (2026-12-17): las alertas que
    # nacían del estudio llegaban al panel sin respaldo porque la
    # evaluación no guardaba el hit_rate (Flemings y Daniels).
    ("hit_rate", "TEXT"),
)


def connect(db_path: str | Path) -> sqlite3.Connection:
    path = Path(db_path)
    if str(path) != ":memory:":
        path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    conn.executescript(SCHEMA)
    existing = {row[1] for row in conn.execute("PRAGMA table_info(alerts)")}
    for column, kind in _ALERT_MIGRATIONS:
        if column not in existing:
            conn.execute(f"ALTER TABLE alerts ADD COLUMN {column} {kind}")
    eval_columns = {row[1] for row in
                    conn.execute("PRAGMA table_info(evaluations)")}
    for column, kind in _EVALUATION_MIGRATIONS:
        if column not in eval_columns:
            conn.execute(
                f"ALTER TABLE evaluations ADD COLUMN {column} {kind}")
    conn.commit()
    return conn


def insert_alert(conn: sqlite3.Connection, alert: Alert) -> int:
    cur = conn.execute(
        """
        INSERT INTO alerts (created_at, competition, event, market, outcome,
                            bookmaker, candidate_odds, fair_probability, fair_odds,
                            ev, threshold, source, is_demo, closing_odds, clv, result,
                            phase, event_minute, score, player, team, line, side,
                            projection_mean, projection_sd, hit_rate, reference,
                            confidence, reason, quality, start_time)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?,
                ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            alert.created_at, alert.competition, alert.event, alert.market,
            alert.outcome, alert.bookmaker, alert.candidate_odds,
            alert.fair_probability, alert.fair_odds, alert.ev, alert.threshold,
            alert.source, int(alert.is_demo), alert.closing_odds, alert.clv,
            alert.result, alert.phase, alert.event_minute, alert.score,
            alert.player, alert.team, alert.line, alert.side,
            alert.projection_mean, alert.projection_sd, alert.hit_rate,
            alert.reference, alert.confidence, alert.reason, alert.quality,
            alert.start_time,
        ),
    )
    conn.commit()
    alert.id = int(cur.lastrowid)
    return alert.id


def update_closing(
    conn: sqlite3.Connection,
    alert_id: int,
    closing_odds: float | None = None,
    result: str | None = None,
) -> float | None:
    """Anota resultado y, si consta, cuota de cierre + CLV.

    Resultado y CLV son independientes: sin foto prepartido no hay
    cuota de cierre que anotar y closing_odds/clv quedan NULL (no se
    inventan). Antes el cierre exigía la cuota y una alerta ganada
    podía quedarse pendiente para siempre (Mikel Brown, 2026-12-15).
    """
    if result is not None and result not in ("won", "lost", "void"):
        raise ValueError("result debe ser 'won', 'lost' o 'void'")
    if closing_odds is None and result is None:
        raise ValueError("Nada que cerrar: falta cuota de cierre o resultado")
    row = conn.execute(
        "SELECT candidate_odds FROM alerts WHERE id = ?", (alert_id,)
    ).fetchone()
    if row is None:
        raise ValueError(f"No existe una alerta con id {alert_id}")
    clv = (closing_line_value(row["candidate_odds"], closing_odds)
           if closing_odds is not None else None)
    conn.execute(
        "UPDATE alerts SET closing_odds = COALESCE(?, closing_odds), "
        "clv = COALESCE(?, clv), result = COALESCE(?, result), "
        "closing_source = CASE WHEN ? IS NOT NULL THEN 'manual' "
        "ELSE closing_source END, "
        "close_note = CASE WHEN ? IS NOT NULL THEN NULL "
        "ELSE close_note END WHERE id = ?",
        (closing_odds, clv, result, closing_odds, result, alert_id),
    )
    conn.commit()
    return clv


def list_alerts(conn: sqlite3.Connection, limit: int = 50) -> list[sqlite3.Row]:
    return conn.execute(
        "SELECT * FROM alerts ORDER BY id DESC LIMIT ?", (limit,)
    ).fetchall()


# -- cobertura de props observada en el feed -------------------------------

def record_prop_coverage(conn: sqlite3.Connection, coverage: dict, *,
                         source: str,
                         basketball_fixtures_observed: int,
                         observed_at: str | None = None) -> int | None:
    """Guarda la foto de cobertura de props de un escaneo/estudio.

    Sin partidos NBA observados no se guarda nada: «no mirado» no
    es «sin líneas en el feed». La foto permite que el panel diga
    qué mercados traía Winamax en la última observación real.
    """
    if not coverage or basketball_fixtures_observed <= 0:
        return None
    stamp = observed_at or datetime.now(timezone.utc).isoformat(
        timespec="seconds")
    cur = conn.execute(
        "INSERT INTO prop_coverage_snapshots "
        "(observed_at, source, basketball_fixtures_observed, "
        "coverage_json) VALUES (?, ?, ?, ?)",
        (stamp, source, int(basketball_fixtures_observed),
         json.dumps(coverage, ensure_ascii=False)))
    conn.commit()
    return int(cur.lastrowid)


def latest_prop_coverage(conn: sqlite3.Connection) -> dict | None:
    """Última foto de cobertura de props, o None si nunca se miró."""
    try:
        row = conn.execute(
            "SELECT observed_at, source, "
            "basketball_fixtures_observed, coverage_json "
            "FROM prop_coverage_snapshots ORDER BY id DESC LIMIT 1"
        ).fetchone()
    except sqlite3.OperationalError:
        return None  # base antigua sin la tabla (connect la crea)
    if row is None:
        return None
    try:
        coverage = json.loads(row["coverage_json"])
    except (TypeError, json.JSONDecodeError):
        return None
    return {
        "observed_at": row["observed_at"],
        "source": row["source"],
        "basketball_fixtures_observed":
            row["basketball_fixtures_observed"],
        "coverage": coverage,
    }


# -- registro completo de selecciones evaluadas ----------------------------

def window_bucket(minutes_to_start: float | None,
                  created_at: str | None = None) -> str:
    """Banda temporal para el dedupe, según lo que falte para empezar.

    Bandas: >24 h, 12-24 h, 6-12 h, 3-6 h, 1-3 h, <1 h y ya
    empezado. Sin minutos conocidos se usa el día de registro, para
    que un re-escaneo el mismo día tampoco duplique.
    """
    if minutes_to_start is None:
        day = (created_at or datetime.now(timezone.utc).isoformat())[:10]
        return f"dia:{day}"
    minutes = float(minutes_to_start)
    if minutes < 0:
        return "empezado"
    if minutes < 60:
        return "<1h"
    if minutes < 180:
        return "1-3h"
    if minutes < 360:
        return "3-6h"
    if minutes < 720:
        return "6-12h"
    if minutes < 1440:
        return "12-24h"
    return ">24h"


@dataclass
class EvaluatedSelection:
    """Una selección evaluada (alerte o no), lista para registrar."""

    fixture_id: str
    competition: str
    event: str
    market: str
    outcome: str
    candidate_odds: float
    fair_probability: float
    ev: float
    status: str                      # "alerta" / "cerca" / "sin valor"
    source: str = "scan"             # "scan" / "study"
    competition_id: str | None = None
    sport: str | None = None
    start_time: str | None = None    # ISO 8601 UTC si se conoce
    market_family: str | None = None
    bookmaker: str = "Winamax ES"
    # Cuota de cada referencia por separado {slug: cuota}; vacío en
    # props NBA, donde la probabilidad sale del modelo, no del mercado.
    reference_odds: dict[str, float] = field(default_factory=dict)
    reference_label: str | None = None
    threshold: float | None = None
    confidence: str | None = None
    reason: str | None = None
    quality: float | None = None
    minutes_to_start: float | None = None
    player: str | None = None
    line: float | None = None
    side: str | None = None
    hit_rate: str | None = None
    created_at: str = field(
        default_factory=lambda: datetime.now(timezone.utc).isoformat(
            timespec="seconds"))

    @property
    def bucket(self) -> str:
        return window_bucket(self.minutes_to_start, self.created_at)

    @property
    def dedupe_key(self) -> str:
        return "|".join((
            self.fixture_id, self.market, self.outcome, self.bucket))


def evaluation_from_selection(selection, *, source: str,
                              created_at: str | None = None
                              ) -> EvaluatedSelection:
    """Convierte una StudySelection del escáner en fila registrable."""
    start = getattr(selection, "start_time", None)
    return EvaluatedSelection(
        fixture_id=selection.fixture_key,
        competition=selection.competition,
        competition_id=getattr(selection, "competition_id", None) or None,
        sport=getattr(selection, "sport", None) or None,
        event=selection.event,
        start_time=(start.isoformat(timespec="seconds")
                    if isinstance(start, datetime) else start),
        market=selection.market,
        market_family=getattr(selection, "market_family", None) or None,
        outcome=selection.outcome,
        candidate_odds=float(selection.odds),
        reference_odds=dict(getattr(selection, "reference_odds", {}) or {}),
        reference_label=selection.reference or None,
        fair_probability=float(selection.fair_probability),
        ev=float(selection.ev),
        threshold=selection.threshold,
        status=selection.status,
        confidence=selection.confidence,
        reason=selection.reason_es,
        quality=selection.quality,
        minutes_to_start=selection.minutes_to_start,
        source=source,
        created_at=created_at or datetime.now(timezone.utc).isoformat(
            timespec="seconds"),
    )


def evaluation_from_prop(prop, *, source: str,
                         created_at: str | None = None
                         ) -> EvaluatedSelection:
    """Convierte una StudyProp NBA en fila registrable.

    Sin cuotas de referencia: la probabilidad es del modelo de
    proyección y la clasificación ya exige la frecuencia reciente.
    """
    start = getattr(prop, "start_time", None)
    fixture_id = getattr(prop, "fixture_id", "") or (
        f"{getattr(prop, 'competition', 'NBA')}|{getattr(prop, 'event', '')}")
    return EvaluatedSelection(
        fixture_id=fixture_id,
        competition=getattr(prop, "competition", "NBA"),
        competition_id=getattr(prop, "competition_id", None) or "nba",
        sport=getattr(prop, "sport", None) or "basketball",
        event=getattr(prop, "event", ""),
        start_time=(start.isoformat(timespec="seconds")
                    if isinstance(start, datetime) else start),
        market=prop.stat_label,
        market_family=f"prop:{prop.stat}",
        outcome=f"{prop.player} · {prop.outcome}",
        candidate_odds=float(prop.odds),
        reference_odds={},
        reference_label="modelo + frecuencia (sin referencia sharp)",
        fair_probability=float(prop.probability),
        ev=float(prop.ev),
        threshold=prop.threshold,
        status=prop.status,
        confidence=prop.confidence,
        reason=prop.reason_es,
        quality=prop.quality,
        minutes_to_start=getattr(prop, "minutes_to_start", None),
        player=prop.player,
        line=float(prop.line),
        side=prop.side,
        hit_rate=getattr(prop, "hit_rate", None),
        source=source,
        created_at=created_at or datetime.now(timezone.utc).isoformat(
            timespec="seconds"),
    )


def insert_evaluation(conn: sqlite3.Connection,
                      evaluation: EvaluatedSelection) -> int | None:
    """Inserta una evaluación; None si ya existía en esa ventana."""
    cur = conn.execute(
        """
        INSERT OR IGNORE INTO evaluations (
            created_at, source, fixture_id, competition, competition_id,
            sport, event, start_time, market, market_family, outcome,
            bookmaker, candidate_odds, reference_odds, reference_label,
            fair_probability, ev, threshold, status, confidence, reason,
            quality, minutes_to_start, window_bucket, dedupe_key,
            player, line, side, hit_rate)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?,
                ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            evaluation.created_at, evaluation.source, evaluation.fixture_id,
            evaluation.competition, evaluation.competition_id,
            evaluation.sport, evaluation.event, evaluation.start_time,
            evaluation.market, evaluation.market_family, evaluation.outcome,
            evaluation.bookmaker, evaluation.candidate_odds,
            json.dumps(evaluation.reference_odds, ensure_ascii=False)
            if evaluation.reference_odds else None,
            evaluation.reference_label, evaluation.fair_probability,
            evaluation.ev, evaluation.threshold, evaluation.status,
            evaluation.confidence, evaluation.reason, evaluation.quality,
            evaluation.minutes_to_start, evaluation.bucket,
            evaluation.dedupe_key, evaluation.player, evaluation.line,
            evaluation.side, evaluation.hit_rate,
        ),
    )
    conn.commit()
    return int(cur.lastrowid) if cur.rowcount else None


def record_evaluations(conn: sqlite3.Connection, items, *,
                       source: str,
                       created_at: str | None = None) -> int:
    """Registra selecciones evaluadas; devuelve cuántas filas nuevas.

    Acepta StudySelection y StudyProp (se distinguen por tener
    `player`/`stat_label`) o EvaluatedSelection ya construidas.
    Las duplicadas en la misma ventana se ignoran sin error.
    """
    stamp = created_at or datetime.now(timezone.utc).isoformat(
        timespec="seconds")
    inserted = 0
    for item in items:
        if isinstance(item, EvaluatedSelection):
            evaluation = item
        elif hasattr(item, "stat_label"):
            evaluation = evaluation_from_prop(
                item, source=source, created_at=stamp)
        else:
            evaluation = evaluation_from_selection(
                item, source=source, created_at=stamp)
        if insert_evaluation(conn, evaluation) is not None:
            inserted += 1
    return inserted


def list_evaluations(conn: sqlite3.Connection,
                     limit: int = 50) -> list[sqlite3.Row]:
    return conn.execute(
        "SELECT * FROM evaluations ORDER BY id DESC LIMIT ?", (limit,)
    ).fetchall()


# -- cierre de evaluaciones de fútbol con resultado real -------------------

def _normalize_team(name: str) -> set[str]:
    """Tokens comparables de un equipo (OddsPapi vs ESPN difieren).

    Quita acentos y palabras genéricas (FC, CF, UD, de, la...):
    «Atlético Madrid» y «Atletico de Madrid» deben casar, y
    «Deportivo La Coruña» con «Deportivo» a secas también.
    """
    text = unicodedata.normalize("NFKD", name or "")
    text = "".join(c for c in text if not unicodedata.combining(c))
    tokens = set(re.findall(r"[a-z0-9]+", text.lower()))
    tokens = {"internazionale" if t in ("inter", "internazionale")
              else t for t in tokens}
    return tokens - {"fc", "cf", "ud", "cd", "sd", "rc", "de", "la",
                     "el", "los", "las", "the", "club", "milano",
                     "milan"}


def _teams_match(recorded: str, espn_name: str) -> bool:
    a, b = _normalize_team(recorded), _normalize_team(espn_name)
    if not a or not b:
        return False
    return a <= b or b <= a or len(a & b) >= 2


def football_selection_result(market_family: str | None, market: str,
                              outcome: str, home_team: str,
                              away_team: str, home_goals: int,
                              away_goals: int) -> str | None:
    """won/lost/void de una selección de fútbol dado el marcador.

    None si no se sabe interpretar (mercado o texto inesperado):
    mejor dejarla abierta que cerrar mal y ensuciar la calibración.
    Una línea entera igualada (total u hándicap) es void/push.
    """
    family = market_family or ""
    text = outcome.strip()
    if family == "totals" or (text.startswith(("Más de", "Menos de"))
                              and "goles" in text):
        found = re.search(r"(\d+)(?:[,.](\d+))?", text)
        if not found:
            return None
        line = float(f"{found.group(1)}.{found.group(2) or 0}")
        if home_goals + away_goals == line:
            return "void"
        over = home_goals + away_goals > line
        if text.startswith("Más"):
            return "won" if over else "lost"
        if text.startswith("Menos"):
            return "lost" if over else "won"
        return None
    if family == "both_teams_score" or market == "Ambos marcan":
        both = home_goals >= 1 and away_goals >= 1
        if text == "Sí":
            return "won" if both else "lost"
        if text == "No":
            return "lost" if both else "won"
        return None
    if family == "1x2" or market == "1X2":
        if text == "Empate":
            return "won" if home_goals == away_goals else "lost"
        if _teams_match(text, home_team):
            return "won" if home_goals > away_goals else "lost"
        if _teams_match(text, away_team):
            return "won" if away_goals > home_goals else "lost"
        return None
    if family == "spreads" or market == "Hándicap asiático":
        found = re.search(r"([+-]?\d+)(?:[,.](\d+))?\s*$", text)
        if not found:
            return None
        line = float(f"{found.group(1)}.{found.group(2) or 0}")
        team = text[:found.start()].strip()
        if _teams_match(team, home_team):
            adjusted = home_goals + line
            if adjusted == away_goals:
                return "void"
            return "won" if adjusted > away_goals else "lost"
        if _teams_match(team, away_team):
            adjusted = away_goals + line
            if adjusted == home_goals:
                return "void"
            return "won" if adjusted > home_goals else "lost"
        return None
    return None


def _parse_iso(text):
    if not text:
        return None
    try:
        parsed = datetime.fromisoformat(str(text).replace("Z", "+00:00"))
    except ValueError:
        return None
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)


def _match_status_kind(match: dict) -> str:
    text = " ".join(str(match.get(k) or "") for k in
                    ("state", "status", "status_name")).lower()
    if "postpon" in text or "aplaz" in text:
        return "postponed"
    if "cancel" in text:
        return "cancelled"
    if match.get("state") == "post":
        return "finished"
    return "not_finished"


def close_football_evaluations(conn: sqlite3.Connection,
                               matches: list[dict], *,
                               now: datetime | None = None) -> dict:
    """Cierra evaluaciones de fútbol abiertas con marcador ESPN.

    Casa por competición + equipos (tokens, porque OddsPapi y ESPN
    nombran distinto) y el inicio más cercano, como máximo a 36 h
    del registrado: así un mismo cruce de otra jornada no cierra
    la fila equivocada. Partido terminado -> won/lost/void según
    marcador; cancelado -> void; aplazado o sin terminar -> sigue
    pendiente con `close_note`. No toca cuota de cierre/CLV.
    Idempotente: solo mira filas con result NULL.
    """
    now = now or datetime.now(timezone.utc)
    open_rows = conn.execute(
        "SELECT * FROM evaluations WHERE sport = 'football' "
        "AND result IS NULL").fetchall()
    stats = {"open": len(open_rows), "closed": 0, "unmatched": 0,
             "unparsed": 0, "not_finished": 0, "postponed": 0,
             "void": 0}
    for row in open_rows:
        start = _parse_iso(row["start_time"])
        if start is not None and start > now:
            stats["not_finished"] += 1
            continue
        parts = row["event"].split(" vs ")
        if len(parts) != 2:
            stats["unmatched"] += 1
            conn.execute(
                "UPDATE evaluations SET close_note = ? WHERE id = ?",
                ("evento sin formato Local vs Visitante", row["id"]))
            continue
        recorded_home, recorded_away = parts
        candidates = []
        for match in matches:
            if match.get("competition_id") != row["competition_id"]:
                continue
            if not (_teams_match(recorded_home,
                                 match["home"].get("team") or "")
                    and _teams_match(recorded_away,
                                     match["away"].get("team") or "")):
                continue
            match_start = _parse_iso(match.get("start_utc"))
            distance = (abs((match_start - start).total_seconds())
                        if start and match_start else 0.0)
            if start and match_start and distance > 36 * 3600:
                continue
            candidates.append((distance, match))
        if not candidates:
            stats["unmatched"] += 1
            conn.execute(
                "UPDATE evaluations SET close_note = ? WHERE id = ?",
                ("sin partido ESPN casado para cerrar", row["id"]))
            continue
        candidates.sort(key=lambda item: item[0])
        # Empate de distancia entre dos partidos distintos: ambiguo.
        if len(candidates) > 1 and candidates[0][0] == candidates[1][0] \
                and candidates[0][1].get("event_id") != \
                candidates[1][1].get("event_id"):
            stats["unmatched"] += 1
            conn.execute(
                "UPDATE evaluations SET close_note = ? WHERE id = ?",
                ("varios partidos ESPN casan igual; cierre ambiguo",
                 row["id"]))
            continue
        match = candidates[0][1]
        kind = _match_status_kind(match)
        if kind == "postponed":
            stats["postponed"] += 1
            conn.execute(
                "UPDATE evaluations SET close_note = ? WHERE id = ?",
                ("partido aplazado según ESPN; pendiente de nueva fecha",
                 row["id"]))
            continue
        if kind == "cancelled":
            conn.execute(
                "UPDATE evaluations SET result = 'void', "
                "result_detail = ?, close_note = NULL WHERE id = ?",
                ("Partido cancelado según ESPN; selección nula.",
                 row["id"]))
            stats["closed"] += 1
            stats["void"] += 1
            continue
        hg = match["home"].get("score")
        ag = match["away"].get("score")
        if kind != "finished" or hg is None or ag is None:
            stats["not_finished"] += 1
            conn.execute(
                "UPDATE evaluations SET close_note = ? WHERE id = ?",
                ("partido aún no terminado según ESPN", row["id"]))
            continue
        result = football_selection_result(
            row["market_family"], row["market"], row["outcome"],
            match["home"]["team"], match["away"]["team"], hg, ag)
        if result is None:
            stats["unparsed"] += 1
            conn.execute(
                "UPDATE evaluations SET close_note = ? WHERE id = ?",
                ("mercado/selección de fútbol no interpretable",
                 row["id"]))
            continue
        conn.execute(
            "UPDATE evaluations SET result = ?, final_score = ?, "
            "result_detail = ?, close_note = NULL WHERE id = ?",
            (result, f"{hg}-{ag}",
             f"Marcador final ESPN {match['home']['team']} {hg}-"
             f"{ag} {match['away']['team']}.", row["id"]))
        stats["closed"] += 1
        if result == "void":
            stats["void"] += 1
    conn.commit()
    return stats

def evaluation_calibration(conn: sqlite3.Connection) -> list[dict]:
    """Calibración de lo cerrado: probabilidad justa vs acierto.

    Por deporte/familia/estado. Es la tabla que dirá si el EV que
    vemos es real o un espejismo; con pocas filas, solo orienta.
    """
    rows = conn.execute(
        "SELECT sport, market_family, status, COUNT(*) AS n, "
        "AVG(fair_probability) AS mean_probability, "
        "AVG(CASE WHEN result = 'won' THEN 1.0 ELSE 0.0 END) "
        "AS hit_rate, AVG(ev) AS mean_ev, "
        "AVG(CASE WHEN result = 'won' THEN candidate_odds - 1.0 "
        "ELSE -1.0 END) AS roi_per_unit "
        "FROM evaluations WHERE result IN ('won', 'lost') "
        "GROUP BY sport, market_family, status "
        "ORDER BY sport, market_family, status").fetchall()
    return [dict(row) for row in rows]
