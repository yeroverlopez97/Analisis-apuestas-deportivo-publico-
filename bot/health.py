"""Comprobación de salud sin red ni gasto de presupuesto.

Verifica invariantes que el panel da por hechos: exportaciones
presentes y parseables, alerta vigente única y futura, duplicados,
caducadas no vigentes, cobertura declarada (ocho competiciones de fútbol y cinco
props NBA, también a cero), respaldo visible de la alerta vigente,
cierre pendiente y presupuesto OddsPapi dentro del límite.
"""
from __future__ import annotations

import calendar
import json
from datetime import date, datetime, timedelta, timezone
from pathlib import Path


def _load(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


# Contrato de cobertura (bot/performance.py): las cinco ligas y las
# cinco props acordadas se declaran siempre, también a cero con
# motivo; si desaparecen de la exportación, es un fallo, no un cero.
_FOOTBALL_LEAGUES = ("LaLiga", "Premier League", "Bundesliga",
                     "Serie A", "Ligue 1", "Champions League",
                     "Europa League", "Conference League")
_PROP_MARKETS = ("player_points", "player_rebounds", "player_assists",
                 "player_threes", "player_points_rebounds_assists")
# Sin observación del feed en >48 h: dos días de escaneos sin mirar
# props NBA (o sin registrar la foto). Aviso, no fallo.
_FEED_STALE_HOURS = 48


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
    exports: dict[str, dict] = {}
    if alerts_path.exists():
        try:
            exports["alertas"] = _load(alerts_path)
            alerts = exports["alertas"].get("alerts", [])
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
        # Respaldo visible: ninguna alerta cuenta como entregada sin
        # su porqué; en props, además la frecuencia reciente.
        if not a.get("reason"):
            problems.append(
                f"alerta vigente sin respaldo (reason): {a.get('event')}")
        if a.get("player") and not a.get("hit_rate"):
            warnings.append(
                "alerta vigente de jugador sin frecuencia 5/10/20: "
                f"{a.get('player')} ({a.get('event')})")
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
            perf = exports.get("rendimiento") or _load(perf_path)
            exports["rendimiento"] = perf
            cov = perf.get("coverage", {})
            checks["evaluaciones_deduplicadas"] = cov.get(
                "evaluations_deduped_total")
            checks["clv_n"] = cov.get("alerts_clv_n")
            if cov.get("alerts_total") != len(alerts):
                problems.append(
                    "rendimiento y alertas no cuadran: "
                    f"{cov.get('alerts_total')} frente a {len(alerts)}")
            football = perf.get("football_by_competition") or {}
            missing = [lg for lg in _FOOTBALL_LEAGUES
                       if lg not in football]
            checks["ligas_declaradas"] = (
                len(_FOOTBALL_LEAGUES) - len(missing))
            if missing:
                problems.append(
                    "cobertura de fútbol incompleta, faltan: "
                    + ", ".join(missing))
            market_cov = perf.get("market_coverage") or {}
            prop_markets = market_cov.get("prop_markets") or {}
            missing_props = [m for m in _PROP_MARKETS
                             if m not in prop_markets]
            checks["props_declaradas"] = (
                len(_PROP_MARKETS) - len(missing_props))
            if missing_props:
                problems.append(
                    "cobertura de props incompleta, faltan: "
                    + ", ".join(missing_props))
            feed_obs = market_cov.get("latest_feed_observation")
            if not feed_obs:
                warnings.append(
                    "cobertura del feed sin observación registrada "
                    "todavía: no decir «sin líneas» hasta que un "
                    "escaneo/estudio con NBA guarde la foto")
                checks["feed_observacion_edad_horas"] = None
            else:
                try:
                    observed = datetime.fromisoformat(
                        str(feed_obs.get("observed_at")).replace(
                            "Z", "+00:00"))
                    if observed.tzinfo is None:
                        observed = observed.replace(
                            tzinfo=timezone.utc)
                    age = (now - observed).total_seconds() / 3600
                    checks["feed_observacion_edad_horas"] = round(age, 1)
                    if age > _FEED_STALE_HOURS:
                        warnings.append(
                            f"última observación del feed hace "
                            f"{age:.0f} h: la cobertura de props "
                            "puede estar vieja")
                except ValueError:
                    warnings.append(
                        "observación del feed sin hora válida")
            # Cierre: evaluaciones pasadas sin cerrar (con motivo).
            pending_reasons = cov.get("pending_reasons") or {}
            past_pending = sum(
                n for reason, n in pending_reasons.items()
                if reason != "partido aún no jugado")
            checks["evaluaciones_pasadas_sin_cerrar"] = past_pending
            if past_pending:
                warnings.append(
                    f"{past_pending} evaluaciones pasadas sin cerrar "
                    "(motivo en pending_reasons); se reintenta al "
                    "empezar cada escaneo/estudio")
        except (ValueError, OSError) as exc:
            problems.append(f"panel-rendimiento.json no parseable: {exc}")
    # Frescura: una exportación vieja no debe presentarse como al día.
    # Aviso (no fallo) si falta generated_at, no parsea o supera 18 h,
    # el mismo umbral que el panel usa para pedir refresco del estudio.
    for name, path in (("alertas", alerts_path),
                       ("rendimiento", perf_path)):
        if not path.exists():
            continue
        data = exports.get(name)
        if data is None:
            try:
                data = _load(path)
            except (ValueError, OSError):
                continue  # ya consta como problema arriba
        raw = data.get("generated_at")
        try:
            generated = datetime.fromisoformat(
                str(raw).replace("Z", "+00:00"))
            if generated.tzinfo is None:
                generated = generated.replace(tzinfo=timezone.utc)
        except ValueError:
            warnings.append(
                f"exportación de {name} sin hora de generación válida: "
                "no darla por al día")
            continue
        age_hours = (now - generated).total_seconds() / 3600
        checks[f"{name}_edad_horas"] = round(age_hours, 1)
        if age_hours > 18:
            warnings.append(
                f"exportación de {name} vieja ({age_hours:.0f} h): "
                "refrescar antes de darla por al día")
        elif age_hours < -1:
            warnings.append(
                f"exportación de {name} con hora futura "
                f"({abs(age_hours):.0f} h): revisar el reloj")
    # Contexto gratuito en sombra: si falta o está viejo se avisa,
    # pero nunca bloquea alertas (no forma parte de la precisión).
    context_path = base / "data" / "contexto-fuentes.json"
    if not context_path.exists():
        warnings.append(
            "sin foto de fuentes gratuitas: ejecutar "
            "--fuentes-gratis o esperar al próximo escaneo")
        checks["contexto_fuentes_edad_horas"] = None
    else:
        try:
            context = _load(context_path)
            generated = datetime.fromisoformat(
                str(context.get("generated_at")).replace("Z", "+00:00"))
            if generated.tzinfo is None:
                generated = generated.replace(tzinfo=timezone.utc)
            age = (now - generated).total_seconds() / 3600
            checks["contexto_fuentes_edad_horas"] = round(age, 1)
            cov = context.get("coverage") or {}
            checks["contexto_partidos"] = (
                (cov.get("football_matches") or 0)
                + (cov.get("nba_matches") or 0))
            if age > 18:
                warnings.append(
                    f"foto de fuentes gratuitas vieja ({age:.0f} h)")
            names = {x.get("id") for x in context.get("sources") or []}
            missing_sources = {"espn_summary", "open_meteo", "hoops_menu",
                               "hoops_nightly", "openfootball",
                               "openligadb"} - names
            if missing_sources:
                warnings.append(
                    "foto de fuentes incompleta, faltan: "
                    + ", ".join(sorted(missing_sources)))
        except Exception as exc:
            warnings.append(f"contexto de fuentes no comprobable: {exc}")
    # PulseScore: cuota real 5 mercados. Foto vieja = puntos/
    # asistencias/PRA pueden estar ciegos otra vez: aviso claro.
    pulse_path = base / "data" / "pulsescore-contexto.json"
    if not pulse_path.exists():
        warnings.append(
            "sin foto PulseScore: puntos/asistencias/PRA sin cuota "
            "real Winamax ES (solo rebotes/triples vía OddsPapi)")
        checks["pulsescore_edad_horas"] = None
    else:
        try:
            pulse = _load(pulse_path)
            fetched = datetime.fromisoformat(
                str(pulse.get("fetched_at")).replace("Z", "+00:00"))
            if fetched.tzinfo is None:
                fetched = fetched.replace(tzinfo=timezone.utc)
            age = (now - fetched).total_seconds() / 3600
            checks["pulsescore_edad_horas"] = round(age, 1)
            cov = pulse.get("coverage_active_markets") or {}
            checks["pulsescore_mercados"] = {
                k: cov.get(k, 0) for k in
                ("points", "rebounds", "assists", "threes", "pra")}
            if age > 18:
                warnings.append(
                    f"foto PulseScore vieja ({age:.0f} h): refrescar "
                    "antes de dar los 5 mercados por cubiertos")
            if not all(cov.get(k) for k in
                       ("points", "assists", "pra")):
                warnings.append(
                    "PulseScore sin puntos/asistencias/PRA activos "
                    "en la última foto: mercado ciego declarado")
        except Exception as exc:
            warnings.append(f"PulseScore no comprobable: {exc}")
    # Fuentes nuevas en sombra (LUMA/beyondELO, 2026-12-18): foto
    # diaria; si falta o está vieja se avisa, nunca bloquea alertas.
    # beyondELO sin clave es estado esperado, no aviso.
    extra_path = base / "data" / "fuentes-nuevas-sombra.json"
    if not extra_path.exists():
        warnings.append(
            "sin foto de fuentes nuevas en sombra: ejecutar "
            "python3 -m bot.extra_sources_shadow")
        checks["fuentes_nuevas_edad_horas"] = None
    else:
        try:
            extra = _load(extra_path)
            generated = datetime.fromisoformat(
                str(extra.get("generated_at")).replace("Z", "+00:00"))
            if generated.tzinfo is None:
                generated = generated.replace(tzinfo=timezone.utc)
            age = (now - generated).total_seconds() / 3600
            checks["fuentes_nuevas_edad_horas"] = round(age, 1)
            luma = extra.get("nba_luma") or {}
            checks["luma_jugadores"] = (
                (luma.get("loki_players") or 0)
                + (luma.get("arc_players") or 0))
            checks["beyondelo_estado"] = (
                "ok" if (extra.get("football_beyondelo") or {}).get("ok")
                else (extra.get("football_beyondelo") or {}).get(
                    "status", "error"))
            if age > 36:
                warnings.append(
                    f"foto de fuentes nuevas vieja ({age:.0f} h)")
            if not luma.get("ok"):
                warnings.append(
                    "LUMA NBA sin datos en la última foto de fuentes "
                    "nuevas (sombra; el resto sigue)")
            names = {x.get("id") for x in extra.get("sources") or []}
            missing_extra = {"luma_arc_loki", "beyondelo"} - names
            if missing_extra:
                warnings.append(
                    "foto de fuentes nuevas incompleta, faltan: "
                    + ", ".join(sorted(missing_extra)))
        except Exception as exc:
            warnings.append(f"fuentes nuevas no comprobables: {exc}")
    # Cachés/coste fijo del próximo escaneo: una ruta mal escrita o
    # un catálogo incompatible pueden comerse el pacing sin mirar
    # partidos (fallo real 2026-12-16). Sin red.
    try:
        config = _load(base / "config.json")
        sources = config.get("data_sources", {})
        scan_cfg = sources.get("oddspapi", {}).get("scan", {})
        fixed = 0
        for label, raw in (
                ("catálogo", scan_cfg.get("catalog_cache")),
                ("fixtures", scan_cfg.get("fixtures_cache"))):
            if raw and not (base / raw).exists():
                warnings.append(
                    f"caché de {label} no existe en la ruta de config "
                    f"({raw}): el próximo escaneo gastaría en "
                    "redescubrirla")
                fixed += 3 if label == "catálogo" else 2
        catalog_path = base / scan_cfg.get(
            "catalog_cache", "data/cache/oddspapi/catalog.json")
        if catalog_path.exists():
            catalog = _load(catalog_path)
            checks["catalogo_version"] = catalog.get("catalog_version")
            if catalog.get("catalog_version") not in (None, 1, 2):
                warnings.append("versión de catálogo incompatible")
        fixtures_path = base / scan_cfg.get(
            "fixtures_cache", "data/cache/oddspapi/fixtures.json")
        ttl = float(scan_cfg.get("fixtures_cache_ttl_hours", 11))
        if fixtures_path.exists():
            entries = _load(fixtures_path)
            ages = []
            for entry in entries.values():
                fetched = datetime.fromisoformat(entry["fetched_at"])
                if fetched.tzinfo is None:
                    fetched = fetched.replace(tzinfo=timezone.utc)
                ages.append((now - fetched).total_seconds() / 3600)
            checks["fixtures_cache_edad_horas"] = (
                round(max(ages), 1) if ages else None)
            if not ages or max(ages) > ttl:
                fixed += 2
        checks["coste_fijo_proximo_escaneo"] = fixed
        if fixed >= 4:
            warnings.append(
                f"coste fijo previsto del próximo escaneo: {fixed} "
                "peticiones antes de mirar cuotas; puede dejarlo "
                "sin partidos con el pacing actual")
    except Exception as exc:
        warnings.append(f"cachés no comprobables: {exc}")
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
    if c.get("ligas_declaradas") is not None:
        lines.append(
            f"Cobertura declarada: {c.get("ligas_declaradas")}/8 competiciones fútbol · "
            f"{c.get('props_declaradas')}/5 props NBA · "
            "observación del feed: "
            + ("sin registrar"
               if c.get("feed_observacion_edad_horas") is None
               else f"hace {c.get('feed_observacion_edad_horas')} h")
            + f" · pasadas sin cerrar: "
              f"{c.get('evaluaciones_pasadas_sin_cerrar')}")
    if c.get("pulsescore_edad_horas") is not None:
        cov = c.get("pulsescore_mercados") or {}
        lines.append(
            f"PulseScore Winamax ES: foto hace "
            f"{c.get('pulsescore_edad_horas')} h · mercados activos "
            f"puntos {cov.get('points', 0)}, rebotes "
            f"{cov.get('rebounds', 0)}, asistencias "
            f"{cov.get('assists', 0)}, triples {cov.get('threes', 0)}, "
            f"PRA {cov.get('pra', 0)}")
    if c.get("contexto_fuentes_edad_horas") is not None:
        lines.append(
            f"Fuentes gratuitas: foto hace "
            f"{c.get('contexto_fuentes_edad_horas')} h · "
            f"{c.get('contexto_partidos')} partidos con contexto "
            "(sombra, no crea alertas)")
    if c.get("fuentes_nuevas_edad_horas") is not None:
        lines.append(
            f"Fuentes nuevas sombra: foto hace "
            f"{c.get('fuentes_nuevas_edad_horas')} h · LUMA "
            f"{c.get('luma_jugadores')} filas jugador · beyondELO "
            f"{c.get('beyondelo_estado')} (no crea alertas)")
    if c.get("alertas_edad_horas") is not None or \
            c.get("rendimiento_edad_horas") is not None:
        lines.append(
            "Exportaciones: alertas hace "
            f"{c.get('alertas_edad_horas')} h · rendimiento hace "
            f"{c.get('rendimiento_edad_horas')} h")
    lines += [f"AVISO: {w}" for w in report.get("warnings", [])]
    lines += [f"FALLO: {p}" for p in report["problems"]]
    return "\n".join(lines)
