"""Modo estudio: informe de análisis de próximos partidos.

Como las pantallas de Props.Cash/Outlier, pero con las cuotas reales
de Winamax ES comparadas contra la referencia combinada
Pinnacle + Polymarket (Polymarket solo referencia informativa).

El estudio NO es una lista de recomendaciones: muestra todas las
selecciones comparables ordenadas por EV para que el usuario analice.
Solo lo que supera el umbral (+3 % por defecto) es «alerta», igual
que en el escaneo programado; lo que queda entre 0 y el umbral se
marca «cerca» como contexto, sin presentarlo como apuesta sugerida.
No envía alertas ni Telegram y nunca apuesta; sí registra
las selecciones evaluadas en SQLite (tabla `evaluations`, con
dedupe por ventana) para poder medir calibración sin sesgo.
"""
from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

from .oddspapi_scan import (StudyFixture, StudyResult,
                            format_prop_coverage,
                            normalize_player_name)

CANARY = ZoneInfo("Atlantic/Canary")

_STATUS_LABEL = {
    "alerta": "🔔 ALERTA",
    "cerca": "cerca",
    "sin valor": "sin valor",
}

# Máximo de filas de props por partido en el informe (las de mejor EV);
# el resto se resume en una nota para no inundar el chat.
MAX_PROP_ROWS = 15
# Ranking general inicial.
TOP_ROWS = 10


def _fmt_odds(value: float) -> str:
    return f"{value:.2f}".replace(".", ",")


def _fmt_pct(value: float, signed: bool = False) -> str:
    text = f"{value:+.1%}" if signed else f"{value:.1%}"
    return text.replace(".", ",")


def _fmt_num(value: float) -> str:
    return f"{value:.1f}".replace(".", ",")


_WEEKDAYS_ES = ("lun", "mar", "mié", "jue", "vie", "sáb", "dom")


def canary_time(moment: datetime) -> str:
    local = moment.astimezone(CANARY)
    return (f"{_WEEKDAYS_ES[local.weekday()]} "
            f"{local.strftime('%d/%m %H:%M')}")


def _injuries_for(fixture: StudyFixture, injuries: list[dict]) -> list[dict]:
    """Lesiones ESPN de los dos equipos del partido (cruce por nombre)."""
    teams = {normalize_player_name(fixture.team1),
             normalize_player_name(fixture.team2)}
    rows = []
    for row in injuries or []:
        team = normalize_player_name(row.get("team") or "")
        # ESPN da el nombre completo ("Los Angeles Lakers"); OddsPapi
        # a veces el corto ("LA Lakers"): vale contención en un sentido.
        if team and any(team == t or team in t or t in team for t in teams):
            rows.append(row)
    return rows


