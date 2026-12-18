"""PulseScore: cuotas reales Winamax ES de props NBA (5 mercados).

Verificado en vivo 2026-12-18: una petición league-events NBA trae
los cinco mercados (puntos, rebotes, asistencias, triples y PRA)
que el feed gratuito de OddsPapi no ve (solo rebotes/triples).
Clave en conexión segura custom.pulsescore (X-Secret,
api.pulsescore.net, 500 peticiones/mes gratis). Caché 3 h: con
escaneo mañana + estudio + noche son ~2 fotos/día (~60/mes).

Ya no es solo sombra: el escáner lo usa como fuente de cuota real
Winamax ES para evaluar props con la MISMA doble confirmación
(modelo + frecuencia, bot/precision.py) que las de OddsPapi.
PulseScore pone la cuota; nunca baja el listón ni crea alertas
por sí solo.
"""
import json, re, subprocess, sys, unicodedata
from datetime import datetime, timezone, timedelta
from pathlib import Path

HELPER = Path.home() / "workspace/custom-connectors/custom.pulsescore/bin/pulsescore.py"
MARKETS = {
    "PLAYER_POINTS": "points",
    "PLAYER_REBOUNDS": "rebounds",
    "PLAYER_ASSISTS": "assists",
    "PLAYER_THREES_MADE": "threes",
    "PLAYER_POINTS_REBOUNDS_ASSISTS": "pra",
}
# Estadística corta PulseScore -> estadística del proyecto.
STAT_TO_PROJECT = {
    "points": "player_points",
    "rebounds": "player_rebounds",
    "assists": "player_assists",
    "threes": "player_threes",
    "pra": "player_points_rebounds_assists",
}
# Milestones (solo «más de», sin «menos»): se evalúan solo en la
# banda cercana a la elegible para alerta (1,40-2,20); fuera de
# 1,35-2,35 ni siquiera son observación útil y solo inundarían.
MILESTONE_MIN_ODDS = 1.35
MILESTONE_MAX_ODDS = 2.35


def _call(book="winamax-es"):
    out = subprocess.run([sys.executable, str(HELPER), "league-events",
                          "--book", book, "--league", "NBA", "--limit", "30"],
                         capture_output=True, text=True, timeout=120)
    if out.returncode != 0:
        raise RuntimeError(out.stderr.strip()[:300] or "pulsescore helper failed")
    payload = json.loads(out.stdout)
    if payload.get("status") != 200:
        raise RuntimeError(f"pulsescore status {payload.get('status')}")
    return payload["data"].get("events", [])


def summarize(events):
    coverage = {v: 0 for v in MARKETS.values()}
    lines = []
    for e in events:
        for m in e.get("markets", []):
            stat = MARKETS.get(m.get("canonicalMarket"))
            if not stat or not m.get("isActive"):
                continue
            raw = m.get("rawName") or ""
            # Fuera parciales (cuarto/mitad): no son la prop completa.
            if any(tag in raw for tag in ("1st Qtr", "2nd Qtr",
                                           "3rd Qtr", "4th Qtr",
                                           "1st Half", "2nd Half",
                                           "Quarter", "Half Points")):
                continue
            coverage[stat] += 1
            milestone = ("(logros)" in raw
                         or raw.startswith(("To Score", "To Record",
                                            "To Make")))
            if " - " in raw:
                before, after = raw.split(" - ", 1)
                # Betfair: "Jugador - Points"; Winamax: "... - Jugador".
                player = before if any(
                    tag in after for tag in
                    ("Points", "Rebounds", "Assists", "Pts", "Threes",
                     "logros")) else after
            else:
                player = raw
            for s in m.get("selections", []):
                if s.get("isActive") is False:
                    continue
                side = (s.get("canonicalOutcome") or "").lower()
                line_value = s.get("line")
                sel_player = player
                if milestone and raw.startswith(("To Score", "To Record",
                                                 "To Make")):
                    sel_player = s.get("rawName") or player
                    side = "over"
                    if isinstance(line_value, (int, float)) \
                            and float(line_value).is_integer():
                        line_value = float(line_value) - 0.5
                if side == "yes":
                    side = "over"
                lines.append({
                    "event": f"{e.get('home')} - {e.get('away')}",
                    "home": e.get("home"), "away": e.get("away"),
                    "start_time": e.get("startTime"),
                    "player": sel_player, "stat": stat,
                    "milestone": milestone,
                    "side": side,
                    "line": line_value, "odds": s.get("odds"),
                })
    return coverage, lines


