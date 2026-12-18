"""Combinadas MyMatch (mismo partido NBA, líneas bajas de logro).

Estilo pedido el 2026-12-16: 4-5 patas del mismo partido, líneas bajas
solo de puntos, rebotes o asistencias,
porcentajes muy altos aunque la cuota sea baja, cuota total objetivo
>1,50. Solo análisis: nunca coloca apuestas ni registra apuestas de
nadie.

Fuente: ESPN gratuito con caché diaria (marcador, medias, lesiones y
gamelog). NO gasta OddsPapi y el feed no trae la cuota MyMatch de
Winamax, así que nunca se inventa: cada candidata lleva su cuota
mínima justa (1 / probabilidad conjunta conservadora), una cuota real
ESTIMADA de Winamax y el aviso de valor. Calibración con foto real
2026-12-16: combinada de 3 patas con cuota justa ~1,52 pagaba 1,39 en
Winamax (recorte ~x0,97 por pata por el margen de la casa). Por eso
ya no se proponen 3 patas seguras que no llegan a 1,50: se añaden
patas (4-5) hasta apuntar a cuota estimada >1,50. Ojo: llegar a
>1,50 no es tener valor; solo hay valor si la cuota real de Winamax
alcanza la mínima justa, comprobado a mano con las líneas exactas.

Método honesto:
- Una pata solo entra si en sus últimos 20 partidos superó la línea
  >=85 % y en los últimos 10 >=80 % (muestra >=18), con minutos de
  temporada y recientes de rotación principal y sin parte de lesión
  ESPN (Out/Day-To-Day/Doubtful/Questionable fuera).
- La probabilidad individual no es la frecuencia bruta: se suaviza
  con un prior Beta hacia el 80 % (una racha 20/20 no es un 100 %,
  sale ~93 %) mezclando ventana 20 (65 %) y ventana 10 (35 %), con
  penalización si los minutos recientes caen frente a la temporada.
- La conjunta no es solo el producto: el producto va como referencia
  y la probabilidad conjunta conservadora lo descuenta por la
  correlación del mismo partido (ritmo, paliza y minutos mueven
  varias patas a la vez), con un rango conservador y la pata débil
  señalada. Combinar multiplica también el margen de la casa.
"""
from __future__ import annotations

import json
import unicodedata
from collections import Counter
from dataclasses import dataclass, field
from datetime import datetime, time, timedelta, timezone
from itertools import combinations, product as _product
from pathlib import Path
from zoneinfo import ZoneInfo

CANARY = ZoneInfo("Atlantic/Canary")

# Estadística -> (etiqueta, logro mínimo con sentido, logro/media20 mínimo)
# Compatibilidad MyMatch Winamax ES (revisado 2026-12-16): la página
# oficial solo garantiza en baloncesto puntos, rebotes y asistencias y
# dice que las selecciones contradictorias desaparecen; no publica la
# matriz completa. comprobado en la app que una pata combinada
# puntos+rebotes+asistencias no se deja montar con patas de puntos o
# rebotes de otros jugadores. Criterio conservador: solo mercados
# simples puntos/rebotes/asistencias, una pata por jugador. PRA queda
# fuera por incompatible y triples fuera por no estar garantizado como
# familia combinable en la página oficial (además es subconjunto de
# puntos). Si Winamax confirma otra familia, se añade aquí y en tests.
STAT_DEFS = {
    "player_points": ("puntos", 5, 0.40),
    "player_rebounds": ("rebotes", 3, 0.45),
    "player_assists": ("asistencias", 3, 0.40),
}
# Escalones (logros) reales de Winamax ES, observados en la app
# y en apuestas MyMatch publicadas por Winamax (2026-12-16):
# puntos salta de 5 en 5 (4,5/9,5/14,5/19,5/24,5/29,5/34,5) y
# rebotes/asistencias van 2,5/4,5/6,5/9,5/12,5/14,5 (12,5
# confirmado por el usuario en la app el 2026-12-16). NO hay líneas
# intermedias tipo 12,5/16,5 puntos ni 3,5/5,5
# rebotes en MyMatch: proponerlas era inventar una línea que no se
# puede buscar. El feed OddsPapi/PropLine no trae el MyMatch de
# Winamax ES (PropLine ni siquiera trae Winamax ES), así que la
# línea exacta a buscar es el escalón y la disponibilidad por
# jugador/partido se comprueba en Winamax.
WINAMAX_LADDERS = {
    "player_points": tuple(5 * k - 0.5 for k in range(1, 13)),
    "player_rebounds": (2.5, 4.5, 6.5, 9.5, 12.5, 14.5),
    "player_assists": (2.5, 4.5, 6.5, 9.5, 12.5, 14.5),
}
LADDER_NOTE = (
    "Escalones Winamax MyMatch (línea exacta a buscar): puntos "
    "4,5/9,5/14,5/19,5/24,5/29,5/34,5 (de 5 en 5); rebotes y "
    "asistencias 2,5/4,5/6,5/9,5/12,5/14,5. Nunca líneas intermedias "
    "tipo 12,5 o 16,5 puntos: no existen en MyMatch. La "
    "disponibilidad de cada escalón por jugador se comprueba en "
    "Winamax; el feed no trae el MyMatch de Winamax ES.")
COMBINABLE_STATS = frozenset(STAT_DEFS)
INCOMPATIBLE_STATS = {
    "player_points_rebounds_assists": (
        "puntos+rebotes+asistencias no se combina en MyMatch con "
        "puntos/rebotes/asistencias de otros jugadores"),
    "player_threes": (
        "triples no está garantizado como familia combinable MyMatch "
        "y es subconjunto de puntos"),
}
COMPATIBILITY_RULES = [
    "Solo patas simples de puntos, rebotes o asistencias.",
    "Una sola pata por jugador; nunca dos mercados del mismo jugador.",
    "Sin puntos+rebotes+asistencias: esa pata combinada no se deja "
    "montar con puntos/rebotes/asistencias de otros jugadores.",
    "Sin triples en MyMatch hasta que Winamax lo garantice como "
    "familia combinable; siguen valiendo como pick suelto fuera de "
    "MyMatch.",
    "Todas las patas son «al menos X» (sin selecciones contradictorias "
    "más/menos del mismo mercado).",
    "Winamax puede retirar una selección concreta por partido; si al "
    "montarla desaparece una pata, la candidata no vale tal cual.",
    "Solo escalones Winamax: puntos 4,5/9,5/14,5/19,5/24,5... y "
    "rebotes/asistencias 2,5/4,5/6,5/9,5/12,5/14,5; ninguna línea "
    "intermedia inventada.",
]

INJURY_EXCLUDE = {"out", "day-to-day", "doubtful", "questionable"}

