"""Auditoría honesta de cobertura, descartes y calibración.

Lee la SQLite en solo lectura y NO gasta OddsPapi ni crea alertas.

Por qué existe: las evaluaciones guardan los DOS lados de cada línea
(más y menos, local y visitante). Contar lados como si fueran
observaciones independientes infla la muestra al doble y hace que el
hit-rate global sea ~50 % por construcción. Esta auditoría:

- cuenta cobertura en partidos, líneas únicas y lados evaluados;
- clasifica los descartes por motivo (mención y motivo principal);
- calibra con UN lado por línea/mercado (props: lado «over»;
  mercados de partido a dos vías: primer resultado registrado;
  1X2 se reporta aparte por ser a tres vías);
- reporta Brier/log-loss/ROI plano por estado y familia, con el n
  efectivo y aviso de muestra pequeña;
- deja el CLV como nulo si no hay foto de cierre válida: nunca se
  inventa.

Uso: ``python3 -m bot.calibration_audit [--db data/alerts.sqlite]
[--json data/auditoria-calibracion.json]``
"""
from __future__ import annotations

import argparse
import json
import math
import sqlite3
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path

SMALL_SAMPLE_N = 50

# Cobertura declarada: todo el alcance acordado aparece siempre,
# también a cero. Antes solo salían las competiciones/familias con
# evaluaciones, así que Ligue 1/Champions/Europa y las props de
# puntos/asistencias/PRA (ciegas en el feed Winamax ES) ni se
# veían en la auditoría: no mirado parecía no existente.
FOOTBALL_COMPETITIONS = (
    "LaLiga", "Premier League", "Bundesliga", "Serie A", "Ligue 1",
    "Champions League", "Europa League", "Conference League")
PROP_MARKETS = (
    "player_points", "player_rebounds", "player_assists",
    "player_threes", "player_points_rebounds_assists")
GAME_MARKET_FAMILIES = {
    "basketball": ("moneyline", "spreads", "totals"),
    "football": ("1x2", "both_teams_score", "totals", "spreads",
                 "team_totals"),
}

# Taxonomía de descartes: (clave, etiqueta, fragmentos en el motivo).
DISCARD_TAXONOMY = [
    ("sin_valor_modelo_frecuencia", "ni modelo ni frecuencia ven valor",
     ("ni el modelo ni la frecuencia",)),
    ("cuota_bajo_probabilidad_justa", "cuota paga bajo la prob. justa",
     ("paga por debajo de la probabilidad justa",)),
    ("ev_conservador_bajo", "EV conservador bajo el mínimo",
     ("ev conservador", "por debajo")),
    ("ev_modelo_bajo", "EV del modelo bajo el mínimo de props",
     ("ev del modelo", "se exige")),
    ("frecuencia_no_supera", "frecuencia no supera la cuota con margen",
     ("no supera con margen",)),
    ("forma_reciente_contradice", "forma reciente (10) contradice",
     ("forma reciente contradice",)),
    ("muestra_insuficiente", "muestra reciente insuficiente",
     ("sin frecuencia reciente suficiente",)),
    ("minutos_rol", "minutos/rol inestables o sin comprobar",
     ("minutos inestables", "sin minutos esperados")),
    ("lesion_duda", "lesión/duda en el parte (veto)",
     ("parte de lesiones",)),
    ("cuota_larga", "cuota larga para el modelo",
     ("cuota larga",)),
    ("cuota_corta", "cuota muy corta",
     ("cuota muy corta",)),
    ("brecha_modelo_frecuencia", "modelo y frecuencia discrepan",
     ("discrepan mucho",)),
    ("una_sola_referencia", "una sola referencia sharp",
     ("solo una referencia", "falta la segunda confirmación")),
    ("desacuerdo_referencias", "referencias sharp en desacuerdo",
     ("desacuerdo", "no coinciden")),
    ("ev_bajo_umbral", "EV positivo bajo el umbral de alerta",
     ("por debajo del umbral",)),
    ("inminente", "partido inminente / cuota caducable",
     ("empieza ya", "inminente")),
    ("veto_modelo_futbol", "veto del modelo de goles",
     ("veto", "no lo respalda")),
    ("ev_demasiado_alto", "EV demasiado alto (sospecha de error)",
     ("demasiado alto para un modelo",)),
]