def refresh_pulsescore(base, *, force=False, now=None, caller=_call,
                       cache_hours=3, book="winamax-es",
                       filename="pulsescore-contexto.json",
                       source_label="PulseScore Winamax ES (cuota real props NBA, 5 mercados)"):
    base = Path(base); out = base / "data" / filename
    now = now or datetime.now(timezone.utc)
    if out.exists() and not force:
        try:
            cached = json.loads(out.read_text())
            stamp = datetime.fromisoformat(cached["fetched_at"])
            if stamp.tzinfo is None:
                stamp = stamp.replace(tzinfo=timezone.utc)
            if now - stamp < timedelta(hours=cache_hours):
                return out, cached, 0
        except Exception:
            pass
    try:
        events = caller(book)
    except TypeError:
        events = caller()
    coverage, lines = summarize(events)
    context = {
        "source": source_label, "book": book,
        "fetched_at": now.isoformat(),
        "events": len(events),
        "coverage_active_markets": coverage,
        "lines": lines,
    }
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(context, ensure_ascii=False, indent=1))
    return out, context, 1


def format_pulsescore_es(context, spent):
    cov = context.get("coverage_active_markets", {})
    return (f"PulseScore Winamax ES: {context.get('events',0)} partidos NBA, "
            f"mercados activos puntos {cov.get('points',0)}, rebotes {cov.get('rebounds',0)}, "
            f"asistencias {cov.get('assists',0)}, triples {cov.get('threes',0)}, PRA {cov.get('pra',0)}; "
            f"{len(context.get('lines',[]))} líneas con cuota real, "
            f"peticiones gastadas {spent}.")


def _norm_team(name):
    text = unicodedata.normalize("NFKD", name or "")
    text = "".join(c for c in text if not unicodedata.combining(c))
    return " ".join(re.findall(r"[a-z0-9]+", text.lower()))


def _parse_start(value):
    try:
        start = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except (ValueError, TypeError):
        return None
    return start if start.tzinfo else start.replace(tzinfo=timezone.utc)