METHOD_NOTE = (
    "Patas del mismo partido con líneas bajas de logro: frecuencia "
    ">=85% en últimos 20 y >=80% en últimos 10 (ESPN, caché diaria, "
    "sin gasto OddsPapi), sin parte de lesión ESPN y con minutos de "
    "rotación. Probabilidad de cada pata suavizada (prior Beta hacia "
    "80%, mezcla 20/10), no la frecuencia bruta. Conjunta = producto "
    "como referencia, descontado por correlación del mismo partido; "
    "cuota mínima justa = 1/probabilidad conjunta conservadora. "
    "Cuota real estimada Winamax = cuota justa x 0,97 por pata "
    "(recorte calibrado con foto real 2026-12-16: justa ~1,52 "
    "pagaba 1,39 con 3 patas); se proponen 4-5 patas para apuntar "
    "a estimada >1,50, porque 3 patas seguras se quedaban en ~1,39. "
    "Compatibilidad conservadora Winamax: solo puntos/rebotes/"
    "asistencias simples, una pata por jugador; sin "
    "puntos+rebotes+asistencias ni triples. " + LADDER_NOTE
)
RISK_NOTE = (
    "Riesgo: la frecuencia pasada no garantiza nada (rival, paliza, "
    "faltas, rol y minutos mueven varias patas a la vez) y combinar "
    "multiplica el margen de la casa. La cuota estimada es una "
    "estimación calibrada, no la cuota real: comprobarla en Winamax. "
    "Pasar de 1,50 no significa valor: solo hay valor si la cuota "
    "real alcanza la cuota mínima justa; con el recorte habitual lo "
    "normal es que quede por debajo (sin valor, estilo de cuota "
    "baja). Si Winamax no trae ese escalón para "
    "ese jugador o solo trae el superior, esta candidata ya no vale "
    "tal cual. Análisis, "
    "no apuesta colocada ni recomendación automática."
)


@dataclass
class MyMatchConfig:
    min_freq20: float = 0.85
    min_freq10: float = 0.80
    min_freq5: float = 0.60
    min_sample: int = 18
    min_minutes_season: float = 20.0
    min_minutes_recent10: float = 18.0
    max_players_per_team: int = 8
    min_legs: int = 4
    max_legs: int = 5
    target_odds: float = 1.50
    # Cuota real estimada objetivo (tras recorte Winamax): >1,50 con
    # margen, sin bajar la conjunta a una moneda al aire.
    target_estimated_odds: float = 1.55
    min_estimated_odds: float = 1.51
    max_estimated_odds: float = 1.70
    min_joint: float = 0.50
    # Recorte observado foto real 2026-12-16: justa ~1,52 -> 1,39
    # en 3 patas, es decir ~x0,97 por pata.
    winamax_haircut_per_leg: float = 0.97
    # Combinadas entre partidos (foto amigo 2026-12-17): 4 patas de
    # partidos distintos, líneas bajas, cuota estimada alta.
    cross_legs: int = 4
    cross_min_freq20: float = 0.60
    cross_min_freq10: float = 0.70
    cross_target_estimated_odds: float = 4.50
    cross_min_estimated_odds: float = 3.00
    cross_max_estimated_odds: float = 7.00

    @classmethod
    def from_dict(cls, raw: dict | None) -> "MyMatchConfig":
        cfg = cls()
        if isinstance(raw, dict):
            for key in cfg.__dataclass_fields__:
                if key in raw and isinstance(raw[key], (int, float)):
                    setattr(cfg, key, type(getattr(cfg, key))(raw[key]))
        return cfg


def normalize_name(name: str) -> str:
    text = unicodedata.normalize("NFKD", name or "")
    text = "".join(c for c in text if not unicodedata.combining(c))
    return " ".join(text.lower().replace(".", " ").replace("-", " ")
                    .replace("'", "").split())


def window_canary(now: datetime) -> tuple[datetime, datetime]:
    """Ventana hoy/madrugada: hoy 00:00 Canary -> mañana 07:00 Canary."""
    local = now.astimezone(CANARY)
    start = datetime.combine(local.date(), time.min, tzinfo=CANARY)
    end = datetime.combine(local.date() + timedelta(days=1),
                           time(7, 0), tzinfo=CANARY)
    return start, end


def conservative_probability(hits5: int, sample5: int,
                             hits10: int, sample10: int,
                             hits20: int, sample20: int,
                             minutes_season: float | None = None,
                             minutes_recent10: float | None = None) -> float:
    """Frecuencia suavizada: 20/20 no es 100%, 17/20 no es 85% pelado."""
    smooth20 = (hits20 + 8.0) / (sample20 + 10.0)   # prior Beta(8,2)
    smooth10 = (hits10 + 4.0) / (sample10 + 5.0)    # prior Beta(4,1)
    prob = 0.65 * smooth20 + 0.35 * smooth10
    if sample5 and hits5 / sample5 < 0.80:
        prob -= 0.01  # forma muy reciente floja, además de las ventanas
    if minutes_season and minutes_recent10 is not None:
        drop = max(0.0, (minutes_season - minutes_recent10)
                   / minutes_season)
        prob -= min(0.04, drop * 0.15)
    return max(0.50, min(0.95, prob))


def joint_estimate(probs: list[float],
                   haircut_per_leg: float = 0.97) -> dict:
    """Producto + correlación + cuota real estimada tras recorte.

    Recorte calibrado 2026-12-16 con foto real de el usuario: 3 patas
    (Huerter +4,5 pts, Brooks +9,5 pts, Ausar +4,5 reb) con cuota
    justa ~1,52 pagaban 1,39 en Winamax: 1,39/1,52 ~= 0,914 ~=
    0,97**3. Se aplica x0,97 por pata como estimación, con rango.
    """
    product = 1.0
    for p in probs:
        product *= p
    n = len(probs)
    factor = 1.0 - 0.015 * (n - 1)  # 3 patas: x0,97 · 5 patas: x0,94
    joint = product * factor
    low = product * 0.90
    high = min(min(probs) if probs else 1.0, product * 1.03)
    fair = 1.0 / joint if joint else None
    haircut = haircut_per_leg ** n
    estimated = fair * haircut if fair else None
    return {
        "joint_probability": round(joint, 4),
        "joint_product_reference": round(product, 4),
        "joint_range": [round(low, 4), round(max(low, high), 4)],
        "correlation_factor": round(factor, 4),
        "min_fair_odds": round(fair, 2) if fair else None,
        "estimated_winamax_odds": (round(estimated, 2)
                                   if estimated else None),
        "estimated_odds_range": (
            [round(estimated * 0.97, 2), round(estimated * 1.03, 2)]
            if estimated else None),
        "winamax_haircut_factor": round(haircut, 4),
        "ev_at_estimated_odds": (round(joint * estimated - 1, 4)
                                 if estimated else None),
    }