def _categories(reason: str | None) -> list[str]:
    text = (reason or "").lower()
    found = []
    for key, _label, fragments in DISCARD_TAXONOMY:
        if all(fragment in text for fragment in fragments):
            found.append(key)
    return found


def _dedupe(rows: list[dict]) -> list[dict]:
    """Primera foto por selección, igual que bot/performance.py."""
    seen, out = set(), []
    for row in rows:
        identity = (row["fixture_id"], row["market"], row["outcome"])
        if identity in seen:
            continue
        seen.add(identity)
        out.append(row)
    return out


def _one_side(rows: list[dict]) -> list[dict]:
    """Un lado por línea para no contar complementos dos veces.

    Props: se queda el lado «over» de cada línea. Mercados de partido
    a dos vías (totales, hándicap, ganador, ambos marcan, asiático):
    el primer resultado registrado de cada fixture+mercado. El 1X2
    (tres vías) se excluye aquí y se cuenta aparte.
    """
    chosen: dict[tuple, dict] = {}
    for row in rows:
        family = row.get("market_family") or ""
        if row.get("player"):
            if row.get("side") != "over":
                continue
            key = ("prop", row["fixture_id"], row["player"],
                   family, row.get("line"))
        elif family == "1x2" or row.get("market") == "1X2":
            continue
        else:
            key = ("game", row["fixture_id"], row["market"])
        chosen.setdefault(key, row)
    return list(chosen.values())


def _metrics(rows: list[dict]) -> dict:
    closed = [r for r in rows if r.get("result") in ("won", "lost")]
    n = len(closed)
    if not n:
        return {"n_closed": 0, "n_closed_one_side": 0, "small_sample": True}
    won = sum(r["result"] == "won" for r in closed)
    probs = [min(0.999, max(0.001, r["fair_probability"]))
             for r in closed if r.get("fair_probability") is not None]
    brier = (sum((p - (r["result"] == "won")) ** 2
                 for p, r in zip(probs, closed)) / len(probs)
             if probs else None)
    logloss = (-sum(math.log(p if r["result"] == "won" else 1 - p)
                    for p, r in zip(probs, closed)) / len(probs)
               if probs else None)
    profit = sum((r["candidate_odds"] - 1.0) if r["result"] == "won"
                 else -1.0 for r in closed
                 if r.get("candidate_odds"))
    return {
        "n_closed": n,
        "n_closed_one_side": n,
        "won": won,
        "lost": n - won,
        "hit_rate": round(won / n, 4),
        "mean_predicted_probability": (
            round(sum(probs) / len(probs), 4) if probs else None),
        "brier": round(brier, 4) if brier is not None else None,
        "log_loss": round(logloss, 4) if logloss is not None else None,
        # Brecha de calibración: acierto real menos probabilidad
        # media predicha. Negativa = el modelo promete de más
        # (p. ej. overs de triples en la auditoría 2026-12-18).
        "calibration_gap": (
            round(won / n - sum(probs) / len(probs), 4)
            if probs else None),
        "roi_flat_one_side": round(profit / n, 4),
        "mean_ev": round(sum(r.get("ev") or 0.0 for r in closed) / n, 4),
        "small_sample": n < SMALL_SAMPLE_N,
    }


