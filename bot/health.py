"""Comprobación de salud sin red ni gasto de presupuesto.

Verifica invariantes que el panel da por hechos: exportaciones
presentes y parseables, alerta vigente única y futura, duplicados,
caducadas no vigentes y presupuesto OddsPapi dentro del límite.
"""
from __future__ import annotations

import calendar
import json
from datetime import date, datetime, timedelta, timezone
from pathlib import Path


def _load(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def health_report(base: Path, conn, monthly_limit: int = 250,
                  now: datetime | None = None) -> dict:
    now = now or datetime.now(timezone.utc)
    problems: list[str] = []
    warnings: list[str] = []
    checks: dict = {}
    alerts_path = base / "data" / "panel-alertas.json"
    perf_path = base / "data" / "panel-rendimiento.json"
    for name, path in (("alertas", alerts_path), ("rendimiento", perf_path)):
        if not path.exists():
            problems.append(f"falta exportación de {name}: {path.name}")
    alerts = []
    if alerts_path.exists():
        try:
            alerts = _load(alerts_path).get("alerts", [])
        except (ValueError, OSError) as exc:
            problems.append(f"panel-alertas.json no parseable: {exc}")
    keys = [(a.get("event"), a.get("player"), a.get("market"),
             a.get("outcome")) for a in alerts
            if a.get("vigencia") == "vigente"]
    if len(keys) != len(set(keys)):
        problems.append("alerta vigente duplicada en la exportación")
    for a in alerts:
        if a.get("vigencia") != "vigente":
            continue
        start = a.get("start_time")
        try:
            starts = datetime.fromisoformat(str(start).replace("Z", "+00:00"))
        except ValueError:
            problems.append(f"alerta vigente sin hora válida: {a.get('event')}")
            continue
        if starts <= now:
            problems.append(f"alerta caducada marcada vigente: {a.get('event')}")
    checks["alertas"] = len(alerts)
    checks["vigentes"] = len(keys)
    checks["cerradas"] = sum(1 for a in alerts if a.get("vigencia") == "cerrada")
    if perf_path.exists():
        try:
            perf = _load(perf_path)
            cov = perf.get("coverage", {})
            checks["evaluaciones_deduplicadas"] = cov.get(
                "evaluations_deduped_total")
            checks["clv_n"] = cov.get("alerts_clv_n")
            if cov.get("alerts_total") != len(alerts):
                problems.append(
                    "rendimiento y alertas no cuadran: "
                    f"{cov.get('alerts_total')} frente a {len(alerts)}")
        except (ValueError, OSError) as exc:
            problems.append(f"panel-rendimiento.json no parseable: {exc}")
    try:
        from bot.oddspapi import OddsPapiBudget
        used = OddsPapiBudget(conn, monthly_limit=monthly_limit).used_this_month(now.date())
        checks["oddspapi_usadas"] = used
        checks["oddspapi_limite"] = monthly_limit
        if used > monthly_limit:
            problems.append(f"presupuesto OddsPapi superado: {used}/{monthly_limit}")
        # Semáforo de coste (aviso, no fallo): peticiones restantes por
        # hueco que queda del mes (2 escaneos/día + extra del domingo).
        # El pacing del escaneo no reserva para domingos/estudios; esto
        # avisa antes de agotar. Ver docs/operaciones-calidad.md.
        today = now.date()
        last_day = calendar.monthrange(today.year, today.month)[1]
        days_left = last_day - today.day + 1
        sundays = sum(
            1 for offset in range(days_left)
            if (today + timedelta(days=offset)).weekday() == 6)
        slots = days_left * 2 + sundays
        remaining = monthly_limit - used
        ratio = remaining / slots if slots else 0.0
        level = ("verde" if ratio >= 6 else "ámbar" if ratio >= 4
                 else "rojo" if ratio >= 2 else "crítico")
        checks["oddspapi_restantes"] = remaining
        checks["oddspapi_huecos_mes"] = slots
        checks["oddspapi_por_hueco"] = round(ratio, 2)
        checks["oddspapi_semaforo"] = level
        if level != "verde":
            warnings.append(
                f"presupuesto OddsPapi en {level}: quedan {remaining} "
                f"peticiones para {slots} huecos del mes "
                f"({ratio:.1f} por hueco); sin extras manuales con red")
    except Exception as exc:  # salud nunca tumba el bot
        problems.append(f"presupuesto no comprobable: {exc}")
    return {"ok": not problems, "problems": problems, "warnings": warnings,
            "checks": checks,
            "checked_at": now.isoformat()}


def format_health_es(report: dict) -> str:
    c = report["checks"]
    lines = [
        "Salud del bot: " + ("OK" if report["ok"] else "CON FALLOS"),
        f"Alertas exportadas: {c.get('alertas')} "
        f"(vigentes {c.get('vigentes')}, cerradas {c.get('cerradas')})",
        f"Evaluaciones deduplicadas: {c.get('evaluaciones_deduplicadas')} · "
        f"CLV n={c.get('clv_n')}",
        f"OddsPapi: {c.get('oddspapi_usadas')}/{c.get('oddspapi_limite')} "
        "peticiones este mes",
    ]
    if c.get("oddspapi_semaforo"):
        lines.append(
            f"Presupuesto: quedan {c.get('oddspapi_restantes')} para "
            f"{c.get('oddspapi_huecos_mes')} huecos del mes "
            f"({c.get('oddspapi_por_hueco')} por hueco, "
            f"semáforo {c.get('oddspapi_semaforo')})")
    lines += [f"AVISO: {w}" for w in report.get("warnings", [])]
    lines += [f"FALLO: {p}" for p in report["problems"]]
    return "\n".join(lines)