def _freq(values: list[float], line: float, window: int) -> dict:
    recent = values[-window:]
    hits = sum(1 for v in recent if v > line)
    return {"hits": hits, "sample": len(recent),
            "pct": round(hits / len(recent), 4) if recent else None}


def compatibility_issues(legs: list[dict]) -> list[str]:
    """Motivos por los que Winamax no dejaría montar estas patas juntas."""
    issues = []
    players = [l.get("player_id") or normalize_name(l.get("player") or "")
               for l in legs]
    if len(set(players)) != len(players):
        issues.append("más de una pata del mismo jugador")
    seen = set()
    for idx, leg in enumerate(legs):
        stat = leg.get("stat")
        if stat in INCOMPATIBLE_STATS:
            issues.append(INCOMPATIBLE_STATS[stat])
        elif stat not in COMBINABLE_STATS:
            issues.append(f"mercado no combinable en MyMatch: {stat}")
        key = (players[idx], stat)
        if key in seen:
            issues.append("mercado repetido del mismo jugador")
        seen.add(key)
        if leg.get("direction") not in (None, "over"):
            issues.append("selección contradictoria: solo «al menos X»")
        line = leg.get("line")
        if (stat in WINAMAX_LADDERS and isinstance(line, (int, float))
                and float(line) not in WINAMAX_LADDERS[stat]):
            issues.append(
                f"línea {line} de {stat} no es un escalón Winamax "
                "MyMatch (línea intermedia inventada)")
    return sorted(set(issues))


def is_combinable(legs: list[dict]) -> bool:
    return not compatibility_issues(legs)


def leg_options(player: dict, games: list[dict],
                injury_status: str | None,
                cfg: MyMatchConfig) -> list[dict]:
    """Opciones de pata de un jugador (varios logros por estadística).

    Por estadística se ofrecen los logros más altos que cumplen los
    umbrales de frecuencia en los niveles 95/90/85% de últimos 20,
    para que la combinada pueda elegir entre línea más baja y segura
    o algo más alta; nunca un logro trivial frente a su media.
    """
    if injury_status and injury_status.strip().lower() in INJURY_EXCLUDE:
        return []
    played = [g for g in games if g.get("minutes") is not None]
    if len(played) < cfg.min_sample:
        return []
    recent10 = played[-10:]
    minutes_recent10 = sum(g["minutes"] for g in recent10) / len(recent10)
    minutes_recent5 = (sum(g["minutes"] for g in played[-5:])
                       / len(played[-5:]))
    if minutes_recent10 < cfg.min_minutes_recent10:
        return []
    last_date = str(played[-1].get("date") or "")[:10]
    options: list[dict] = []
    for stat, (label, min_threshold, min_ratio) in STAT_DEFS.items():
        values = [g[stat] for g in played if g.get(stat) is not None]
        if len(values) < cfg.min_sample:
            continue
        mean20 = sum(values[-20:]) / len(values[-20:])
        if mean20 <= 0:
            continue
        by_tier: dict[float, dict] = {}
        for line in WINAMAX_LADDERS[stat]:
            threshold = int(line + 0.5)
            if threshold < min_threshold:
                continue
            if threshold < min_ratio * mean20:
                continue
            f5 = _freq(values, line, 5)
            f10 = _freq(values, line, 10)
            f20 = _freq(values, line, 20)
            if (f20["pct"] < cfg.min_freq20 or f10["pct"] < cfg.min_freq10
                    or f5["pct"] < cfg.min_freq5):
                continue
            prob = conservative_probability(
                f5["hits"], f5["sample"], f10["hits"], f10["sample"],
                f20["hits"], f20["sample"],
                minutes_season=player.get("minutes"),
                minutes_recent10=minutes_recent10)
            # Margen frágil: muchos partidos justo en el logro (p. ej.
            # 5 rebotes exactos) hacen la frecuencia más optimista de
            # lo que parece; penaliza antes de vender la probabilidad.
            exact_share = (sum(1 for v in values[-20:] if v == threshold)
                           / len(values[-20:]))
            prob -= min(0.03, exact_share * 0.12)
            if mean20 < threshold * 1.15:
                prob -= 0.01
            if prob < 0.80:
                continue
            leg = {
                "player": player.get("player"),
                "player_id": player.get("player_id"),
                "team": player.get("team"),
                "stat": stat,
                "stat_label": label,
                "line": line,
                "threshold": threshold,
                "direction": "over",
                "label_es": f"al menos {threshold} {label}",
                "winamax_line_label": (
                    f"Más de {str(line).replace('.', ',')} {label}"),
                "line_source": "escalon_winamax_mymatch_observado",
                "freq5": f5, "freq10": f10, "freq20": f20,
                "last_values": [int(v) if float(v).is_integer() else v
                                for v in values[-10:]],
                "mean20": round(mean20, 1),
                "line_ratio": round(threshold / mean20, 3),
                "minutes": {
                    "season": player.get("minutes"),
                    "last10": round(minutes_recent10, 1),
                    "last5": round(minutes_recent5, 1),
                },
                "injury_status": injury_status or "sin parte ESPN",
                "last_game_date": last_date or None,
                "prob": round(prob, 4),
            }
            for tier in (0.95, 0.90, cfg.min_freq20):
                if f20["pct"] >= tier:
                    by_tier[tier] = leg  # el logro más alto de cada nivel
        options.extend(by_tier.values())
    # Como mucho 3 opciones por jugador en el pool de la combinada:
    # las de mejor probabilidad con línea con más sentido.
    options.sort(key=lambda l: (l["prob"] + 0.03 * min(1.0, l["line_ratio"])),
                 reverse=True)
    seen, kept = set(), []
    for leg in options:
        key = (leg["stat"], leg["threshold"])
        if key in seen:
            continue
        seen.add(key)
        kept.append(leg)
        if len(kept) >= 3:
            break
    return kept