def _calibration_bins(rows: list[dict]) -> list[dict]:
    closed = [r for r in rows if r.get("result") in ("won", "lost")
              and r.get("fair_probability") is not None]
    bins = []
    for lo in (0.0, 0.40, 0.45, 0.50, 0.55, 0.60):
        hi = lo + (0.40 if lo == 0.0 else 0.05 if lo < 0.60 else 0.40)
        sub = [r for r in closed if lo <= r["fair_probability"] < hi]
        if sub:
            bins.append({
                "bin": f"{lo:.2f}-{hi:.2f}",
                "n": len(sub),
                "mean_predicted": round(
                    sum(r["fair_probability"] for r in sub) / len(sub), 4),
                "hit_rate": round(
                    sum(r["result"] == "won" for r in sub) / len(sub), 4),
            })
    return bins


def build_audit(conn: sqlite3.Connection) -> dict:
    conn.row_factory = sqlite3.Row
    raw = [dict(r) for r in conn.execute(
        "SELECT * FROM evaluations ORDER BY created_at, id")]
    rows = _dedupe(raw)
    one_side = _one_side(rows)

    usage = [dict(r) for r in conn.execute(
        "SELECT month, requests FROM oddspapi_usage ORDER BY month")]
    try:
        feed = [dict(r) for r in conn.execute(
            "SELECT observed_at, source, basketball_fixtures_observed,"
            " coverage_json FROM prop_coverage_snapshots"
            " ORDER BY observed_at DESC LIMIT 1")]
    except sqlite3.Error:
        feed = []

    by_competition: dict[str, dict] = {}
    for comp in sorted({r["competition"] or "sin dato" for r in rows}):
        sub = [r for r in rows if (r["competition"] or "sin dato") == comp]
        by_competition[comp] = {
            "fixtures": len({r["fixture_id"] for r in sub}),
            "sides_evaluated": len(sub),
            "status": dict(Counter(r["status"] for r in sub)),
        }
    by_family: dict[str, dict] = {}
    for family in sorted({r["market_family"] or "sin familia"
                          for r in rows}):
        sub = [r for r in rows
               if (r["market_family"] or "sin familia") == family]
        by_family[family] = {
            "sides_evaluated": len(sub),
            "status": dict(Counter(r["status"] for r in sub)),
            "one_side_closed": _metrics(
                [r for r in one_side
                 if (r["market_family"] or "sin familia") == family]),
        }

    non_alert = [r for r in rows if r["status"] != "alerta"]
    mentions: Counter = Counter()
    primary: Counter = Counter()
    uncategorised = 0
    for row in non_alert:
        cats = _categories(row.get("reason"))
        if not cats:
            uncategorised += 1
            continue
        mentions.update(cats)
        # Motivo principal: el primer fragmento del texto, no el orden
        # de la taxonomía.
        text = (row.get("reason") or "").lower()
        first = min(
            cats,
            key=lambda k: min(
                (text.find(f) for f in dict(
                    (key, frags) for key, _l, frags
                    in DISCARD_TAXONOMY)[k] if text.find(f) >= 0),
                default=10 ** 9))
        primary[first] += 1
    labels = {key: label for key, label, _f in DISCARD_TAXONOMY}

    # Cobertura declarada completa (también a cero, con motivo).
    def _declared(sub: list[dict], zero_label: str) -> dict:
        return {
            "fixtures": len({r["fixture_id"] for r in sub}),
            "sides_evaluated": len(sub),
            "status": dict(Counter(r["status"] for r in sub)),
            "declared_status": (
                "con evaluaciones registradas" if sub else zero_label),
        }

    declared_coverage = {
        "football_competitions": {
            name: _declared(
                [r for r in rows if r.get("competition") == name],
                "sin evaluaciones registradas: no mirado o sin "
                "cuota comparable, no significa sin valor")
            for name in FOOTBALL_COMPETITIONS},
        "nba_prop_markets": {
            stat: _declared(
                [r for r in rows
                 if r.get("market_family") == f"prop:{stat}"],
                "ciego: 0 lados evaluados (sin línea activa en el "
                "feed Winamax ES o sin evaluar); la referencia "
                "externa en sombra no lo convierte en alerta")
            for stat in PROP_MARKETS},
        "game_markets": {
            sport: {
                family: _declared(
                    [r for r in rows if r.get("sport") == sport
                     and r.get("market_family") == family],
                    "sin evaluaciones registradas en este deporte")
                for family in families}
            for sport, families in GAME_MARKET_FAMILIES.items()},
    }
    # Calibración por mercado: props por lado (over/under por
    # separado, porque el sesgo medido era de lado: overs de
    # triples prometían de más y las alertas vivían en unders;
    # ojo, over+under de una línea son complementos, n no es
    # independiente entre lados) y partido por deporte+familia
    # (totals/spreads mezclaban puntos NBA con goles de fútbol).
    calibration_by_market: dict[str, dict] = {}
    for stat in PROP_MARKETS:
        for side in ("over", "under"):
            sub = [r for r in rows
                   if r.get("market_family") == f"prop:{stat}"
                   and r.get("side") == side]
            calibration_by_market[f"prop:{stat}:{side}"] = _metrics(sub)
    for sport, families in GAME_MARKET_FAMILIES.items():
        for family in families:
            sub = [r for r in one_side if r.get("sport") == sport
                   and r.get("market_family") == family]
            calibration_by_market[f"{sport}:{family}"] = _metrics(sub)

    clv_rows = [r for r in rows if r.get("clv") is not None]
    closing_rows = [r for r in rows if r.get("closing_odds") is not None]
    prop_lines = {(r["fixture_id"], r["player"], r["market_family"],
                   r["line"]) for r in rows if r.get("player")}

    return {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "method": (
            "Solo lectura, sin gasto OddsPapi. Cobertura en partidos/"
            "líneas/lados deduplicados (primera foto por selección). "
            "Calibración con un lado por línea (props: over; partido "
            "a dos vías: primer resultado) para no contar complementos "
            "dos veces; 1X2 aparte. CLV nulo sin foto de cierre "
            "válida, nunca inventado."),
        "oddspapi_usage": usage,
        "coverage": {
            "evaluations_raw": len(raw),
            "sides_evaluated_deduped": len(rows),
            "fixtures": len({r["fixture_id"] for r in rows}),
            "prop_lines_unique": len(prop_lines),
            "status": dict(Counter(r["status"] for r in rows)),
            "by_competition": by_competition,
            "by_market_family": by_family,
            "declared": declared_coverage,
            "reference_labels": dict(Counter(
                r.get("reference_label") or "sin etiqueta" for r in rows)),
            "latest_prop_feed_snapshot": (
                {k: feed[0][k] for k in
                 ("observed_at", "source",
                  "basketball_fixtures_observed")}
                if feed else None),
        },
        "discards": {
            "non_alert_sides": len(non_alert),
            "uncategorised": uncategorised,
            "mentions": {labels[k]: v for k, v in mentions.most_common()},
            "primary_reason": {labels[k]: v
                               for k, v in primary.most_common()},
            "note": ("mentions cuenta cada motivo citado (una selección "
                     "puede tener varios bloqueos); primary_reason suma "
                     "el total de descartes categorizados."),
        },
        "calibration_one_side": {
            "overall": _metrics(one_side),
            "by_status": {
                status: _metrics([r for r in one_side
                                  if r["status"] == status])
                for status in ("alerta", "cerca", "sin valor")},
            "bins": _calibration_bins(one_side),
            "ev_bins": {
                label: _metrics([r for r in one_side
                                 if lo <= (r.get("ev") or -9) < hi])
                for label, lo, hi in (
                    ("ev<-5%", -9, -0.05), ("-5%..0%", -0.05, 0.0),
                    ("0%..3%", 0.0, 0.03), ("3%..5%", 0.03, 0.05),
                    ("5%..8%", 0.05, 0.08), ("8%..15%", 0.08, 0.15),
                    ("ev>15%", 0.15, 9))},
            "pick_rows_by_status": {
                # Cada alerta/cerca es un pick elegido (mayoría
                # «under» en props): se mide tal cual, sin reducir a
                # un lado por línea. No confundir con la calibración
                # de línea de arriba ni con la tabla alerts del panel.
                status: _metrics([r for r in rows
                                  if r["status"] == status])
                for status in ("alerta", "cerca")},
            "one_x_two_sides_closed": sum(
                1 for r in rows if r.get("market_family") == "1x2"
                and r.get("result") in ("won", "lost")),
        },
        "calibration_by_market": calibration_by_market,
        "clv": {
            "clv_n": len(clv_rows),
            "closing_odds_n": len(closing_rows),
            "note": ("Sin foto de cierre ≤60 min antes del inicio no hay "
                     "CLV medible; no se sustituye por otra referencia "
                     "sin etiquetarla como sombra."),
        },
    }