def format_estudio(result: StudyResult, *, generated_at: datetime,
                   candidate_label: str = "Winamax ES",
                   injuries: list[dict] | None = None,
                   window_hours: float = 36) -> str:
    """Informe markdown en español, legible en chat y en archivo."""
    threshold = result.ev_threshold
    lines: list[str] = []
    lines.append(f"# Estudio de partidos · {canary_time(generated_at)} "
                 "(hora canaria)")
    lines.append("")
    lines.append(
        f"Cuotas de **{candidate_label}** contra la referencia combinada "
        "Pinnacle + Polymarket (Polymarket solo como referencia de "
        "precios, nunca para apostar). Ventana: próximos "
        f"{window_hours:g} h · {len(result.fixtures)} partidos mirados "
        f"de {result.fixtures_seen} en ventana · "
        f"{result.requests_used} peticiones OddsPapi "
        f"(presupuesto {result.budget_after}/{result.budget_limit} "
        f"este mes, quedan {result.budget_limit - result.budget_after}).")
    lines.append("")
    lines.append(
        f"**Cómo leerlo:** 🔔 ALERTA = EV ≥ {_fmt_pct(threshold, signed=True)} "
        "**y doble confirmación**: en partidos, Pinnacle y Polymarket "
        "de acuerdo (con una sola referencia nunca ALERTA); en "
        "props NBA, la frecuencia reciente también supera lo que "
        "exige la cuota. Sin esa confirmación baja a «cerca» "
        "(observación para estudiar, **no una recomendación**), "
        "aunque el EV bruto parezca alto: el modelo de props no está "
        "validado y sus EV grandes se tratan con desconfianza. "
        "«Sin valor» = la cuota paga por debajo de la probabilidad "
        "justa. El ranking ordena por calidad/precisión, no por EV "
        "bruto. Esto es análisis, no apuestas colocadas.")
    for note in result.notes:
        lines.append(f"- Nota: {note}")
    lines.append("")
    lines.append("## Cobertura de props NBA")
    lines.append("")
    if result.basketball_fixtures_observed:
        lines.append(
            f"En {result.basketball_fixtures_observed} partido(s) NBA "
            f"con libro de {candidate_label}: "
            + format_prop_coverage(result.prop_coverage) + ".")
        lines.append(
            "Cuota real Winamax ES vía PulseScore (5 mercados: "
            "puntos, rebotes, asistencias, triples y PRA) fusionada "
            "con OddsPapi. Un mercado a cero significa sin línea "
            "activa en los feeds en esta pasada, no que no exista.")
    else:
        lines.append(
            "Cobertura no observada en esta pasada: ningún partido "
            f"NBA con libro de {candidate_label} entre los mirados. "
            "No mirado no es lo mismo que sin líneas en el feed.")
    lines.append("")

    # Ranking general por calidad/precisión (nivel + EV capado):
    # un EV de modelo sin confirmar no encabeza sobre un pick sharp.
    from .precision import quality_sort_key
    ranking: list[tuple[tuple, str, str]] = []
    for sel in result.all_selections:
        ranking.append((quality_sort_key(sel.assessment),
                        f"{sel.competition} · {sel.event} · {sel.market} · "
                        f"{sel.outcome} @ {_fmt_odds(sel.odds)} · "
                        f"prob. justa {_fmt_pct(sel.fair_probability)} · "
                        f"EV {_fmt_pct(sel.ev, signed=True)} · "
                        f"{_STATUS_LABEL[sel.status]} · "
                        f"confianza {sel.confidence} ({sel.reason_es})",
                        sel.status))
    for fixture in result.fixtures:
        for prop in fixture.props:
            ranking.append((quality_sort_key(prop.assessment),
                            f"NBA · {fixture.event} · {prop.player} · "
                            f"{prop.outcome} @ {_fmt_odds(prop.odds)} · "
                            f"proyección {_fmt_num(prop.projection_mean)} · "
                            f"EV conservador "
                            f"{_fmt_pct(prop.conservative_ev, signed=True)} "
                            f"(modelo {_fmt_pct(prop.ev, signed=True)}) · "
                            f"{_STATUS_LABEL[prop.status]} · "
                            f"confianza {prop.confidence} "
                            f"({prop.reason_es})"
                            + (f" · Betfair ref. "
                               f"@{_fmt_odds(prop.betfair_odds)} "
                               "(solo comparación)"
                               if getattr(prop, "betfair_odds", None)
                               else ""), prop.status))
    ranking.sort(key=lambda row: row[0], reverse=True)
    lines.append("## Mejores picks del estudio (por precisión)")
    lines.append("")
    if ranking:
        counts = {st: sum(1 for _, _, s in ranking if s == st)
                  for st in ("alerta", "cerca", "sin valor")}
        lines.append(
            f"{counts['alerta']} alerta(s) · {counts['cerca']} en "
            f"observación · {counts['sin valor']} sin valor, de "
            f"{len(result.fixtures)} partidos mirados de "
            f"{result.fixtures_seen} en ventana. Se muestran todas "
            "las alertas y observaciones (máx. 30); sin valor queda "
            "en las tablas por partido.")
        lines.append("")
        shown = [r for r in ranking if r[2] in ("alerta", "cerca")][:30]
        if not shown:
            shown = ranking[:TOP_ROWS]
        for _, text, _status in shown:
            lines.append(f"- {text}")
        if not any("🔔 ALERTA" in text for _, text, _ in ranking):
            lines.append("")
            lines.append(
                "Nada supera el umbral de alerta en esta pasada: lo de "
                "arriba es lo más cercano, para estudiar, no para "
                "apostar por sistema.")
    else:
        lines.append("Sin selecciones comparables en esta pasada "
                     "(sin cuotas activas o sin referencias).")
    lines.append("")

    lines.extend(_combinadas_lines(result, candidate_label))

    football = [f for f in result.fixtures if f.sport == "football"]
    basketball = [f for f in result.fixtures if f.sport == "basketball"]
    if football:
        lines.append("## Fútbol")
        lines.append("")
        for fixture in football:
            lines.extend(_fixture_lines(fixture, candidate_label))
    if basketball:
        lines.append("## NBA")
        lines.append("")
        for fixture in basketball:
            lines.extend(_fixture_lines(fixture, candidate_label))
            hurt = _injuries_for(fixture, injuries or [])
            if hurt:
                lines.append("Lesiones según ESPN (parte diario):")
                for row in hurt:
                    detail = f" · {row['detail']}" if row.get("detail") else ""
                    lines.append(f"- {row.get('player')} ({row.get('team')}): "
                                 f"{row.get('status')}{detail}")
                lines.append("")
            if fixture.prop_coverage_observed:
                lines.append(
                    "Cobertura de props en este partido: "
                    + format_prop_coverage(fixture.prop_coverage)
                    + ".")
                lines.append("")
            if fixture.props:
                lines.append(
                    f"Props activas de {candidate_label} (PulseScore/OddsPapi) "
                    f"({fixture.props_seen} líneas; ordenadas por "
                    "precisión. ALERTA solo con doble confirmación: "
                    "modelo + frecuencia reciente; el EV conservador "
                    "es el menor entre ambos):")
                lines.append("")
                lines.append("| Jugador | Mercado | Línea | Cuota | "
                             "Proyección | EV conservador (modelo) | "
                             "Estado | Confianza y motivo | Frecuencia |")
                lines.append("|---|---|---|---|---|---|---|---|---|")
                for prop in fixture.props[:MAX_PROP_ROWS]:
                    lines.append(
                        f"| {prop.player} | {prop.outcome} | "
                        f"{_fmt_num(prop.line)} | {_fmt_odds(prop.odds)} | "
                        f"{_fmt_num(prop.projection_mean)} | "
                        f"{_fmt_pct(prop.conservative_ev, signed=True)} "
                        f"({_fmt_pct(prop.ev, signed=True)}) | "
                        f"{_STATUS_LABEL[prop.status]} | "
                        f"{prop.confidence}: {prop.reason_es} | "
                        f"{prop.hit_rate or '—'} |")
                if len(fixture.props) > MAX_PROP_ROWS:
                    lines.append(
                        f"\n…y {len(fixture.props) - MAX_PROP_ROWS} lados "
                        "más de menor precisión, omitidos del informe.")
                lines.append("")
            elif fixture.props_seen == 0:
                lines.append(
                    f"Sin props activas de {candidate_label} en este "
                    "partido. Para estudiar la frecuencia de un jugador "
                    "a mano: `python3 main.py --player-hit-rate "
                    "\"Nombre Apellido\" --stat points --line 27.5` "
                    "(stats: points, rebounds, assists, threes, pra).")
                lines.append("")
    lines.append("---")
    lines.append(
        "Recuerda: ALERTA exige doble confirmación. La frecuencia "
        "reciente (tipo 15 de 20) ya no es solo contexto en props: "
        "si contradice la cuota, el pick baja a observación aunque "
        "el modelo vea mucho EV.")
    return "\n".join(lines) + "\n"