def _combo_score(legs: list[dict], estimate: dict,
                 cfg: MyMatchConfig) -> float:
    """Puntúa apuntando a cuota estimada >1,50 sin regalar conjunta.

    Antes se apuntaba a conjunta ~67% (justa ~1,47) y Winamax pagaba
    ~1,39: no servía. Ahora manda la cuota estimada tras recorte:
    ideal ~1,55; por debajo de 1,51 se penaliza fuerte (no llega) y
    por encima de ~1,65 también (conjunta demasiado baja).
    """
    estimated = estimate["estimated_winamax_odds"] or 0
    joint = estimate["joint_probability"]
    score = -abs(estimated - cfg.target_estimated_odds) * 2.0
    if estimated < cfg.min_estimated_odds:
        score -= (cfg.min_estimated_odds - estimated) * 6.0
    if estimated > 1.65:
        score -= (estimated - 1.65) * 3.0
    score += joint * 0.35  # a igual cuota, más probabilidad manda
    score -= 0.03 * (len(legs) - 4)  # cada pata extra multiplica margen
    score += 0.01 * (sum(min(1.0, l["line_ratio"]) for l in legs) / len(legs))
    weakest = min(l["prob"] for l in legs)
    score += 0.10 * weakest
    if weakest < 0.86:
        score -= (0.86 - weakest) * 0.50
    teams = Counter(l["team"] for l in legs)
    score -= 0.004 * sum(c * (c - 1) // 2 for c in teams.values())
    stats = Counter(l["stat"] for l in legs)
    score -= 0.003 * sum(c * (c - 1) // 2 for c in stats.values())
    score -= 0.002 * stats.get("player_assists", 0)
    return score


def build_candidate(game: dict, pool: list[dict],
                    cfg: MyMatchConfig) -> dict | None:
    """Mejor combinada 4-5 patas que apunte a cuota estimada >1,50."""
    teams = {game["away"]["team"], game["home"]["team"]}
    # Pool acotado y equilibrado por equipo para enumerar sin explotar.
    bounded: list[dict] = []
    for team in teams:
        legs = sorted((l for l in pool if l["team"] == team),
                      key=lambda l: l["prob"], reverse=True)[:12]
        bounded.extend(legs)
    best: tuple[float, list[dict], dict] | None = None
    for size in range(cfg.min_legs, cfg.max_legs + 1):
        for legs in combinations(bounded, size):
            if len({l["player_id"] or l["player"] for l in legs}) < size:
                continue  # una pata por jugador
            team_counts = Counter(l["team"] for l in legs)
            if set(team_counts) != teams:
                continue  # al menos una pata de cada equipo
            if max(team_counts.values()) > (3 if size == 5 else size - 1):
                continue
            if not is_combinable(list(legs)):
                continue
            if Counter(l["stat"] for l in legs).get("player_points", 0) > 3:
                continue
            estimate = joint_estimate(
                [l["prob"] for l in legs],
                haircut_per_leg=cfg.winamax_haircut_per_leg)
            if (estimate["estimated_winamax_odds"]
                    < cfg.min_estimated_odds
                    or estimate["estimated_winamax_odds"]
                    > cfg.max_estimated_odds
                    or estimate["joint_probability"] < cfg.min_joint):
                continue  # no llega a >1,50 estimado o conjunta floja
            score = _combo_score(list(legs), estimate, cfg)
            if best is None or score > best[0]:
                best = (score, list(legs), estimate)
    if best is None:
        return None
    _, legs, estimate = best
    legs.sort(key=lambda l: l["prob"], reverse=True)
    weakest = min(legs, key=lambda l: l["prob"])
    warnings = [
        "Correlación mismo partido: ritmo, paliza y minutos pueden "
        "tumbar varias patas a la vez; la conjunta ya lleva descuento "
        "y rango conservador, no es solo el producto.",
        f"Pata débil: {weakest['player']} {weakest['label_es']} "
        f"({weakest['prob']:.0%} conservador, "
        f"{weakest['freq20']['hits']}/{weakest['freq20']['sample']} "
        "en últimos 20).",
        "Cuota real estimada en Winamax ~"
        f"{_fmt(estimate['estimated_winamax_odds'])} (rango "
        f"{_fmt(estimate['estimated_odds_range'][0])}-"
        f"{_fmt(estimate['estimated_odds_range'][1])}), estimada con "
        "el recorte observado (justa ~1,52 pagaba 1,39 con 3 "
        "patas); comprobar la real en Winamax con estos escalones "
        "exactos.",
        "Aviso de valor: pasar de 1,50 no es tener valor. Solo hay "
        f"valor si Winamax paga >= {_fmt(estimate['min_fair_odds'])} "
        "(cuota mínima justa); a la cuota estimada el EV sería "
        f"{estimate['ev_at_estimated_odds']:+.1%}".replace(".", ",")
        + ". Si paga menos que la justa, es cuota baja sin valor "
        "aunque pase de 1,50.",
        "Lesiones/minutos según ESPN al generar; revisar parte y "
        "titulares antes del partido. Caducada al empezar: no apostar.",
    ]
    if estimate["estimated_winamax_odds"] <= cfg.target_odds:
        warnings.append(
            "Ojo: la cuota estimada no pasa de 1,50; no cumple el "
            "objetivo aunque las patas sean seguras.")
    return {
        "event": (f"{game['away'].get('team_name') or game['away']['team']} @ "
                  f"{game['home'].get('team_name') or game['home']['team']}"),
        "away": game["away"]["team"], "home": game["home"]["team"],
        "start_time": game["start_utc"],
        "status": "candidata_a_comprobar_en_winamax",
        "value_warning": (
            "Cuota estimada >1,50 no significa valor: solo hay "
            "valor si la cuota real de Winamax alcanza la mínima "
            "justa."),
        "combinable": True,
        "compatibility": {
            "status": "combinable_segun_reglas_conservadoras",
            "rules": COMPATIBILITY_RULES,
            "excluded_families": sorted(INCOMPATIBLE_STATS),
        },
        "legs": legs,
        **estimate,
        "target_odds": cfg.target_odds,
        "winamax_odds": None,
        "weakest_leg": {
            "player": weakest["player"], "team": weakest["team"],
            "stat": weakest["stat"], "line": weakest["line"],
            "label_es": weakest["label_es"], "prob": weakest["prob"],
        },
        "warnings": warnings,
    }


# --- Combinadas entre partidos (estilo foto amigo) ---
# Combinada normal Winamax: una pata por partido, líneas bajas de
# rebotes/puntos/asistencias. Aquí sí existen líneas .5 corrientes
# (1,5/2,5/3,5 rebotes), no los escalones MyMatch. Cuota estimada
# alta sale de multiplicar 4 patas ~1,4-1,6; la conjunta honesta
# cae a ~15-30% y el EV a la cuota estimada es negativo por el
# margen: no se presenta como valor salvo que la cuota real alcance
# la mínima justa.
CROSS_LINES = {
    "player_points": (4.5, 9.5, 14.5, 19.5, 24.5),
    "player_rebounds": (1.5, 2.5, 3.5, 4.5, 5.5, 6.5, 7.5),
    "player_assists": (1.5, 2.5, 3.5, 4.5, 5.5, 6.5),
}
# Radar/rachas: los CINCO mercados de jugador, no solo los de MyMatch.
# Triples y PRA no entran en combinadas MyMatch/entre partidos, pero sí
# deben verse como pick suelto a comprobar (queja 2026-12-18: solo se
# veían rebotes/triples del feed y faltaban puntos/asistencias/PRA).
RADAR_STAT_DEFS = {
    **STAT_DEFS,
    "player_threes": ("triples", 1, 0.40),
    "player_points_rebounds_assists": ("puntos+rebotes+asistencias", 10, 0.40),
}
RADAR_LINES = {
    **CROSS_LINES,
    "player_threes": (0.5, 1.5, 2.5, 3.5),
    "player_points_rebounds_assists": (14.5, 19.5, 24.5, 29.5, 34.5, 39.5),
}
BLIND_STATS = ("player_points", "player_assists",
               "player_points_rebounds_assists")
CROSS_METHOD_NOTE = (
    "Combinadas entre partidos: 4 patas de 4 partidos distintos, "
    "líneas bajas de puntos/rebotes/asistencias, frecuencia "
    ">=60% en últimos 20 y >=70% en últimos 10, sin parte de "
    "lesión ESPN. Probabilidad suavizada por pata; conjunta = "
    "producto (partidos distintos, sin descuento de correlación "
    "del mismo partido) con rango prudente. Cuota estimada = "
    "cuota justa con recorte x0,97 por pata; no es la cuota real, "
    "comprobarla en Winamax. Cuota alta no es valor: solo hay "
    "valor si la real alcanza la mínima justa; a la estimada el "
    "EV es negativo por el margen multiplicado.")
CROSS_RISK_NOTE = (
    "Riesgo: 4 patas multiplican el margen y la probabilidad de "
    "que entren todas es baja aunque cada pata parezca fácil; "
    "una sola pata floja tumba la combinada. Revisar parte y "
    "titulares de los 4 partidos. Análisis, no apuesta colocada.")


def cross_leg_options(player, games, injury_status, cfg, stat_defs=None, lines=None, keep=6):
    """Patas bajas para combinada entre partidos (prob. 0,62-0,85)."""
    if injury_status and injury_status.strip().lower() in INJURY_EXCLUDE:
        return []
    played = [g for g in games if g.get("minutes") is not None]
    if len(played) < cfg.min_sample:
        return []
    recent10 = played[-10:]
    minutes_recent10 = sum(g["minutes"] for g in recent10) / len(recent10)
    if minutes_recent10 < 15.0:
        return []
    options = []
    for stat, (label, _min_thr, _ratio) in (stat_defs or STAT_DEFS).items():
        values = [g[stat] for g in played if g.get(stat) is not None]
        if len(values) < cfg.min_sample:
            continue
        mean20 = sum(values[-20:]) / len(values[-20:])
        best = None
        for line in (lines or CROSS_LINES)[stat]:
            threshold = int(line + 0.5)
            if threshold > mean20 * 1.6:
                continue
            f5 = _freq(values, line, 5); f10 = _freq(values, line, 10)
            f20 = _freq(values, line, 20)
            if (f20["pct"] < cfg.cross_min_freq20
                    or f10["pct"] < cfg.cross_min_freq10
                    or f5["pct"] < 0.60):
                continue
            smooth20 = (f20["hits"] + 6.5) / (f20["sample"] + 10.0)
            smooth10 = (f10["hits"] + 3.25) / (f10["sample"] + 5.0)
            prob = 0.65 * smooth20 + 0.35 * smooth10
            exact_share = (sum(1 for v in values[-20:] if v == threshold)
                           / len(values[-20:]))
            prob -= min(0.03, exact_share * 0.12)
            if not (0.60 <= prob <= 0.86):
                continue
            leg = {
                "player": player.get("player"),
                "player_id": player.get("player_id"),
                "team": player.get("team"), "stat": stat,
                "stat_label": label, "line": line,
                "threshold": threshold, "direction": "over",
                "label_es": f"al menos {threshold} {label}",
                "winamax_line_label": (
                    f"Más de {str(line).replace('.', ',')} {label}"),
                "line_source": "linea_baja_combinada_entre_partidos",
                "freq5": f5, "freq10": f10, "freq20": f20,
                "last_values": [int(v) if float(v).is_integer() else v
                                for v in values[-10:]],
                "mean20": round(mean20, 1),
                "minutes": {"season": player.get("minutes"),
                            "last10": round(minutes_recent10, 1)},
                "injury_status": injury_status or "sin parte ESPN",
                "prob": round(prob, 4),
                "estimated_leg_odds": round(0.97 / prob, 2),
            }
            options.append(leg)
    # Varias líneas por jugador: para cuota alta hacen falta patas
    # ~65-75%, no solo las más seguras ~85%.
    options.sort(key=lambda l: abs(l["prob"] - 0.70))
    if stat_defs is not None:  # radar: primero una línea por mercado
        first, rest, seen_stat = [], [], set()
        for leg in options:
            (rest if leg["stat"] in seen_stat else first).append(leg)
            seen_stat.add(leg["stat"])
        options = first + rest
    seen, kept = set(), []
    for leg in options:
        key = (leg["stat"], leg["line"])
        if key in seen: continue
        seen.add(key); kept.append(leg)
        if len(kept) >= keep: break
    return kept


def radar_leg_options(player, games, injury_status, cfg):
    """Rachas de los 5 mercados para explorador/radar (no combinadas)."""
    return cross_leg_options(player, games, injury_status, cfg,
                             stat_defs=RADAR_STAT_DEFS,
                             lines=RADAR_LINES, keep=10)


def build_cross_candidates(pools_by_game, cfg, limit=3):
    """Mejores combinadas de 4 patas, una por partido, diversas."""
    games = [(g, sorted(pool, key=lambda l: abs(l["prob"] - 0.70))[:10])
             for g, pool in pools_by_game if pool]
    if len(games) < cfg.cross_legs:
        return []
    scored = []
    for game_combo in combinations(games, cfg.cross_legs):
        starts = [datetime.fromisoformat(g["start_utc"]) for g, _ in game_combo]
        if (max(starts) - min(starts)).total_seconds() > 12 * 3600:
            continue  # misma noche, no mezclar dos jornadas
        for legs in _product(*[pool for _g, pool in game_combo]):
            if len({l["player_id"] or l["player"] for l in legs}) < len(legs):
                continue
            probs = [l["prob"] for l in legs]
            joint = 1.0
            for prob in probs:
                joint *= prob
            fair = 1.0 / joint
            estimated = fair * (cfg.winamax_haircut_per_leg ** len(legs))
            if not (cfg.cross_min_estimated_odds <= estimated
                    <= cfg.cross_max_estimated_odds):
                continue
            weakest = min(probs)
            score = (-abs(estimated - cfg.cross_target_estimated_odds)
                     + joint * 2.0 + weakest)
            scored.append((score, game_combo, list(legs), joint,
                           fair, estimated))
    scored.sort(key=lambda x: x[0], reverse=True)
    out, used = [], []
    for _score, game_combo, legs, joint, fair, estimated in scored:
        keys = {(l["player_id"] or l["player"], l["stat"], l["line"])
                for l in legs}
        if any(len(keys & u) >= 3 for u in used):
            continue  # diversidad: no repetir casi la misma combinada
        used.append(keys)
        legs_out = []
        for (game, _pool), leg in zip(game_combo, legs):
            leg = dict(leg)
            leg["event"] = (f"{game['away'].get('team_name') or game['away']['team']} @ "
                            f"{game['home'].get('team_name') or game['home']['team']}")
            leg["start_time"] = game["start_utc"]
            legs_out.append(leg)
        weakest = min(legs_out, key=lambda l: l["prob"])
        ev_est = joint * estimated - 1
        out.append({
            "mode": "combinada_entre_partidos",
            "event": " + ".join(l["event"] for l in legs_out),
            "start_time": min(l["start_time"] for l in legs_out),
            "status": "candidata_a_comprobar_en_winamax",
            "legs": legs_out,
            "joint_probability": round(joint, 4),
            "joint_product_reference": round(joint, 4),
            "joint_range": [round(joint * 0.85, 4),
                            round(min(0.95, joint * 1.10), 4)],
            "min_fair_odds": round(fair, 2),
            "estimated_winamax_odds": round(estimated, 2),
            "estimated_odds_range": [round(estimated * 0.94, 2),
                                     round(estimated * 1.06, 2)],
            "ev_at_estimated_odds": round(ev_est, 4),
            "winamax_odds": None,
            "value_warning": (
                "Cuota alta no significa valor: solo hay valor si "
                "la cuota real de Winamax alcanza la mínima justa "
                f"{_fmt(round(fair,2))}; a la cuota estimada el EV "
                f"es {ev_est:+.1%}".replace(".", ",") + "."),
            "weakest_leg": {"player": weakest["player"],
                            "team": weakest["team"],
                            "stat": weakest["stat"],
                            "line": weakest["line"],
                            "label_es": weakest["label_es"],
                            "prob": weakest["prob"]},
            "warnings": [
                f"Pata débil: {weakest['player']} "
                f"{weakest['label_es']} ({weakest['prob']:.0%} "
                f"conservador, {weakest['freq20']['hits']}/"
                f"{weakest['freq20']['sample']} en últimos 20).",
                "Cuota estimada, no real: comprobar en Winamax "
                "que cada línea existe; si una línea sube, la "
                "candidata ya no vale tal cual.",
                "Revisar parte y titulares de los 4 partidos; "
                "caducada al empezar el primero.",
            ],
        })
        if len(out) >= limit:
            break
    return out


def _streaks(cross_pools, limit=100):
    """Explorador de rachas: patas con frecuencia 5/10/20 clara."""
    seen, out = set(), []
    for game, pool in cross_pools:
        for leg in pool:
            key = (leg["player_id"] or leg["player"], leg["stat"], leg["line"])
            if key in seen:
                continue
            if leg["threshold"] < 0.55 * (leg.get("mean20") or 0):
                continue  # línea trivial, no es racha útil
            seen.add(key)
            item = dict(leg)
            item["event"] = (f"{game['away'].get('team_name') or game['away']['team']} @ "
                             f"{game['home'].get('team_name') or game['home']['team']}")
            item["start_time"] = game["start_utc"]
            # Radar «comprobar en Winamax» (2026-12-18, caso Edgecombe
            # +2,5 asistencias 19/20): el feed OddsPapi de Winamax ES
            # no trae puntos/asistencias/PRA ni líneas bajas milestone,
            # así que estas líneas existen en la app pero el escaneo no
            # las ve. No se inventa cuota: se da la mínima justa y la
            # que daría +5 % de EV con la probabilidad conservadora.
            prob = item.get("prob") or 0
            if prob > 0:
                item["fair_min_odds"] = round(1.0 / prob, 2)
                item["odds_for_5pct_ev"] = round(1.05 / prob, 2)
            item["feed_blind_spot"] = item.get("stat") in (
                "player_points", "player_assists",
                "player_points_rebounds_assists")
            out.append(item)
    out.sort(key=lambda l: (l["freq10"]["pct"], l["freq20"]["pct"],
                            l["freq5"]["pct"]), reverse=True)
    # Equilibrio por mercado: ningún mercado tapa a los demás; los
    # cinco (puntos/rebotes/asistencias/triples/PRA) deben verse.
    capped, counts = [], Counter()
    for item in out:
        if counts[item["stat"]] >= 25:
            continue
        counts[item["stat"]] += 1
        capped.append(item)
        if len(capped) >= limit:
            break
    return capped


def _enrich_with_market_reference(streaks, now):
    """Cruza rachas con referencia milestone PropLine ya descargada.

    La frecuencia sola sobreestima (Edgecombe 19/20 = 95 % bruto; el
    mercado milestone lo pone ~76 % justo). Manda la probabilidad
    conservadora menor entre frecuencia suavizada y mercado. Solo
    lee la caché local PropLine (<12 h); sin caché fresca, no toca
    nada y la nota lo dice. Nunca crea alertas.
    """
    cache = (Path(__file__).resolve().parent.parent
             / "data" / "cache" / "propline" / "basketball_nba.json")
    try:
        raw = json.loads(cache.read_text(encoding="utf-8"))
        fetched = datetime.fromisoformat(raw["fetched_at"])
        if fetched.tzinfo is None:
            fetched = fetched.replace(tzinfo=timezone.utc)
        if now - fetched > timedelta(hours=12):
            return 0
        from bot.propline import _norm, milestone_reference
        refs = milestone_reference(raw.get("payload"))
    except Exception:
        return 0
    enriched = 0
    for s in streaks:
        ref = refs.get((_norm(s["player"]), s["stat"], float(s["line"])))
        if not ref:
            continue
        s["market_reference"] = ref
        governing = min(s.get("prob") or 1.0,
                        ref["conservative_probability"])
        s["governing_probability"] = round(governing, 4)
        if governing > 0:
            s["fair_min_odds"] = round(1.0 / governing, 2)
            s["odds_for_5pct_ev"] = round(1.05 / governing, 2)
        enriched += 1
    return enriched


def _check_in_winamax(streaks, limit=15):
    """Líneas fuertes que el feed no ve: comprobar cuota en Winamax.

    Solo rachas al nivel MyMatch (>=85 % en 20 y >=80 % en 10) de
    mercados ciegos en el feed (puntos/asistencias/PRA) o líneas bajas.
    No es alerta ni recomendación: sin cuota real de Winamax ES no hay
    doble confirmación. Vale la pena mirar solo si Winamax paga al
    menos `odds_for_5pct_ev`; por debajo de `fair_min_odds` no hay
    valor aunque entre casi siempre (la casa ya lo paga barato).
    """
    eligible = [s for s in streaks
                if s["freq20"]["pct"] >= 0.85
                and s["freq10"]["pct"] >= 0.80
                and s.get("fair_min_odds") and s.get("feed_blind_spot")]
    # Reparto entre mercados ciegos: puntos, asistencias y PRA deben
    # verse los tres, no solo el que más rachas acumule.
    out, counts = [], Counter()
    for s in eligible:
        if counts[s["stat"]] >= 5:
            continue
        counts[s["stat"]] += 1
        out.append({k: s.get(k) for k in (
            "player", "team", "stat", "stat_label", "line", "label_es",
            "winamax_line_label", "freq5", "freq10", "freq20",
            "last_values", "mean20", "minutes", "injury_status",
            "prob", "fair_min_odds", "odds_for_5pct_ev", "event",
            "start_time", "market_reference",
            "governing_probability")})
        if len(out) >= limit:
            break
    return out


def generate(espn, now: datetime | None = None,
             cfg: MyMatchConfig | None = None) -> dict:
    """Candidatas reales de la ventana hoy/madrugada, solo ESPN."""
    cfg = cfg or MyMatchConfig()
    now = now or datetime.now(timezone.utc)
    if now.tzinfo is None:
        now = now.replace(tzinfo=timezone.utc)
    start, end = window_canary(now)
    games_by_id: dict[str, dict] = {}
    day = start.date() - timedelta(days=1)
    while day <= end.date():
        for game in espn.scoreboard(day):
            if game.get("game_id"):
                games_by_id[str(game["game_id"])] = game
        day += timedelta(days=1)
    games = []
    for game in games_by_id.values():
        try:
            starts = datetime.fromisoformat(
                str(game.get("start_utc")).replace("Z", "+00:00"))
        except ValueError:
            continue
        if (start <= starts.astimezone(CANARY) < end and starts > now
                and game.get("state") in (None, "pre")):
            game = dict(game)
            game["start_utc"] = starts.astimezone(timezone.utc).isoformat()
            games.append(game)
    games.sort(key=lambda g: g["start_utc"])

    players = espn.player_per_game_stats(limit=1000, qualified=False)
    injuries = {normalize_name(r["player"]): r.get("status")
                for r in espn.injuries() if r.get("player")}
    candidates, without, global_warnings = [], [], []
    cross_pools = []
    radar_pools = []
    for game in games:
        pool: list[dict] = []
        cross_pool: list[dict] = []
        radar_pool: list[dict] = []
        checked = excluded_injury = 0
        for side in ("away", "home"):
            team = game[side]["team"]
            roster = [p for p in players if p.get("team") == team
                      and (p.get("minutes") or 0) >= cfg.min_minutes_season
                      and (p.get("games") or 0) >= 15
                      and p.get("player_id")]
            roster.sort(key=lambda p: p["minutes"], reverse=True)
            kept = []
            for player in roster:
                status = injuries.get(normalize_name(player["player"]))
                if status and status.strip().lower() in INJURY_EXCLUDE:
                    excluded_injury += 1
                    continue
                kept.append((player, status))
                if len(kept) >= cfg.max_players_per_team:
                    break
            for player, status in kept:
                checked += 1
                try:
                    log = espn.player_gamelog(player["player_id"])
                except Exception as exc:  # un jugador no tumba la jornada
                    global_warnings.append(
                        f"Sin gamelog ESPN de {player['player']}: {exc}")
                    continue
                # Sin jugar hace >10 días y sin parte: no fiarse.
                last = str(log[-1].get("date") or "")[:10] if log else ""
                try:
                    last_day = datetime.fromisoformat(last).date()
                    if (now.date() - last_day).days > 10:
                        global_warnings.append(
                            f"{player['player']} excluido: último partido "
                            f"ESPN {last}, hace >10 días.")
                        continue
                except ValueError:
                    pass
                pool.extend(leg_options(player, log, status, cfg))
                cross_pool.extend(cross_leg_options(player, log, status, cfg))
                radar_pool.extend(radar_leg_options(player, log, status, cfg))
        cross_pools.append((game, cross_pool))
        radar_pools.append((game, radar_pool))
        candidate = build_candidate(game, pool, cfg)
        if candidate:
            # Back-to-back: equipo que jugó en las 36 h previas según
            # el marcador ESPN ya consultado (minutos/cansancio).
            starts = datetime.fromisoformat(game["start_utc"])
            b2b = []
            for side in ("away", "home"):
                team = game[side]["team"]
                for other in games_by_id.values():
                    if str(other.get("game_id")) == str(game.get("game_id")):
                        continue
                    if team not in (other["away"]["team"],
                                    other["home"]["team"]):
                        continue
                    try:
                        other_start = datetime.fromisoformat(
                            str(other.get("start_utc")).replace(
                                "Z", "+00:00"))
                    except ValueError:
                        continue
                    if starts - timedelta(hours=36) <= other_start < starts:
                        b2b.append(team)
                        break
            candidate["back_to_back"] = b2b
            if b2b:
                candidate["warnings"].append(
                    "Back-to-back según ESPN: " + ", ".join(b2b)
                    + " jugó en las 36 h previas; minutos y piernas "
                    "pueden bajar, revisar rotación.")

            candidate["players_checked"] = checked
            candidate["excluded_injury"] = excluded_injury
            candidate["leg_options"] = len(pool)
            candidates.append(candidate)
        else:
            without.append({
                "event": (f"{game['away'].get('team_name')} @ "
                          f"{game['home'].get('team_name')}"),
                "start_time": game["start_utc"],
                "reason": (f"sin combinada 4-5 que apunte a cuota "
                           f"estimada >1,50 al nivel exigido "
                           f"({len(pool)} opciones de pata >=85% en 20 y "
                           f">=80% en 10 entre {checked} jugadores "
                           "revisados); no se fuerza"),
            })
    candidates.sort(key=lambda c: (c["start_time"],
                                   -c["joint_probability"]))
    streaks = _streaks(radar_pools)
    market_enriched = _enrich_with_market_reference(streaks, now)
    return {
        "generated_at": now.astimezone(timezone.utc).isoformat(),
        "generated_at_canary": now.astimezone(CANARY).isoformat(),
        "window": {"start": start.isoformat(), "end": end.isoformat(),
                   "timezone": "Atlantic/Canary",
                   "note": "hoy 00:00 a mañana 07:00 hora canaria; "
                           "solo partidos sin empezar"},
        "source": "ESPN gratuito (caché diaria); sin gasto OddsPapi",
        "method_note": METHOD_NOTE,
        "risk_note": RISK_NOTE,
        "odds_note": ("Cuota real estimada Winamax = cuota justa x "
                      "0,97 por pata (calibrado foto real 2026-12-16: "
                      "justa ~1,52 pagaba 1,39 con 3 patas). Es "
                      "estimación, no cuota real: comprobar en "
                      "Winamax. Pasar de 1,50 no es valor; valor "
                      "solo si la real alcanza la mínima justa."),
        "compatibility_rules": COMPATIBILITY_RULES,
        "winamax_ladders": {k: list(v)
                            for k, v in WINAMAX_LADDERS.items()},
        "ladder_note": LADDER_NOTE,
        "incompatible_families": INCOMPATIBLE_STATS,
        "config": {
            "min_freq20": cfg.min_freq20, "min_freq10": cfg.min_freq10,
            "min_sample": cfg.min_sample,
            "min_minutes_season": cfg.min_minutes_season,
            "legs": [cfg.min_legs, cfg.max_legs],
            "target_odds": cfg.target_odds,
            "target_estimated_odds": cfg.target_estimated_odds,
            "min_estimated_odds": cfg.min_estimated_odds,
            "winamax_haircut_per_leg": cfg.winamax_haircut_per_leg,
        },
        "games_considered": len(games),
        "candidates": candidates,
        "cross_game_candidates": build_cross_candidates(cross_pools, cfg),
        "streaks": streaks,
        "check_in_winamax": _check_in_winamax(streaks),
        "market_reference_enriched": market_enriched,
        "check_in_winamax_note": (
            "Líneas fuertes de puntos/asistencias/PRA que el feed "
            "gratuito de Winamax ES no trae (solo rebotes/triples): "
            "existen en la app como líneas bajas/milestone pero el "
            "escaneo no las ve. No son alertas: comprobar la cuota "
            "real en Winamax; solo hay valor si paga al menos la "
            "cuota objetivo (+5 % EV). Por debajo de la mínima justa "
            "no hay valor aunque entre casi siempre."),
        "cross_method_note": CROSS_METHOD_NOTE,
        "cross_risk_note": CROSS_RISK_NOTE,
        "games_without_candidate": without,
        "warnings": global_warnings,
    }


def export_mymatch(payload: dict, path: str | Path) -> Path:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=1),
                    encoding="utf-8")
    return path