class PulseScorePropFeed:
    """Props Winamax ES por partido para el escáner (fallo blando).

    load() refresca la foto (caché 3 h, 1 petición) y la deja en
    memoria; si PulseScore falla, el escáner sigue con OddsPapi y
    lo dice en una nota. Nunca inventa líneas: sin foto, sin props.
    """

    def __init__(self, base, *, cache_hours=3, caller=None):
        self.base = Path(base)
        self.cache_hours = cache_hours
        self._caller = caller
        self.context = None
        self.betfair_context = None
        self.betfair_error = None
        self.spent = 0
        self.error = None

    def load(self, now=None):
        if self.context is not None or self.error is not None:
            return self.context
        try:
            kwargs = {"now": now, "cache_hours": self.cache_hours}
            if self._caller is not None:
                kwargs["caller"] = self._caller
            _path, self.context, self.spent = refresh_pulsescore(
                self.base, **kwargs)
        except Exception as exc:  # fallo blando: OddsPapi sigue
            self.error = str(exc)[:200]
        # Betfair Sportsbook solo referencia/comparación: sin
        # cuenta Betfair ni apostar allí sin decisión de el usuario.
        try:
            kwargs_bf = dict(kwargs, book="betfair-sb",
                             filename="pulsescore-betfair.json",
                             source_label="PulseScore Betfair Sportsbook "
                                          "(solo referencia/comparación)")
            _p, self.betfair_context, spent_bf = refresh_pulsescore(
                self.base, **kwargs_bf)
            self.spent += spent_bf
        except Exception as exc:
            self.betfair_error = str(exc)[:200]
        return self.context

    def _betfair_index(self):
        index = {}
        for line in (self.betfair_context or {}).get("lines", []):
            key = (_norm_team(line.get("home")), _norm_team(line.get("away")),
                   _norm_team(line.get("player")), line.get("stat"),
                   float(line.get("line") or 0), line.get("side"),
                   bool(line.get("milestone")))
            if isinstance(line.get("odds"), (int, float)):
                index[key] = float(line["odds"])
        return index

    def comparison_summary(self):
        """Winamax ES vs Betfair en líneas idénticas (referencia)."""
        if not self.context or not self.betfair_context:
            return None
        index = self._betfair_index()
        matched = winamax_better = betfair_better = equal = 0
        diffs = []
        for line in self.context.get("lines", []):
            key = (_norm_team(line.get("home")), _norm_team(line.get("away")),
                   _norm_team(line.get("player")), line.get("stat"),
                   float(line.get("line") or 0), line.get("side"),
                   bool(line.get("milestone")))
            other = index.get(key)
            if other is None or not isinstance(line.get("odds"), (int, float)):
                continue
            matched += 1
            diff = float(line["odds"]) - other
            diffs.append(diff)
            if diff > 0.001:
                winamax_better += 1
            elif diff < -0.001:
                betfair_better += 1
            else:
                equal += 1
        if not matched:
            return {"matched": 0}
        diffs.sort()
        return {"matched": matched, "winamax_better": winamax_better,
                "betfair_better": betfair_better, "equal": equal,
                "median_diff": diffs[len(diffs) // 2]}

    def events(self, *, now, window_hours):
        """Partidos NBA de la foto dentro de la ventana, sin empezar."""
        if not self.context:
            return []
        grouped = {}
        for line in self.context.get("lines", []):
            start = _parse_start(line.get("start_time"))
            if start is None or not (now < start <=
                                     now + timedelta(hours=window_hours)):
                continue
            home = line.get("home") or (line.get("event") or "").split(" - ")[0]
            away = line.get("away") or (line.get("event") or "").split(" - ")[-1]
            key = (_norm_team(home), _norm_team(away), start)
            grouped.setdefault(key, {"home": home, "away": away,
                                     "start": start, "lines": []})
            grouped[key]["lines"].append(line)
        return sorted(grouped.values(), key=lambda e: e["start"])

    def props_for_event(self, lines):
        """(props evaluables, cobertura) de las líneas de un partido.

        Prop evaluable: two-way completa (más y menos) o milestone
        «más de» en banda 1,35-2,35. Cobertura por estadística del
        proyecto con el mismo formato que OddsPapi.
        """
        coverage = {}
        entries = {}
        betfair_index = self._betfair_index()
        for line in lines:
            stat = STAT_TO_PROJECT.get(line.get("stat"))
            if not stat or line.get("line") is None \
                    or not isinstance(line.get("odds"), (int, float)) \
                    or line["odds"] <= 1.0 \
                    or line.get("side") not in ("over", "under"):
                continue
            bucket = coverage.setdefault(stat, {
                "stat": stat, "in_scope": True, "seen_lines": 0,
                "active_lines": 0, "inactive_or_incomplete_lines": 0,
                "evaluated_lines": 0, "evaluated_sides": 0})
            key = (stat, float(line["line"]),
                   _norm_team(line.get("player")), bool(line.get("milestone")))
            entry = entries.setdefault(key, {
                "stat": stat, "line": float(line["line"]),
                "player": line.get("player"), "odds": {},
                "milestone": bool(line.get("milestone")),
                "source": "pulsescore"})
            entry["odds"][line["side"]] = float(line["odds"])
            entry["_bucket"] = bucket
            bf_key = (_norm_team(line.get("home")),
                      _norm_team(line.get("away")),
                      _norm_team(line.get("player")), line.get("stat"),
                      float(line["line"]), line["side"],
                      bool(line.get("milestone")))
            if bf_key in betfair_index:
                entry.setdefault("betfair_odds", {})[line["side"]] = \
                    betfair_index[bf_key]
        props = []
        for entry in entries.values():
            bucket = entry.pop("_bucket")
            bucket["seen_lines"] += 1
            if entry["milestone"]:
                odds = entry["odds"].get("over")
                if odds is not None and MILESTONE_MIN_ODDS <= odds \
                        <= MILESTONE_MAX_ODDS:
                    bucket["active_lines"] += 1
                    props.append(entry)
                else:
                    bucket["inactive_or_incomplete_lines"] += 1
            elif set(entry["odds"]) == {"over", "under"}:
                bucket["active_lines"] += 1
                props.append(entry)
            else:
                bucket["inactive_or_incomplete_lines"] += 1
        return props, coverage

    def props_for_fixture(self, team1, team2, start, *, now,
                          window_hours=72):
        """Props del partido OddsPapi casado por equipos y hora."""
        wanted = {_norm_team(team1), _norm_team(team2)}
        for event in self.events(now=now, window_hours=window_hours):
            if {_norm_team(event["home"]), _norm_team(event["away"])} != wanted:
                continue
            if start is not None and abs(
                    (event["start"] - start).total_seconds()) > 3 * 3600:
                continue
            return self.props_for_event(event["lines"])
        return [], {}