def _combinadas_lines(result: StudyResult,
                      candidate_label: str) -> list[str]:
    """Combinadas dobles >1,50 de partidos distintos (pedido 2026-12-13)."""
    min_odds = _fmt_odds(result.combinada_min_odds)
    lines = [f"## Combinadas dobles >{min_odds}", ""]
    lines.append(
        "Dos selecciones de **partidos distintos** (nunca del mismo: "
        "estarían correlacionadas), cada pata con probabilidad justa "
        f"≥ {_fmt_pct(result.combinada_min_leg_probability)} "
        "(estadística muy favorable) y cuota total de "
        f"{candidate_label} por encima de {min_odds}, ordenadas por "
        "EV combinado.")
    lines.append("")
    lines.append(
        "⚠️ Aviso honesto: combinar multiplica también el margen de "
        "la casa, así que una combinada solo tiene valor si las patas "
        "ya están bien pagadas por separado. Cuota alta no significa "
        "buena apuesta: manda el EV combinado, con el mismo marcado "
        "alerta / cerca / sin valor que el resto del estudio.")
    lines.append("")
    if not result.combinadas:
        lines.append(
            "Sin combinadas que cumplan los filtros en esta pasada "
            "(hacen falta al menos dos partidos mirados con patas de "
            f"probabilidad justa ≥ "
            f"{_fmt_pct(result.combinada_min_leg_probability)} y cuota "
            f"total >{min_odds}).")
        lines.append("")
        return lines
    best = result.combinadas[0]
    if best.ev < 0:
        lines.append(
            "Ninguna combinada llega a EV positivo en esta pasada; "
            "la mejor encontrada sigue en negativo, así que no hay "
            "combinada que merezca la pena según la referencia. Se "
            "muestra para estudiar, no como recomendación.")
        lines.append("")
    elif best.ev < result.ev_threshold:
        lines.append(
            "Ninguna combinada supera el umbral de alerta; las de "
            "abajo quedan «cerca» como contexto, no como "
            "recomendación.")
        lines.append("")
    for index, combinada in enumerate(result.combinadas, start=1):
        lines.append(
            f"{index}. **Cuota total {_fmt_odds(combinada.combined_odds)}** "
            f"· probabilidad conjunta estimada "
            f"{_fmt_pct(combinada.joint_probability)} · "
            f"EV combinado {_fmt_pct(combinada.ev, signed=True)} · "
            f"{_STATUS_LABEL[combinada.status]} · "
            f"confianza {combinada.confidence} ({combinada.reason_es})")
        for leg in combinada.legs:
            lines.append(
                f"   - {leg.competition} · {leg.event} · {leg.market} · "
                f"{leg.outcome} @ {_fmt_odds(leg.odds)} · "
                f"prob. justa {_fmt_pct(leg.fair_probability)} · "
                f"EV individual {_fmt_pct(leg.ev, signed=True)}")
    lines.append("")
    return lines