def format_audit_es(audit: dict) -> str:
    cov = audit["coverage"]
    cal = audit["calibration_one_side"]
    lines = [
        "Auditoría de cobertura/calibración (solo lectura, 0 OddsPapi):",
        f"- Cobertura: {cov['fixtures']} partidos, "
        f"{cov['prop_lines_unique']} líneas de prop únicas, "
        f"{cov['sides_evaluated_deduped']} lados evaluados "
        f"(de {cov['evaluations_raw']} filas brutas).",
        f"- Estados: {cov['status']}.",
        "- Por competición: " + "; ".join(
            f"{name}: {d['fixtures']} partidos/{d['sides_evaluated']} lados"
            for name, d in cov["by_competition"].items()) + ".",
        "- Descarte principal: " + "; ".join(
            f"{k}={v}" for k, v in
            list(audit["discards"]["primary_reason"].items())[:6]) + ".",
    ]
    for status in ("alerta", "cerca"):
        m = cal["pick_rows_by_status"][status]
        if m.get("n_closed"):
            lines.append(
                f"- Picks {status} cerrados (evaluaciones): "
                f"n={m['n_closed']}, acierto {m['hit_rate']:.1%}, "
                f"predicha {m['mean_predicted_probability']:.1%}, "
                f"Brier {m['brier']}, ROI plano "
                f"{m['roi_flat_one_side']:+.1%}"
                + (" [muestra pequeña]" if m["small_sample"] else "")
                + ".")
    declared = cov.get("declared") or {}
    blind = [stat for stat, d in
             (declared.get("nba_prop_markets") or {}).items()
             if not d["sides_evaluated"]]
    if blind:
        lines.append(
            "- Props NBA ciegas (0 lados evaluados): "
            + ", ".join(blind) + ".")
    unseen = [name for name, d in
              (declared.get("football_competitions") or {}).items()
              if not d["sides_evaluated"]]
    if unseen:
        lines.append(
            "- Fútbol sin evaluaciones registradas: "
            + ", ".join(unseen)
            + " (no mirado no es sin valor).")
    for key, m in (audit.get("calibration_by_market") or {}).items():
        if m.get("n_closed"):
            lines.append(
                f"- Calibración {key}: n={m['n_closed']}, acierto "
                f"{m['hit_rate']:.1%}, predicha "
                f"{m['mean_predicted_probability']:.1%}, brecha "
                f"{m['calibration_gap']:+.1%}"
                + (" [muestra pequeña]" if m["small_sample"] else "")
                + ".")
    lines.append(
        f"- CLV: n={audit['clv']['clv_n']} (sin foto de cierre válida "
        "no se inventa).")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", default="data/alerts.sqlite")
    parser.add_argument("--json", default=None,
                        help="ruta de salida JSON (opcional)")
    args = parser.parse_args(argv)
    conn = sqlite3.connect(f"file:{args.db}?mode=ro", uri=True)
    try:
        audit = build_audit(conn)
    finally:
        conn.close()
    print(format_audit_es(audit))
    if args.json:
        path = Path(args.json)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(audit, ensure_ascii=False, indent=2),
                        encoding="utf-8")
        print(f"JSON: {path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
