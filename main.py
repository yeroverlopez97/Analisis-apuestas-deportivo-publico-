#!/usr/bin/env python3
"""Bot de análisis deportivo — SOLO ALERTAS, nunca coloca apuestas.

Uso:
  python3 main.py --demo            # datos ficticios, sin clave ni registro
  python3 main.py                   # con ODDS_API_KEY: una ronda prepartido+directo
  python3 main.py --budget-check    # cuánto costaría el polling en directo
  python3 main.py --list-alerts
  python3 main.py --close-alert ID --closing-odds 1.95 --result won
  python3 main.py --fetch-chat-ids  # tras crear el bot y escribirle /start
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

from bot.budget import (
    CreditGuard,
    estimate_credits,
    min_interval_seconds_for_budget,
    projected_monthly_credits,
)
from bot.config import api_key_from_env, load_config
from bot.espn_nba import EspnNbaClient, EspnNbaError, NbaWithEspnFallback
from bot.estudio import format_estudio, save_estudio
from bot.dunkapi_shadow import format_dunkapi_es, refresh_dunkapi
from bot.free_sources import export_free_context, format_free_context_es
from bot.performance import close_all_evaluations, \
    export_panel_performance
from bot.nba_official import NbaOfficialClient, NbaOfficialError
from bot.health import format_health_es, health_report
from bot.hit_rate import STAT_ALIASES, hit_rate as compute_hit_rate
from bot.mymatch import (MyMatchConfig, export_mymatch, format_mymatch_es,
                         generate as generate_mymatch)
from bot.extra_sources_shadow import (format_extra_sources_es,
                                      refresh_extra_sources_if_stale)
from bot.oddspapi import OddsPapiBudget, OddsPapiClient, OddsPapiError
from bot.oddspapi_scan import (COMPETITIONS, EspnPropContext,
                              OddsPapiScanner,
                              format_prop_coverage)
from bot.panel_sync import export_panel_alerts
from bot.precision import PrecisionConfig
from bot.pitchapi_shadow import (format_pitchapi_es, merge_into_free_context,
                                 refresh_pitchapi)
from bot.propline import PropLineTracker
from bot.pulsescore_shadow import (PulseScorePropFeed,
                                   format_pulsescore_es,
                                   refresh_pulsescore)
from bot.providers import TheOddsApiProvider, bookmaker_aliases, get_provider
from bot.storage import (
    close_football_evaluations, connect, evaluation_calibration,
    insert_alert, list_alerts, record_evaluations,
    record_prop_coverage, update_closing,
)
from bot.telegram import TelegramNotifier

BASE = Path(__file__).resolve().parent


def _export_panel(conn) -> None:
    """Deja alertas y rendimiento listos para el panel."""
    path = export_panel_alerts(conn, BASE / "data" / "panel-alertas.json")
    print(f"Alertas exportadas para el panel: {path}")
    perf_path = export_panel_performance(
        conn, BASE / "data" / "panel-rendimiento.json")
    print(f"Rendimiento exportado para el panel: {perf_path}")


def _auto_close_nba(conn, config: dict) -> dict | None:
    """Cierre total ESPN al empezar --scan y --estudio.

    Cierra props NBA (alertas y evaluaciones), partidos NBA y
    fútbol ya jugados, aplica CLV solo con foto <=60 min antes del
    inicio y exporta alertas+rendimiento. Sin gasto OddsPapi. Si
    una fuente ESPN falla se avisa y se sigue: el escaneo no
    depende del cierre.
    """
    sources = config.get("data_sources", {})
    espn = EspnNbaClient(
        cache_dir=BASE / sources.get("espn_nba", {}).get(
            "cache_dir", "data/cache/espn-nba"))
    football_client = None
    try:
        from bot.espn_football import EspnFootballClient
        football_client = EspnFootballClient(
            cache_dir=BASE / sources.get("espn_football", {}).get(
                "cache_dir", "data/cache/espn-football"))
    except Exception as exc:
        print(f"Aviso: cliente ESPN fútbol no disponible: {exc}",
              file=sys.stderr)
    try:
        report = close_all_evaluations(
            conn, prop_context=EspnPropContext(espn),
            nba_client=espn, football_client=football_client)
    except Exception as exc:  # el cierre nunca debe tumbar el escaneo
        print(f"Aviso: cierre automático no disponible: {exc}",
              file=sys.stderr)
        return None
    for error in report.get("errors", []):
        print(f"Aviso: cierre automático: {error}", file=sys.stderr)
    props = report.get("nba_props") or {}
    games = report.get("nba_games") or {}
    football = report.get("football") or {}
    closed = (props.get("closed", 0) + games.get("closed", 0)
              + football.get("closed", 0))
    if closed:
        print(f"Cierre automático ESPN: {closed} fila(s) cerrada(s) "
              f"(props NBA {props.get('closed', 0)}, partidos NBA "
              f"{games.get('closed', 0)}, fútbol "
              f"{football.get('closed', 0)}).")
        for detail in props.get("details", []):
            print(f"  {detail['player']} · {detail['event']} · "
                  f"@{detail['odds']:.2f}: {detail['detail']}")
    _export_panel(conn)
    _refresh_free_context(config)
    return report


def _refresh_free_context(config: dict) -> None:
    """Foto de contexto gratuito en sombra; fallo blando siempre.

    ESPN summary + Open-Meteo + OpenFootball/OpenLigaDB. No crea
    alertas ni toca cuotas: solo deja data/contexto-fuentes.json
    para panel/GitHub Pages y auditoría.
    """
    cfg = config.get("data_sources", {}).get("free_context", {})
    if not cfg.get("enabled", True):
        return
    try:
        path, context = export_free_context(
            BASE, hours=float(cfg.get("window_hours", 36)))
        print(format_free_context_es(context))
        print(f"Contexto gratuito exportado: {path}")
    except Exception as exc:  # nunca tumba escaneo/estudio
        print(f"Aviso: contexto gratuito no disponible: {exc}",
              file=sys.stderr)
    try:  # PitchAPI sombra fútbol xG/alineaciones (caché 2 h)
        _, pitch, _calls = refresh_pitchapi(BASE)
        merge_into_free_context(BASE, pitch)
        print(format_pitchapi_es(pitch))
    except Exception as exc:
        print(f"Aviso: PitchAPI no disponible: {exc}", file=sys.stderr)
    try:  # DunkAPI sombra, máx. 1 refresco/20 h (9 créditos)
        _, dunk, spent = refresh_dunkapi(BASE)
        print(format_dunkapi_es(dunk, spent))
    except Exception as exc:
        print(f"Aviso: DunkAPI no disponible: {exc}", file=sys.stderr)
    try:  # LUMA/beyondELO sombra, máx. ~1 foto/día (20 h)
        _, extra, refreshed = refresh_extra_sources_if_stale(BASE)
        if refreshed:
            print(format_extra_sources_es(extra))
    except Exception as exc:
        print(f"Aviso: fuentes nuevas no disponibles: {exc}",
              file=sys.stderr)

def print_and_store(conn, alerts, notifier: TelegramNotifier | None = None) -> None:
    if not alerts:
        print("Sin alertas por encima del umbral en esta ronda.")
        return
    for alert in alerts:
        insert_alert(conn, alert)
        print(f"[{alert.created_at}] #{alert.id} {alert.describe_es()}")
        if notifier is not None:
            try:
                notifier.send_alert(alert)  # dry-run si no hay token/chat_id
            except Exception as exc:  # la alerta ya quedó registrada
                print(f"Aviso: no se pudo enviar por Telegram: {exc}", file=sys.stderr)


def _notifier(config: dict, args) -> TelegramNotifier | None:
    if getattr(args, "no_telegram", False):
        return None
    if config.get("alert_channel") != "telegram":
        return None
    if not config.get("telegram", {}).get("enabled", True):
        return None
    return TelegramNotifier.from_config(config)


def _make_scanner(config: dict, conn) -> tuple[OddsPapiScanner, dict]:
    """Escáner OddsPapi + config de escaneo (compartido scan/estudio)."""
    sources = config.get("data_sources", {})
    oddspapi_cfg = sources.get("oddspapi", {})
    scan_cfg = oddspapi_cfg.get("scan", {})
    limit = oddspapi_cfg.get("monthly_request_limit", 250)
    budget = OddsPapiBudget(conn, monthly_limit=limit)
    espn = EspnNbaClient(
        cache_dir=BASE / sources.get("espn_nba", {}).get(
            "cache_dir", "data/cache/espn-nba"))
    scanner = OddsPapiScanner(
        OddsPapiClient(budget=budget),
        cache_path=BASE / scan_cfg.get(
            "catalog_cache", "data/cache/oddspapi/catalog.json"),
        catalog_ttl_days=scan_cfg.get("catalog_ttl_days", 30),
        candidate_slug=scan_cfg.get("candidate_slug", "winamax.es"),
        candidate_label=scan_cfg.get("candidate_label", "Winamax ES"),
        reference_slugs=tuple(scan_cfg.get(
            "reference_slugs", ["pinnacle", "polymarket"])),
        ev_threshold=config.get("ev_threshold", 0.03),
        prop_context=EspnPropContext(espn),
        fixtures_cache_path=BASE / scan_cfg.get(
            "fixtures_cache", "data/cache/oddspapi/fixtures.json"),
        fixtures_cache_ttl_hours=scan_cfg.get(
            "fixtures_cache_ttl_hours", 11),
        scans_per_day=scan_cfg.get("scans_per_day", 2),
        combinadas_enabled=config.get("combinadas", {}).get(
            "enabled", True),
        combinada_min_odds=config.get("combinadas", {}).get(
            "min_combined_odds", 1.50),
        combinada_min_leg_probability=config.get("combinadas", {}).get(
            "min_leg_fair_probability", 0.65),
        combinada_top=config.get("combinadas", {}).get("top", 5),
        precision_cfg=PrecisionConfig.from_dict(config.get("precision")),
        reference_weights=scan_cfg.get("reference_weights"),
        devig_method=scan_cfg.get("devig_method", "shin"),
        football_model=_football_shadow_model(config),
        recent_fixture_ids=_recent_fixture_ids(conn),
        propline_tracker=_propline_tracker(config),
        pulsescore_feed=_pulsescore_feed(config),
        night_split_state_path=BASE / scan_cfg.get(
            "night_split_state",
            "data/cache/oddspapi/night-split.json"),
        uefa_reserve=scan_cfg.get("uefa_reserve_slots", 2),
    )
    return scanner, scan_cfg


def _propline_tracker(config: dict):
    """Rastreo gratuito PropLine (preselección; fallo blando).

    Solo ordena dónde gastar OddsPapi confirmando Winamax ES; nunca
    crea alertas. Si la config lo apaga, el escaneo sigue como antes.
    """
    cfg = config.get("data_sources", {}).get("propline", {})
    if not cfg.get("enabled", True):
        return None
    return PropLineTracker(
        cache_dir=BASE / cfg.get("cache_dir", "data/cache/propline"),
        cache_ttl_minutes=cfg.get("cache_ttl_minutes", 30),
        max_calls_per_day=cfg.get("max_calls_per_day", 20))


def _pulsescore_feed(config: dict):
    """Cuota real Winamax ES 5 mercados NBA (fallo blando).

    OddsPapi solo ve rebotes/triples; PulseScore trae también
    puntos, asistencias y PRA. Misma doble confirmación.
    """
    cfg = config.get("data_sources", {}).get("pulsescore", {})
    if not cfg.get("enabled", True):
        return None
    return PulseScorePropFeed(
        BASE, cache_hours=cfg.get("cache_hours", 3))


def _recent_fixture_ids(conn) -> set[str]:
    """Fixtures evaluados en 8 h: no recomprar odds si hay nuevos."""
    try:
        rows = conn.execute(
            "SELECT DISTINCT fixture_id FROM evaluations "
            "WHERE created_at >= datetime('now', '-8 hours')").fetchall()
        return {str(r[0]) for r in rows if r[0]}
    except Exception:
        return set()


def _football_shadow_model(config: dict):
    """Modelo de goles como veto suave (ESPN sin clave, caché diaria).

    Si la config lo apaga o algo falla al construirlo, el escáner
    sigue como antes: el modelo confirma/veta, nunca es requisito.
    """
    cfg = config.get("football_model", {})
    if not cfg.get("enabled", True):
        return None
    try:
        from bot.espn_football import EspnFootballClient
        from bot.football_shadow import FootballShadowModel
        sources = config.get("data_sources", {})
        client = EspnFootballClient(
            cache_dir=BASE / sources.get("espn_football", {}).get(
                "cache_dir", "data/cache/espn-football"))
        return FootballShadowModel(client)
    except Exception:
        return None


def budget_check(config: dict) -> None:
    live = config.get("live", {})
    budget = live.get("credit_budget", {})
    monthly = budget.get("monthly_credits", 500)
    interval = live.get("poll_interval_seconds", 300)
    n_comp = len(config["competitions"])
    markets = live.get("markets", ["h2h"])
    per_poll_all = estimate_credits(n_comp, len(markets))
    per_poll_one = estimate_credits(1, len(markets))
    print(f"Presupuesto: {monthly} créditos/mes, tope diario {budget.get('daily_credit_cap')}.")
    print(f"Coste estimado por ronda: {per_poll_all} créditos (6 competiciones) "
          f"o {per_poll_one} si solo hay directo en 1 competición.")
    for hours in (2, 6):
        projected = projected_monthly_credits(
            poll_interval_seconds=interval, live_hours_per_day=hours,
            credits_per_poll=per_poll_one,
        )
        print(f"  Directo cada {interval}s durante {hours} h/día en 1 competición: "
              f"~{projected:.0f} créditos/mes.")
    minimum = min_interval_seconds_for_budget(
        monthly_credits=monthly, live_hours_per_day=6, credits_per_poll=per_poll_one
    )
    print(f"Para 6 h/día de directo en 1 competición sin pasar de {monthly}/mes, "
          f"el intervalo mínimo sería ~{minimum}s entre consultas.")
    print("Conclusión coste cero: directo por consultas periódicas y selectivas "
          "(solo competiciones con partidos en vivo), no tiempo real continuo.")


def run_real(config: dict, conn, api_key: str, args) -> int:
    live = config.get("live", {})
    budget_cfg = live.get("credit_budget", {})
    guard = CreditGuard(
        conn,
        monthly_credits=budget_cfg.get("monthly_credits", 500),
        daily_credit_cap=budget_cfg.get("daily_credit_cap", 16),
    )
    provider = get_provider(config, api_key)
    if not isinstance(provider, TheOddsApiProvider):
        print(f"Proveedor '{provider.name}' no ejecutable en esta versión "
              "(ver README: cobertura .es y coste).", file=sys.stderr)
        return 2
    cost = provider.credits_per_round(config)
    ok, reason = guard.can_spend(cost)
    if not ok:
        print(f"Ronda no ejecutada: {reason}.", file=sys.stderr)
        return 2
    guard.spend(cost)
    print(f"Créditos estimados de esta ronda: {cost} "
          f"(hoy {guard.used_today()}, mes {guard.used_this_month()}).")
    print("Casas candidatas (.es): " + ", ".join(bookmaker_aliases(config)) +
          ". Aviso: el proveedor gratuito puede no traer estas casas .es; "
          "si no aparecen, no habrá alertas de ellas (ver README).")
    print_and_store(conn, provider.fetch_alerts(config), _notifier(config, args))
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Bot de análisis deportivo (solo alertas)")
    parser.add_argument("--demo", action="store_true", help="modo demo con datos ficticios")
    parser.add_argument("--config", default=None)
    parser.add_argument("--db", default=None, help="ruta SQLite (por defecto config.json)")
    parser.add_argument("--budget-check", action="store_true")
    parser.add_argument("--health", action="store_true",
                        help="salud sin red ni gasto OddsPapi")
    parser.add_argument("--list-alerts", action="store_true")
    parser.add_argument("--export-panel-alerts", action="store_true",
                        help="exporta alertas reales a data/panel-alertas.json "
                             "para el Panel de análisis deportivo")
    parser.add_argument("--export-panel-rendimiento", action="store_true",
                        help="exporta precisión/rendimiento a "
                             "data/panel-rendimiento.json")
    parser.add_argument("--close-evaluations", action="store_true",
                        help="cierra todas las evaluaciones pasadas "
                             "cerrables con ESPN gratuito (props y "
                             "partidos NBA, fútbol), aplica CLV solo "
                             "con foto <=60 min y exporta al panel")
    parser.add_argument("--close-alert", type=int, default=None, metavar="ID")
    parser.add_argument("--close-nba-alerts", action="store_true",
                        help="cierra alertas NBA de jugador ya jugadas "
                             "con el gamelog ESPN (sin cuota de cierre "
                             "ni gasto OddsPapi) y exporta al panel")
    parser.add_argument("--closing-odds", type=float, default=None)
    parser.add_argument("--result", choices=["won", "lost", "void"], default=None)
    parser.add_argument("--no-telegram", action="store_true",
                        help="no notificar por Telegram ni en dry-run")
    parser.add_argument("--nba-test", action="store_true",
                        help="marcador NBA de hoy: oficial y, si falla, ESPN")
    parser.add_argument("--nba-teams", action="store_true",
                        help="ritmo/eficiencia por equipo; si la oficial falla, "
                             "clasificación ESPN (caché diaria)")
    parser.add_argument("--nba-players", action="store_true",
                        help="medias por jugador: oficial y, si falla, ESPN")
    parser.add_argument("--nba-standings", action="store_true",
                        help="clasificación NBA (ESPN, caché diaria)")
    parser.add_argument("--nba-injuries", action="store_true",
                        help="lesiones NBA por jugador (ESPN, cache diaria)")
    parser.add_argument("--nba-injury-report", action="store_true",
                        help="URL del PDF oficial de lesiones; si falla, lista ESPN")
    parser.add_argument("--oddspapi-check", action="store_true",
                        help="estado OddsPapi y presupuesto (sin gastar peticiones)")
    parser.add_argument("--scan", action="store_true",
                        help="escaneo real OddsPapi: winamax.es vs pinnacle")
    parser.add_argument("--estudio", action="store_true",
                        help="informe de estudio de próximos partidos "
                             "(EV de cada selección, ranking y props)")
    parser.add_argument("--estudio-horas", type=float, default=None,
                        help="ventana del estudio en horas (defecto config: 36)")
    parser.add_argument("--estudio-max-fixtures", type=int, default=None,
                        help="maximo de partidos en el estudio")
    parser.add_argument("--competition", choices=sorted(COMPETITIONS),
                        default=None, help="limitar el escaneo a una competición")
    parser.add_argument("--scan-hours", type=float, default=None,
                        help="ventana de fixtures en horas (defecto config: 48)")
    parser.add_argument("--scan-max-fixtures", type=int, default=None,
                        help="maximo de partidos a mirar por escaneo")
    parser.add_argument("--scan-max-requests", type=int, default=None,
                        help="máximo de peticiones OddsPapi por escaneo")
    parser.add_argument("--scan-phase", choices=["uefa", "noche"],
                        default=None,
                        help="reparto noche europea dentro del mismo "
                             "tope: uefa (~19:15, reserva huecos solo "
                             "Champions/Europa/Conference antes de la "
                             "tanda de las 20:00 canarias) o noche "
                             "(21:15, resto del tope descontado)")
    parser.add_argument("--fuentes-gratis", action="store_true",
                        help="foto de contexto gratuito en sombra "
                             "(ESPN summary, Open-Meteo, OpenFootball, "
                             "OpenLigaDB; sin clave ni gasto OddsPapi; "
                             "exporta data/contexto-fuentes.json)")
    parser.add_argument("--fuentes-horas", type=float, default=36,
                        help="ventana de --fuentes-gratis en horas")
    parser.add_argument("--pitchapi", action="store_true",
                        help="PitchAPI fútbol en sombra (xG/alineaciones "
                             "cinco ligas; exporta data/pitchapi-contexto.json)")
    parser.add_argument("--dunkapi", action="store_true",
                        help="DunkAPI NBA en sombra (ritmo/quintetos/"
                             "lesiones, 9 créditos, máx. 1/20 h)")
    parser.add_argument("--pulsescore", action="store_true", help="PulseScore Winamax ES NBA props (5 mercados, 1 petición, caché 3h)")
    parser.add_argument("--fuentes-nuevas", action="store_true",
                        help="LUMA NBA + beyondELO fútbol en sombra "
                             "(exporta data/fuentes-nuevas-sombra.json; "
                             "sin gasto OddsPapi)")
    parser.add_argument("--mymatch", action="store_true",
                        help="combinadas MyMatch NBA mismo partido "
                             "(3-5 patas líneas bajas, ESPN gratis sin "
                             "gasto OddsPapi; exporta data/mymatch.json)")
    parser.add_argument("--mymatch-output", default=None,
                        help="ruta de salida de --mymatch "
                             "(defecto data/mymatch.json)")
    parser.add_argument("--player-hit-rate", metavar="JUGADOR", default=None,
                        help="frecuencia de un jugador NBA frente a una linea")
    parser.add_argument("--athlete-id", default=None,
                        help="id ESPN del jugador (alternativa al nombre)")
    parser.add_argument("--stat", choices=sorted(STAT_ALIASES), default="points",
                        help="estadística para --player-hit-rate")
    parser.add_argument("--line", type=float, default=None,
                        help="linea para --player-hit-rate, p. ej. 27.5")
    parser.add_argument("--fetch-chat-ids", action="store_true",
                        help="con el token en el entorno, lista chat_id que han escrito al bot")
    parser.add_argument("--football-backtest", action="store_true",
                        help="backtest walk-forward del modelo de goles "
                             "en sombra con resultados ESPN (sin clave "
                             "ni gasto OddsPapi)")
    parser.add_argument("--backtest-fit-season", type=int, default=2025,
                        help="temporada de ajuste de parámetros "
                             "(2025 = 2025-26)")
    parser.add_argument("--backtest-validation-season", type=int,
                        default=2026,
                        help="temporada de validación fuera de muestra "
                             "(2026 = 2026-27, en curso)")
    parser.add_argument("--close-football-evaluations", action="store_true",
                        help="cierra selecciones de fútbol evaluadas "
                             "con el marcador real ESPN y muestra la "
                             "calibración de lo cerrado")
    args = parser.parse_args(argv)

    config = load_config(args.config)
    db_path = args.db or str(BASE / config["storage"]["sqlite_path"])
    conn = connect(db_path)

    if (args.nba_test or args.nba_teams or args.nba_players or args.nba_standings
            or args.nba_injuries or args.nba_injury_report):
        sources = config.get("data_sources", {})
        nba = NbaWithEspnFallback(
            NbaOfficialClient(
                cache_dir=BASE / sources.get("nba_official", {}).get(
                    "cache_dir", "data/cache/nba"),
                timeout=10.0),
            EspnNbaClient(
                cache_dir=BASE / sources.get("espn_nba", {}).get(
                    "cache_dir", "data/cache/espn-nba")),
        )
        try:
            if args.nba_test:
                source, games = nba.todays_scoreboard()
                print(f"Fuente: {source} · {len(games)} partidos hoy.")
                for g in games[:12]:
                    print(f"  {g['away']['team']} {g['away']['score']} @ "
                          f"{g['home']['team']} {g['home']['score']} · {g['status']}")
            elif args.nba_teams:
                source, teams = nba.team_summary()
                print(f"Fuente: {source}")
                for t in teams:
                    if "pace" in t:
                        print(f"{t['team']}: ritmo {t['pace']}, ORtg {t['off_rating']}, "
                              f"DRtg {t['def_rating']}, neto {t['net_rating']}")
                    else:  # respaldo ESPN: clasificacion, sin ritmo/ratings
                        print(f"{t['team']}: {t['wins']}-{t['losses']} "
                              f"({t['conference']})")
            elif args.nba_players:
                source, rows = nba.player_per_game_stats()
                print(f"Fuente: {source}")
                players = sorted(rows, key=lambda r: r["points"] or 0, reverse=True)
                for r in players[:20]:
                    print(f"{r['player']} ({r['team']}): {r['minutes']} min, "
                          f"{r['points']} pts, {r['rebounds']} reb, "
                          f"{r['assists']} ast, {r['threes']} triples")
            elif args.nba_standings:
                source, rows = nba.standings()
                print(f"Fuente: {source}")
                for t in rows:
                    print(f"{t['team']}: {t['wins']}-{t['losses']} ({t['conference']})")
            elif args.nba_injuries:
                source, rows = nba.injuries()
                print(f"Fuente: {source} · {len(rows)} jugadores en el parte.")
                for r in rows[:30]:
                    print(f"  {r['player']} ({r['team']}): {r['status']} · {r['detail']}")
            else:
                source, report = nba.injury_report()
                print(f"Fuente: {source}")
                if isinstance(report, str):
                    print(report)
                else:
                    print(f"{len(report)} jugadores en el parte de lesiones ESPN.")
                    for r in report[:30]:
                        print(f"  {r['player']} ({r['team']}): {r['status']} · {r['detail']}")
        except (NbaOfficialError, EspnNbaError) as exc:
            print(str(exc), file=sys.stderr)
            return 2
        return 0
    if args.oddspapi_check:
        limit = config.get("data_sources", {}).get("oddspapi", {}).get(
            "monthly_request_limit", 250)
        budget = OddsPapiBudget(conn, monthly_limit=limit)
        print(f"OddsPapi: {budget.used_this_month()}/{limit} peticiones este mes.")
        try:
            books = OddsPapiClient(budget=budget).bookmakers()
        except OddsPapiError as exc:
            print(str(exc), file=sys.stderr)
            return 2
        slugs = [b.get("slug") for b in books if isinstance(b, dict)] \
            if isinstance(books, list) else []
        print(f"Clave OK: {len(slugs)} casas en el catalogo; "
              f"winamax.es presente: {'winamax.es' in slugs}.")
        return 0
    if args.fuentes_gratis:
        path, context = export_free_context(BASE, hours=args.fuentes_horas)
        print(format_free_context_es(context))
        print(f"Exportado: {path}")
        return 0
    if args.pitchapi:
        path, context, _calls = refresh_pitchapi(BASE, force=True)
        merge_into_free_context(BASE, context)
        print(format_pitchapi_es(context))
        print(f"Exportado: {path}")
        return 0
    if args.dunkapi:
        path, context, spent = refresh_dunkapi(BASE)
        print(format_dunkapi_es(context, spent))
        print(f"Exportado: {path}")
        return 0
    if args.pulsescore:
        path, context, spent = refresh_pulsescore(BASE)
        print(format_pulsescore_es(context, spent))
        print(f"Exportado: {path}")
        return 0
    if args.fuentes_nuevas:
        path, context, _refreshed = refresh_extra_sources_if_stale(
            BASE, max_age_hours=0)
        print(format_extra_sources_es(context))
        print(f"Exportado: {path}")
        return 0
    if args.mymatch:
        sources = config.get("data_sources", {})
        espn = EspnNbaClient(
            cache_dir=BASE / sources.get("espn_nba", {}).get(
                "cache_dir", "data/cache/espn-nba"))
        try:
            payload = generate_mymatch(
                espn, cfg=MyMatchConfig.from_dict(config.get("mymatch")))
        except EspnNbaError as exc:
            print(str(exc), file=sys.stderr)
            return 2
        path = export_mymatch(
            payload, args.mymatch_output or BASE / "data" / "mymatch.json")
        print(format_mymatch_es(payload))
        print(f"\nExportado: {path} (sin gasto OddsPapi; cuota MyMatch "
              "Winamax a comprobar en Winamax, no viene en el feed)")
        return 0
    if args.player_hit_rate or args.athlete_id:
        if args.line is None:
            parser.error("--player-hit-rate necesita --line")
        sources = config.get("data_sources", {})
        espn = EspnNbaClient(
            cache_dir=BASE / sources.get("espn_nba", {}).get(
                "cache_dir", "data/cache/espn-nba"))
        athlete_id = args.athlete_id
        player_name = args.player_hit_rate or f"jugador ESPN {athlete_id}"
        try:
            if not athlete_id:
                context = EspnPropContext(espn)
                row = context.player_stats(args.player_hit_rate)
                if not row or not row.get("player_id"):
                    print(f"No se encontro a {args.player_hit_rate} en las "
                          "medias ESPN; prueba con --athlete-id.",
                          file=sys.stderr)
                    return 2
                athlete_id = row["player_id"]
                player_name = row.get("player") or player_name
            games = espn.player_gamelog(athlete_id)
        except EspnNbaError as exc:
            print(str(exc), file=sys.stderr)
            return 2
        stat = STAT_ALIASES[args.stat]
        rate = compute_hit_rate(games, stat, args.line)
        print(f"{player_name} · {len(games)} partidos de temporada regular "
              f"(gamelog ESPN, cache diaria).")
        print("  " + rate.describe_es("over"))
        print("  " + rate.describe_es("under"))
        print("Contexto, no senal unica: un hit-rate alto con cuota baja "
              "puede no tener valor; manda el EV frente a la cuota.")
        return 0
    if args.estudio:
        from datetime import datetime, timezone

        _auto_close_nba(conn, config)

        scanner, scan_cfg = _make_scanner(config, conn)
        estudio_cfg = config.get("data_sources", {}).get(
            "oddspapi", {}).get("estudio", {})
        window = (args.estudio_horas if args.estudio_horas is not None
                  else estudio_cfg.get("window_hours", 36))
        # El estudio respeta SIEMPRE el tope automatico de presupuesto;
        # --scan-max-requests solo puede bajar el objetivo, nunca saltarlo.
        max_requests = scan_cfg.get("max_requests_per_scan", 6)
        if args.scan_max_requests is not None:
            max_requests = min(max_requests, args.scan_max_requests)
        result = scanner.study(
            competition_ids=[args.competition] if args.competition else None,
            window_hours=window,
            max_fixtures=(args.estudio_max_fixtures
                          if args.estudio_max_fixtures is not None
                          else estudio_cfg.get("max_fixtures", 6)),
            max_requests=max_requests,
        )
        injuries = []
        if any(f.sport == "basketball" for f in result.fixtures):
            sources = config.get("data_sources", {})
            espn = EspnNbaClient(
                cache_dir=BASE / sources.get("espn_nba", {}).get(
                    "cache_dir", "data/cache/espn-nba"))
            try:
                injuries = espn.injuries()  # cache diaria, sin OddsPapi
            except EspnNbaError as exc:
                result.notes.append(f"Lesiones ESPN no disponibles: {exc}")
        generated_at = datetime.now(timezone.utc)
        markdown = format_estudio(
            result, generated_at=generated_at,
            candidate_label=scan_cfg.get("candidate_label", "Winamax ES"),
            injuries=injuries, window_hours=window)
        path = save_estudio(
            markdown,
            BASE / estudio_cfg.get("output_dir", "estudios"),
            generated_at)
        # Registro completo de lo evaluado (sin enviar alertas: el
        # estudio sigue siendo solo análisis). Dedupe por ventana.
        recorded = record_evaluations(conn, result.evaluations,
                                      source="study")
        record_prop_coverage(
            conn, result.prop_coverage, source="study",
            basketball_fixtures_observed=(
                result.basketball_fixtures_observed))
        print(markdown)
        print(f"Informe guardado en: {path}")
        print(f"Selecciones evaluadas registradas: {recorded} nuevas "
              f"de {len(result.evaluations)} evaluadas "
              "(duplicadas en la misma ventana se omiten).")
        _export_panel(conn)
        return 0
    if args.scan:
        _auto_close_nba(conn, config)
        scanner, scan_cfg = _make_scanner(config, conn)
        result = scanner.scan(
            competition_ids=[args.competition] if args.competition else None,
            window_hours=(args.scan_hours if args.scan_hours is not None
                          else scan_cfg.get("window_hours", 48)),
            max_fixtures=(args.scan_max_fixtures
                          if args.scan_max_fixtures is not None
                          else scan_cfg.get("max_fixtures_per_scan", 4)),
            max_requests=(args.scan_max_requests
                          if args.scan_max_requests is not None
                          else scan_cfg.get("max_requests_per_scan", 6)),
            # Tope automatico segun presupuesto/dias salvo peticion
            # manual explicita con --scan-max-requests.
            apply_pacing=args.scan_max_requests is None,
            phase=args.scan_phase,
        )
        print(f"Escaneo OddsPapi: {result.fixtures_scanned} partidos mirados "
              f"de {result.fixtures_seen} en ventana; "
              f"{result.requests_used} peticiones gastadas "
              f"(presupuesto {result.budget_before}->{result.budget_after}"
              f"/{result.budget_limit} este mes, "
              f"quedan {result.budget_limit - result.budget_after}).")
        if getattr(result, "pulsescore_fixtures", 0):
            print(f"PulseScore: {result.pulsescore_fixtures} partido(s) "
                  f"NBA extra evaluados, "
                  f"{result.pulsescore_requests} petición(es).")
        if result.basketball_fixtures_scanned:
            print(f"Cobertura de props de "
                  f"{scan_cfg.get('candidate_label', 'Winamax ES')} "
                  f"en {result.basketball_fixtures_scanned} partido(s) "
                  f"NBA: {format_prop_coverage(result.prop_coverage)}.")
        else:
            print("Cobertura de props no observada: ningun partido "
                  "NBA con libro de Winamax ES en el reparto de "
                  "esta pasada.")
        for note in result.notes:
            print(f"  Nota: {note}")
        if result.combinadas:
            best = result.combinadas[0]
            print(f"Mejor combinada doble >1,50: cuota "
                  f"{best.combined_odds:.2f} EV {best.ev:+.1%} "
                  f"({best.status}, confianza {best.confidence}); "
                  f"solo alerta con patas solidas y EV sobre el umbral.")
        recorded = record_evaluations(conn, result.evaluations,
                                      source="scan")
        record_prop_coverage(
            conn, result.prop_coverage, source="scan",
            basketball_fixtures_observed=(
                result.basketball_fixtures_scanned))
        print(f"Selecciones evaluadas registradas: {recorded} nuevas "
              f"de {len(result.evaluations)} evaluadas "
              "(duplicadas en la misma ventana se omiten).")
        notifier = _notifier(config, args)
        if notifier is not None and notifier.dry_run and result.alerts:
            print("[Telegram dry-run: sin token/chat_id, no se envía nada]")
        print_and_store(conn, result.alerts, notifier)
        _export_panel(conn)
        return 0
    if args.fetch_chat_ids:
        notifier = TelegramNotifier.from_config(config)
        try:
            chats = notifier.fetch_chat_ids()
        except RuntimeError as exc:
            print(str(exc), file=sys.stderr)
            return 2
        if not chats:
            print("Sin chats todavía: escribe /start a tu bot en Telegram y reintenta.")
        for chat in chats:
            print(f"chat_id={chat['chat_id']}  {chat['name']}")
        return 0
    if args.health:
        limit = config.get("data_sources", {}).get("oddspapi", {}).get(
            "monthly_request_limit", 250)
        report = health_report(BASE, conn, monthly_limit=limit)
        print(format_health_es(report))
        return 0 if report["ok"] else 2
    if args.budget_check:
        budget_check(config)
        return 0
    if args.list_alerts:
        rows = list_alerts(conn)
        if not rows:
            print("No hay alertas registradas todavía.")
        for row in rows:
            demo = "[DEMO] " if row["is_demo"] else ""
            live = f" EN DIRECTO min {row['event_minute']} ({row['score']})" \
                if row["phase"] == "live" else ""
            clv = f" CLV {row['clv']:+.1%}" if row["clv"] is not None else ""
            print(f"#{row['id']} {row['created_at']} {demo}{row['competition']} · "
                  f"{row['event']}{live} · {row['outcome']} @ {row['candidate_odds']:.2f} "
                  f"EV {row['ev']:+.1%}{clv}")
        return 0
    if args.close_nba_alerts or args.close_evaluations:
        report = _auto_close_nba(conn, config)
        if report is not None:
            props = report.get("nba_props") or {}
            games = report.get("nba_games") or {}
            football = report.get("football") or {}
            closed = (props.get("closed", 0) + games.get("closed", 0)
                      + football.get("closed", 0))
            if not closed:
                print("Sin evaluaciones pasadas que cerrar "
                      f"(props NBA pendientes {props.get('pending', 0)}, "
                      f"partidos NBA abiertos {games.get('open', 0)}, "
                      f"fútbol abierto {football.get('open', 0)}).")
        return 0
    if args.close_alert is not None:
        if not args.closing_odds and not args.result:
            parser.error("--close-alert necesita --closing-odds y/o "
                         "--result (el resultado ya no exige cuota "
                         "de cierre)")
        clv = update_closing(conn, args.close_alert, args.closing_odds,
                             args.result)
        clv_text = (f"CLV {clv:+.2%}" if clv is not None else
                    "sin cuota de cierre (CLV nulo, no inventado)")
        print(f"Alerta #{args.close_alert} cerrada: {clv_text}")
        _export_panel(conn)
        return 0
    if args.export_panel_alerts or args.export_panel_rendimiento:
        _export_panel(conn)
        return 0
    if args.football_backtest or args.close_football_evaluations:
        from bot.espn_football import DOMESTIC_LEAGUES, LEAGUES, EspnFootballClient, \
            EspnFootballError
        sources = config.get("data_sources", {})
        client = EspnFootballClient(
            cache_dir=BASE / sources.get("espn_football", {}).get(
                "cache_dir", "data/cache/espn-football"))
        try:
            if args.close_football_evaluations:
                # Temporada en curso y anterior: cubre cualquier
                # evaluación registrada en las últimas semanas.
                from datetime import date
                current = date.today().year
                matches = []
                for competition_id in sorted(LEAGUES):
                    for season in (current - 1, current):
                        matches += client.season_matches(
                            competition_id, season)
                stats = close_football_evaluations(conn, matches)
                _export_panel(conn)
                print(f"Evaluaciones de fútbol abiertas: "
                      f"{stats['open']}; cerradas con resultado: "
                      f"{stats['closed']}; sin partido casado: "
                      f"{stats['unmatched']}; sin interpretar: "
                      f"{stats['unparsed']}.")
                rows = evaluation_calibration(conn)
                if not rows:
                    print("Todavía no hay selecciones cerradas: la "
                          "calibración necesita partidos jugados tras "
                          "el registro.")
                for row in rows:
                    print(f"{row['sport']} · {row['market_family']} · "
                          f"{row['status']}: n={row['n']}, "
                          f"probabilidad media "
                          f"{row['mean_probability']:.1%}, acierto "
                          f"{row['hit_rate']:.1%}, EV medio "
                          f"{row['mean_ev']:+.1%}, ROI/unidad "
                          f"{row['roi_per_unit']:+.1%}")
                return 0
            from bot.football_backtest import (
                BacktestParams, format_report_es, grid_search,
                walk_forward,
            )
            fit_matches, validation_matches = [], []
            for competition_id in DOMESTIC_LEAGUES:
                fit_matches += client.season_matches(
                    competition_id, args.backtest_fit_season)
                validation_matches += client.season_matches(
                    competition_id, args.backtest_validation_season)
            ranked = grid_search(fit_matches)
            best = ranked[0]
            print(f"Ajuste {args.backtest_fit_season}-"
                  f"{args.backtest_fit_season + 1}: "
                  f"{best.matches_predicted} partidos predichos; "
                  f"mejor encogimiento k={best.params.shrink_k:g}, "
                  f"rho={best.params.rho:g} "
                  f"(log-loss 1X2 ajuste "
                  f"{best.one_x_two.mean_log_loss:.4f}).")
            model = walk_forward(validation_matches, best.params)
            independent = walk_forward(
                validation_matches,
                BacktestParams(shrink_k=best.params.shrink_k, rho=0.0,
                               min_prior_matches=best.params
                               .min_prior_matches))
            baseline = walk_forward(
                validation_matches, best.params, use_teams=False)
            print(format_report_es(
                fit_label=f"{args.backtest_fit_season}-"
                          f"{args.backtest_fit_season + 1}",
                validation_label=f"{args.backtest_validation_season}-"
                                 f"{args.backtest_validation_season + 1}",
                baseline=baseline, independent=independent, model=model))
            return 0
        except EspnFootballError as exc:
            print(str(exc), file=sys.stderr)
            return 2

    api_key = api_key_from_env(config)
    if args.demo or not api_key:
        if not api_key and not args.demo:
            print("Sin clave de API (ODDS_API_KEY): ejecutando en modo DEMO.")
        print("=== MODO DEMO: datos FICTICIOS, no son señales reales ===")
        print_and_store(conn, get_provider(config, None).fetch_alerts(config), _notifier(config, args))
        return 0
    return run_real(config, conn, api_key, args)


if __name__ == "__main__":
    raise SystemExit(main())