def _fixture_lines(fixture: StudyFixture, candidate_label: str) -> list[str]:
    lines = [f"### {fixture.competition} · {fixture.event} · "
             f"{canary_time(fixture.start)} (Canarias)", ""]
    for note in fixture.notes:
        lines.append(f"- Nota: {note}")
    if fixture.notes:
        lines.append("")
    if fixture.selections:
        lines.append(f"| Mercado | Selección | {candidate_label} | "
                     "Prob. justa | EV | Estado | Confianza y motivo | "
                     "Referencia |")
        lines.append("|---|---|---|---|---|---|---|---|")
        for sel in fixture.selections:
            lines.append(
                f"| {sel.market} | {sel.outcome} | {_fmt_odds(sel.odds)} | "
                f"{_fmt_pct(sel.fair_probability)} | "
                f"{_fmt_pct(sel.ev, signed=True)} | "
                f"{_STATUS_LABEL[sel.status]} | "
                f"{sel.confidence}: {sel.reason_es} | {sel.reference} |")
        lines.append("")
    return lines


def save_estudio(markdown: str, output_dir: str | Path,
                 generated_at: datetime | None = None) -> Path:
    """Guarda el informe en estudios/AAAA-MM-DD-HHMM.md (hora canaria)."""
    moment = (generated_at or datetime.now(timezone.utc)).astimezone(CANARY)
    directory = Path(output_dir)
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / moment.strftime("%Y-%m-%d-%H%M.md")
    path.write_text(markdown, encoding="utf-8")
    return path