def _fmt(value: float, decimals: int = 2) -> str:
    return f"{value:.{decimals}f}".replace(".", ",")


def _pct_es(value: float) -> str:
    return f"{value:.1%}".replace(".", ",")


def format_mymatch_es(payload: dict) -> str:
    lines = [
        "Combinadas MyMatch (mismo partido NBA, líneas bajas) — "
        "solo análisis, sin cuota Winamax en el feed",
        f"Generado: {payload['generated_at_canary'][:16].replace('T', ' ')} "
        f"Canarias · ventana {payload['window']['start'][:16]} a "
        f"{payload['window']['end'][:16]} · ESPN sin gasto OddsPapi",
        payload["method_note"],
        payload["risk_note"],
        "Compatibilidad: " + " ".join(
            payload.get("compatibility_rules", COMPATIBILITY_RULES)),
        f"Partidos en ventana: {payload['games_considered']} · "
        f"candidatas: {len(payload['candidates'])}",
    ]
    for cand in payload["candidates"]:
        start = datetime.fromisoformat(
            cand["start_time"]).astimezone(CANARY)
        lines.append(
            f"\n{cand['event']} · {start:%d/%m %H:%M} Canarias · "
            f"{len(cand['legs'])} patas · conjunta conservadora "
            f"{_pct_es(cand['joint_probability'])} (rango "
            f"{_pct_es(cand['joint_range'][0])}-"
            f"{_pct_es(cand['joint_range'][1])}, producto "
            f"{_pct_es(cand['joint_product_reference'])}) · "
            f"cuota mínima justa {_fmt(cand['min_fair_odds'])} · "
            f"cuota real estimada Winamax ~"
            f"{_fmt(cand.get('estimated_winamax_odds') or 0)} "
            f"(rango {_fmt((cand.get('estimated_odds_range') or [0,0])[0])}-"
            f"{_fmt((cand.get('estimated_odds_range') or [0,0])[1])}; "
            "estimación tras recorte, comprobar la real; >1,50 no "
            "es valor si no alcanza la justa)")
        for leg in cand["legs"]:
            lines.append(
                f"  - {leg['player']} ({leg['team']}): "
                f"{leg.get('winamax_line_label') or leg['label_es']} "
                f"({leg['label_es']}) · "
                f"{leg['freq5']['hits']}/{leg['freq5']['sample']} · "
                f"{leg['freq10']['hits']}/{leg['freq10']['sample']} · "
                f"{leg['freq20']['hits']}/{leg['freq20']['sample']} "
                f"(5/10/20) · prob. conservadora {_pct_es(leg['prob'])} · "
                f"{_fmt(leg['minutes']['last10'], 1)} min últ.10 · "
                f"{leg['injury_status']} · últimos 10: "
                + "-".join(str(v) for v in leg["last_values"]))
        lines += [f"  Aviso: {w}" for w in cand["warnings"]]
    for cand in payload.get("cross_game_candidates", []):
        lines.append(
            f"\nCombinada entre partidos · {len(cand['legs'])} patas · "
            f"conjunta honesta {_pct_es(cand['joint_probability'])} "
            f"(rango {_pct_es(cand['joint_range'][0])}-"
            f"{_pct_es(cand['joint_range'][1])}) · cuota mínima justa "
            f"{_fmt(cand['min_fair_odds'])} · cuota estimada Winamax ~"
            f"{_fmt(cand['estimated_winamax_odds'])} · EV a la estimada "
            f"{cand['ev_at_estimated_odds']:+.1%}".replace(".", ",")
            + " · cuota alta no es valor si no alcanza la justa")
        for leg in cand["legs"]:
            lines.append(
                f"  - {leg['event']} · {leg['player']} ({leg['team']}): "
                f"{leg['winamax_line_label']} · "
                f"{leg['freq5']['hits']}/{leg['freq5']['sample']} · "
                f"{leg['freq10']['hits']}/{leg['freq10']['sample']} · "
                f"{leg['freq20']['hits']}/{leg['freq20']['sample']} "
                f"(5/10/20) · prob. {_pct_es(leg['prob'])}")
    for game in payload["games_without_candidate"]:
        lines.append(f"\nSin candidata: {game['event']} — {game['reason']}")
    lines += [f"Aviso: {w}" for w in payload["warnings"]]
    return "\n".join(lines)
