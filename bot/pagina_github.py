"""Genera docs/index.html: página estática QUILLO LAB para GitHub Pages.

Claridad primero, sin relajar la precisión: Inicio abre con una
pantalla de decisión (veredicto, semáforo de frescura por bloque,
cuenta atrás/caducidad y siguiente acción) y cada pick lleva una
explicación IA en cuatro pasos —qué miro, por qué pasa o falla, qué
puede tumbarlo y qué comprobar— sin inventar datos que la foto no
trae. Pantallas cortas con pestañas fijas (abajo), cabecera compacta,
botones grandes de un toque, accesibilidad (salto al contenido,
foco visible, aria-current/pressed/live, movimiento reducido) y el
resto plegado con «Ver más». Inicio explica qué es ALERTA (pasa la doble
confirmación), OBSERVACIÓN/«cerca» (falla algo: estudiar, no apostar
como alerta) y SIN VALOR (la cuota no compensa: se descarta). Cada
sección dice de cuándo son sus datos en hora canaria y hace cuánto se
tomó la foto (la edad se actualiza en el navegador y avisa si la foto
es vieja); regenerar la página NO refresca los datos. MyMatch muestra
la cuota que Winamax DEBE pagar como mínimo (objetivo >1,50 y cuota
mínima justa), nunca una cuota real inventada: la real no viene en el
feed y se comprueba a mano en Winamax. Solo se publican alertas de
Winamax. Sin bankroll, sin secretos y sin datos personales.
Alertas/picks salen de data/panel-*.json y estudios/;
Señales/NBA/Partidos/Consultorio salen de data/pagina-foto.json, que
se refresca desde las acciones del panel tras cada escaneo. Se sube
al repo público; GitHub Pages la sirve tal cual.

Uso:
    python3 -m bot.pagina_github [directorio_salida]
Por defecto escribe en docs/ del proyecto.
"""
from __future__ import annotations

import html
import json
import re
import sys
from datetime import datetime, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parent.parent
CANARY = ZoneInfo("Atlantic/Canary")


def _load(name):
    p = ROOT / "data" / name
    return json.loads(p.read_text(encoding="utf-8")) if p.exists() else {}


def _hora(iso):
    if not iso:
        return ""
    try:
        dt = datetime.fromisoformat(iso.replace("Z", "+00:00")).astimezone(CANARY)
    except ValueError:
        return ""
    dias = ["lun", "mar", "mié", "jue", "vie", "sáb", "dom"]
    return f"{dias[dt.weekday()]} {dt:%d/%m %H:%M} (Canarias)"


def _dt(iso):
    if not iso:
        return None
    try:
        return datetime.fromisoformat(str(iso).replace("Z", "+00:00"))
    except ValueError:
        return None


def _frescura(etiqueta, iso, ahora):
    """«Datos de alertas: hoy 21:16 Canarias · hace 28 min» + aviso si vieja.

    La edad se recalcula en el navegador (data-ts): una foto vieja se
    nota aunque la página se abra horas después de generarla. Foto de
    más de 12 h = vieja (los escaneos son mañana y noche); entre 6 y
    12 h se marca para revisar antes de fiarse de una cuota."""
    dt = _dt(iso)
    if dt is None:
        return (f"<p class='frescura vieja'>⚠️ {html.escape(etiqueta)}: "
                f"sin fecha conocida; no fiarse hasta el próximo escaneo.</p>")
    local = dt.astimezone(CANARY)
    edad_h = (ahora - local).total_seconds() / 3600
    if edad_h < 1:
        edad = f"hace {max(0, round(edad_h * 60))} min"
    elif edad_h < 48:
        edad = f"hace {edad_h:.1f} h".replace(".", ",")
    else:
        edad = f"hace {edad_h / 24:.1f} días".replace(".", ",")
    clase = " vieja" if edad_h > 12 else " revisar" if edad_h > 6 else ""
    aviso = (" · ⚠️ foto vieja: espera al próximo escaneo antes de "
             "fiarte de cuotas" if edad_h > 12 else
             " · revisa la cuota en Winamax, puede haber cambiado"
             if edad_h > 6 else "")
    return (f"<p class='frescura{clase}' data-ts='{html.escape(str(iso))}' "
            f"data-etiqueta='{html.escape(etiqueta)}'>🕐 Datos de "
            f"{html.escape(etiqueta)}: {local:%d/%m %H:%M} Canarias · "
            f"<span class='edad'>{edad}</span>{aviso}</p>")


def _edad_h(iso, ahora):
    dt = _dt(iso)
    return None if dt is None else (ahora - dt.astimezone(CANARY)).total_seconds() / 3600


def _semaforo(bloques, ahora):
    """Semáforo de frescura por bloque: verde ≤6 h, ámbar ≤12 h, rojo >12 h.

    Cada chip lleva data-ts para que el navegador lo envejezca en vivo:
    abrir la página horas después no puede pintar como fresco lo viejo."""
    chips = []
    for etiqueta, iso in bloques:
        edad = _edad_h(iso, ahora)
        if edad is None:
            clase, estado = "rojo", "sin fecha"
        elif edad <= 6:
            clase, estado = "verde", "fresco"
        elif edad <= 12:
            clase, estado = "ambar", "revisar cuota"
        else:
            clase, estado = "rojo", "foto vieja"
        chips.append(
            f"<span class='chip {clase}' data-ts='{html.escape(str(iso or ''))}'>"
            f"{html.escape(etiqueta)}: <b class='chip-estado'>{estado}</b></span>")
    return ("<div class='semaforo' role='group' "
            "aria-label='Frescura de los datos por bloque'>"
            + "".join(chips) + "</div>")


def _explicacion_ia(que, por_que, riesgo, comprobar):
    """Explicación clara por pick, siempre con la misma estructura.

    Solo ordena lo que ya trae la foto (motivo, frecuencia, cuota);
    si falta un dato se dice que falta, nunca se rellena."""
    pasos = [("Qué miro", que), ("Por qué pasa o falla", por_que),
             ("Qué puede tumbarlo", riesgo), ("Qué comprobar", comprobar)]
    items = "".join(f"<li><b>{t}:</b> {c}</li>" for t, c in pasos if c)
    return f"<div class='ia'><p><b>🧠 Explicación IA, en llano</b></p><ol>{items}</ol></div>"


def _cuenta_atras(iso, ahora):
    """«empieza en 3,2 h» / «ya empezó» en servidor; JS lo refresca."""
    dt = _dt(iso)
    if dt is None:
        return ""
    horas = (dt.astimezone(CANARY) - ahora).total_seconds() / 3600
    if horas <= 0:
        texto = "⌛ ya empezó: caducada, no apostar"
    elif horas < 1:
        texto = f"empieza en {max(1, round(horas * 60))} min"
    else:
        texto = f"empieza en {horas:.1f} h".replace(".", ",")
    return (f"<span class='cuenta' data-start='{html.escape(str(iso))}'>"
            f"{texto}</span>")


def _leyenda_estados():
    """Alerta vs observación vs sin valor, en lenguaje llano y corto."""
    return """<div class="leyenda" aria-label="Qué significa cada estado">
<div><b>🔔 ALERTA</b> — pasa las <b>dos comprobaciones</b> (valor frente a
la cuota y confirmación independiente). Es lo único que se presenta
como pick bueno.</div>
<div><b>👀 OBSERVACIÓN</b> («cerca») — pinta bien, pero <b>falla algo</b>:
lesión, minutos inestables o las comprobaciones no coinciden. Para
estudiar; <b>no apostar como si fuera alerta</b>.</div>
<div><b>⚪ SIN VALOR</b> — la cuota de Winamax <b>no compensa</b> el riesgo
estimado. Se descarta y ni siquiera sale en Picks.</div></div>"""


def _ver_mas(tarjetas, visibles, etiqueta="Ver más"):
    """Primeras `visibles` tarjetas a la vista; el resto tras «Ver más»."""
    if len(tarjetas) <= visibles:
        return "".join(tarjetas)
    resto = tarjetas[visibles:]
    return ("".join(tarjetas[:visibles])
            + f"<details class='vermas'><summary>{etiqueta} ({len(resto)})</summary>"
            + "".join(resto) + "</details>")


def _botones_respaldo_copiar(respaldo_html, texto_copiar, etiqueta_copiar):
    """Acciones directas de un toque: ver respaldo / copiar."""
    out = "<div class='acciones'>"
    if respaldo_html:
        out += ("<button type='button' class='accion' data-respaldo "
                "aria-expanded='false'>👀 Ver respaldo</button>")
    if texto_copiar:
        out += (f"<button type='button' class='accion copiar' "
                f"data-copy=\"{html.escape(texto_copiar, quote=True)}\">"
                f"📋 {etiqueta_copiar}</button>")
    out += "</div>"
    if respaldo_html:
        out += f"<div class='respaldo' hidden>{respaldo_html}</div>"
    return out


def _picks_estudio():
    """Mejores picks del estudio más reciente, agrupados por partido."""
    estudios = sorted((ROOT / "estudios").glob("*.md"))
    if not estudios:
        return "", {}
    texto = estudios[-1].read_text(encoding="utf-8")
    titulo = texto.splitlines()[0].lstrip("# ").strip() if texto else ""
    grupos = {}
    en_mejores = False
    for linea in texto.splitlines():
        if linea.startswith("## Mejores picks"):
            en_mejores = True
            continue
        if en_mejores and linea.startswith("## "):
            break
        if en_mejores and linea.startswith("- "):
            partes = [p.strip() for p in linea[2:].split(" · ")]
            if len(partes) >= 4:
                grupos.setdefault(partes[1], []).append(linea[2:])
    return titulo, grupos


def _pick_ya_jugado(jugador, mercado, alertas):
    """True si el pick del estudio ya consta cerrado/caducado.

    El estudio es una foto: al regenerar la página a la mañana
    siguiente, sus alertas de la madrugada ya se jugaron y no pueden
    seguir saliendo como «ALERTA» apostable en Picks (2026-12-18:
    Embiid/Flemings/Daniels). Se casa contra el registro de alertas
    por jugador + selección; sin casar, no se marca nada.
    """
    for a in alertas or []:
        if (a.get("player") == jugador
                and a.get("outcome") == mercado
                and a.get("vigencia") != "vigente"):
            return True
    return False


def _tarjeta_alerta(a, cerrada=False, ahora=None):
    ahora = ahora or datetime.now(timezone.utc).astimezone(CANARY)
    estado = a.get("estado", "")
    badge = {"ganada": "✅ Ganada", "perdida": "❌ Perdida"}.get(
        estado, "🔔 ALERTA vigente · pasa la doble confirmación")
    cuota_txt = str(a.get('odds', '')).replace('.', ',')
    if cerrada:
        respaldo = _explicacion_ia(
            f"{html.escape(a.get('outcome',''))} @{cuota_txt} en Winamax ES.",
            "Ya está cerrada: sirve para auditar, no para decidir.",
            "Nada: el partido ya se jugó.",
            html.escape(a.get("result_detail") or "Sin detalle de resultado en la foto."))
    else:
        respaldo = _explicacion_ia(
            f"{html.escape(a.get('outcome',''))} @{cuota_txt} en Winamax ES"
            + (f". {html.escape(a['hit_rate'])}" if a.get("hit_rate") else
               ". La foto no trae frecuencia 5/10/20 de este pick."),
            html.escape(a.get("reason") or
                        "Pasa las dos comprobaciones, no solo una."),
            "Que la cuota haya bajado, cambien minutos/rol o haya una "
            "baja de última hora: la foto no ve eso en directo.",
            "En Winamax ES, que la línea y la cuota siguen iguales y "
            "que el partido no ha empezado. Si la cuota bajó, ya no "
            "es este pick tal cual.")
    cuota = str(a.get('odds', '')).replace('.', ',')
    copiar = (f"🔔 ALERTA · {a.get('player') or a.get('outcome','')} · "
              f"{a.get('outcome','')} @{cuota} en {a.get('bookmaker','')} · "
              f"{a.get('event','')} · {_hora(a.get('start_time'))} · "
              f"comprobar cuota en Winamax")
    return f"""<article data-start="{html.escape(a.get('start_time',''))}" data-vigente="{1 if estado not in ('ganada','perdida') else 0}" class="card {'ok' if estado=='ganada' else 'bad' if estado=='perdida' else 'alert'}">
<div class="row"><strong class="grande">{html.escape(a.get('player') or a.get('outcome',''))}</strong>
<span class="odds">@{cuota}</span></div>
<div>{html.escape(a.get('outcome',''))} · {html.escape(a.get('bookmaker',''))}</div>
<div class="muted">{html.escape(a.get('event',''))} · {_hora(a.get('start_time'))} · {_cuenta_atras(a.get('start_time'), ahora)}</div>
<div class="badge">{badge} · confianza {html.escape(a.get('confidence',''))}</div>
{_botones_respaldo_copiar(respaldo, copiar, 'Copiar alerta')}</article>"""


def _num(v):
    return str(v).replace(".", ",") if v is not None else "—"


def _pct(v):
    return f"{v * 100:.1f}%".replace(".", ",") if isinstance(v, (int, float)) else "—"


def _cuota_mymatch_txt(cand):
    """Cuota estimada Winamax y aviso de valor, en llano.

    Estimada = cuota justa x0,97 por pata, calibrado con foto real
    2026-12-16 (justa ~1,52 pagaba 1,39 con 3 patas). No es la cuota
    real: se comprueba en Winamax. Pasar de 1,50 no es valor."""
    minima = cand.get("min_fair_odds")
    estimada = cand.get("estimated_winamax_odds")
    if not isinstance(minima, (int, float)) or not isinstance(
            estimada, (int, float)):
        return ("⚠️ Foto vieja sin cuota estimada: no vale tal cual, "
                "espera a la próxima foto.")
    rango = cand.get("estimated_odds_range") or [None, None]
    return (f"🎯 Cuota real <b>estimada</b> en Winamax: "
            f"<b>~{_num(estimada)}</b> (rango {_num(rango[0])}-"
            f"{_num(rango[1])}; estimación tras el recorte observado, "
            f"comprobar la real). ⚠️ Pasar de 1,50 <b>no es valor</b>: "
            f"solo hay valor si paga <b>{_num(minima)} o más</b> "
            f"(cuota mínima justa).")


def _tarjeta_mymatch(cand):
    patas, lineas_copiar = [], []
    for leg in cand.get("legs", []):
        ult = "-".join(str(v) for v in leg.get("last_values", []))
        patas.append(
            f"<div class='pata'><div class='row'><strong>{html.escape(leg['player'])}"
            f" ({html.escape(leg['team'])})</strong>"
            f"<span class='odds'>{_pct(leg.get('prob'))}</span></div>"
            f"<div><b>{html.escape(leg.get('winamax_line_label') or leg.get('label_es', ''))}</b>"
            f" <span class='muted'>({html.escape(leg.get('label_es', ''))}; "
            f"escalón Winamax exacto a buscar)</span></div>"
            f"<div class='muted'>Lo hizo en {leg['freq20']['hits']} de "
            f"{leg['freq20']['sample']} últimos partidos · "
            f"{leg['freq10']['hits']} de {leg['freq10']['sample']} en los "
            f"últimos 10 · {_num((leg.get('minutes') or {}).get('last10'))} "
            f"min de media · {html.escape(str(leg.get('injury_status', '')))}"
            f"<br>Últimos 10 valores: {ult}</div></div>")
        lineas_copiar.append(
            f"- {leg['player']} ({leg['team']}): "
            f"{leg.get('winamax_line_label') or leg.get('label_es','')}")
    avisos = "".join(f"<p class='muted'>Aviso: {html.escape(w)}</p>"
                     for w in cand.get("warnings", []))
    rango = cand.get("joint_range") or [None, None]
    minima = cand.get("min_fair_odds")
    estimada = cand.get("estimated_winamax_odds")
    debe_pagar = (f"~{_num(estimada)} est."
                  if isinstance(estimada, (int, float)) else "—")
    respaldo = (_explicacion_ia(
        f"{len(cand.get('legs', []))} patas fáciles del mismo partido, "
        f"solo escalones reales Winamax; entran todas con probabilidad "
        f"prudente {_pct(cand.get('joint_probability'))} "
        f"(rango {_pct(rango[0])}–{_pct(rango[1])}).",
        "Es estilo MyMatch, no alerta de valor: se añaden patas para "
        "apuntar a cuota estimada >1,50, pero pasar de 1,50 no es "
        f"valor; solo lo sería si Winamax paga { _num(minima)} o más "
        "(cuota mínima justa).",
        f"La pata más débil es {html.escape((cand.get('weakest_leg') or {}).get('player', ''))} "
        f"{html.escape((cand.get('weakest_leg') or {}).get('label_es', ''))} "
        f"({_pct((cand.get('weakest_leg') or {}).get('prob'))}); ritmo, "
        "paliza, faltas o minutos pueden tumbar varias patas a la vez.",
        "Montarla en Winamax con estas líneas exactas y mirar la cuota "
        "real: la estimada lleva recorte x0,97 por pata (calibrado con "
        "foto real: justa ~1,52 pagaba 1,39 con 3 patas). Si solo ofrece "
        "un escalón más alto o falta una pata, ya no vale tal cual.")
        + avisos)
    copiar = (f"MyMatch · {cand.get('event','')} · {_hora(cand.get('start_time'))}\n"
              + "\n".join(lineas_copiar)
              + f"\nCuota estimada Winamax {debe_pagar} "
                f"(cuota mínima justa {_num(minima)}; >1,50 no es "
                f"valor si no alcanza la justa; comprobar la real)")
    return (f"<article data-start=\"{html.escape(cand.get('start_time', ''))}\" "
            f"data-vigente=\"1\" class='card alert'>"
            f"<div class='row'><strong class='grande'>{html.escape(cand.get('event', ''))}</strong>"
            f"<span class='odds'>{debe_pagar}</span></div>"
            f"<div class='muted'>{_hora(cand.get('start_time'))} · "
            f"{len(cand.get('legs', []))} patas · entran todas: "
            f"{_pct(cand.get('joint_probability'))} prudente · el número "
            f"grande es la cuota estimada en Winamax, no la real</div>"
            f"<div class='badge'>{_cuota_mymatch_txt(cand)}</div>"
            "<div class='badge'>✅ Combinable según reglas prudentes: "
            "solo puntos/rebotes/asistencias, un jugador por pata; "
            "sin puntos+rebotes+asistencias ni triples.</div>"
            + "".join(patas)
            + _botones_respaldo_copiar(respaldo, copiar, 'Copiar combinada')
            + "</article>")


def _tarjeta_cross(cand):
    patas, copiar_lineas = [], []
    for leg in cand.get("legs", []):
        patas.append(
            f"<div class='pata'><div class='row'><strong>{html.escape(leg['player'])}"
            f" ({html.escape(leg['team'])})</strong><span class='odds'>{_pct(leg.get('prob'))}</span></div>"
            f"<div class='muted'>{html.escape(leg.get('event',''))} · {_hora(leg.get('start_time'))}</div>"
            f"<div><b>{html.escape(leg.get('winamax_line_label',''))}</b></div>"
            f"<div class='muted'>Racha: {leg['freq5']['hits']}/{leg['freq5']['sample']} (5) · "
            f"{leg['freq10']['hits']}/{leg['freq10']['sample']} (10) · "
            f"{leg['freq20']['hits']}/{leg['freq20']['sample']} (20) · "
            f"últimos 10: {'-'.join(str(v) for v in leg.get('last_values',[]))}</div></div>")
        copiar_lineas.append(f"- {leg.get('event','')}: {leg['player']} {leg.get('winamax_line_label','')}")
    ev = cand.get("ev_at_estimated_odds")
    ev_txt = f"{ev*100:+.1f}%".replace(".", ",") if isinstance(ev,(int,float)) else "—"
    respaldo = (_explicacion_ia(
        f"4 patas de partidos distintos; entran todas {_pct(cand.get('joint_probability'))} "
        f"(rango {_pct((cand.get('joint_range') or [None,None])[0])}–"
        f"{_pct((cand.get('joint_range') or [None,None])[1])}).",
        f"Cuota estimada ~{_num(cand.get('estimated_winamax_odds'))} frente a "
        f"mínima justa {_num(cand.get('min_fair_odds'))}: EV a la estimada "
        f"{ev_txt}. Cuota alta no es valor si la real no alcanza la justa.",
        f"La pata débil es {html.escape((cand.get('weakest_leg') or {}).get('player',''))}; "
        "una sola pata floja tumba la combinada y el margen se multiplica.",
        "Comprobar en Winamax las 4 líneas exactas y la cuota real antes "
        "de decidir; revisar parte y titulares de los 4 partidos.")
        + "".join(f"<p class='muted'>Aviso: {html.escape(w)}</p>" for w in cand.get("warnings",[])))
    copiar = ("Combinada entre partidos\n" + "\n".join(copiar_lineas)
              + f"\nCuota estimada ~{_num(cand.get('estimated_winamax_odds'))} "
                f"(justa {_num(cand.get('min_fair_odds'))}; comprobar real)")
    return (f"<article data-start=\"{html.escape(cand.get('start_time',''))}\" data-vigente=\"1\" class='card'>"
            f"<div class='row'><strong class='grande'>Combinada entre partidos · 4 patas</strong>"
            f"<span class='odds'>~{_num(cand.get('estimated_winamax_odds'))} est.</span></div>"
            f"<div class='muted'>Entran todas: {_pct(cand.get('joint_probability'))} honesto · "
            f"EV a la estimada {ev_txt} · cuota alta no es valor</div>"
            + "".join(patas)
            + _botones_respaldo_copiar(respaldo, copiar, 'Copiar combinada')
            + "</article>")


def _radar_winamax(datos):
    """Líneas fuertes que el feed no ve: cuota a comprobar en Winamax."""
    items = datos.get("check_in_winamax", []) if datos else []
    if not items:
        return ""
    filas = []
    for r in items:
        filas.append(
            f"<article class='card'><div class='row'>"
            f"<strong>{html.escape(r['player'])} ({html.escape(r.get('team',''))})</strong>"
            f"<span class='odds'>objetivo ≥{_num(r.get('odds_for_5pct_ev'))}</span></div>"
            f"<div><b>{html.escape(r.get('winamax_line_label',''))}</b> · "
            f"{r['freq20']['hits']}/{r['freq20']['sample']} en 20 · "
            f"{r['freq10']['hits']}/{r['freq10']['sample']} en 10 · "
            f"media 20: {_num(r.get('mean20'))}</div>"
            f"<div class='muted'>{html.escape(r.get('event',''))} · "
            f"{_hora(r.get('start_time'))}</div>"
            f"<div class='muted'>Probabilidad conservadora "
            f"{_pct(r.get('governing_probability') or r.get('prob'))} · "
            f"cuota mínima justa {_num(r.get('fair_min_odds'))}. "
            f"Si Winamax paga menos que la justa, no hay valor aunque "
            f"entre casi siempre.</div>"
            + (f"<div class='muted'>Mercado de referencia (milestone, "
               f"{r['market_reference'].get('books')} casas): mediana "
               f"@{_num(r['market_reference'].get('median_odds'))}, "
               f"justa ~{_pct(r['market_reference'].get('fair_probability'))}. "
               f"La frecuencia sola sobreestima; manda la menor.</div>"
               if r.get('market_reference') else "")
            + "</article>")
    return ("<h3>👀 Comprobar en Winamax · líneas que el feed no ve</h3>"
            "<p class='llano'>Radar de los <b>5 mercados NBA</b> "
            "(puntos, rebotes, asistencias, triples y "
            "puntos+rebotes+asistencias): el feed gratuito solo trae "
            "rebotes y triples de Winamax; puntos, asistencias y "
            "puntos+rebotes+asistencias existen en la app "
            "como líneas bajas pero el escaneo no las ve. Estas rachas "
            "son fuertes: <b>mira la cuota real</b> y solo hay valor si "
            "paga la cuota objetivo o más. No son alertas.</p>"
            + _ver_mas(filas, 4, "Ver más líneas a comprobar"))


def _explorador_rachas(datos):
    rachas = datos.get("streaks", []) if datos else []
    if not rachas:
        return "<p class='muted'>Rachas pendientes de generar.</p>"
    filas = []
    for r in rachas[:40]:
        barras = ""
        for w in (5, 10, 20):
            f = r[f"freq{w}"]; pct = round((f.get("pct") or 0) * 100)
            barras += (f"<div class='muted'>Últimos {w}: <b>{f['hits']}/{f['sample']} = {pct}%</b></div>"
                       f"<div class='barra' role='progressbar' aria-label='Últimos {w}: {f['hits']} de {f['sample']}' "
                       f"aria-valuenow='{pct}' aria-valuemin='0' aria-valuemax='100'>"
                       f"<div style='width:{pct}%'></div></div>")
        filas.append(
            f"<article class='card racha' data-mercado=\"{html.escape(r.get('stat_label',''))}\" "
            f"data-f5=\"{r['freq5'].get('pct') or 0}\" data-f10=\"{r['freq10'].get('pct') or 0}\" "
            f"data-f20=\"{r['freq20'].get('pct') or 0}\">"
            f"<div class='row'><strong>{html.escape(r['player'])} ({html.escape(r['team'])})</strong>"
            f"<span class='odds'>{r['freq10']['hits']}/{r['freq10']['sample']}</span></div>"
            f"<div><b>{html.escape(r.get('winamax_line_label',''))}</b> · media 20: {_num(r.get('mean20'))}</div>"
            f"<div class='muted'>{html.escape(r.get('event',''))} · {_hora(r.get('start_time'))}</div>"
            + barras
            + f"<div class='muted'>Últimos 10 valores: {'-'.join(str(v) for v in r.get('last_values',[]))}</div>"
            + (f"<div class='muted'>Cuota mínima justa {_num(r.get('fair_min_odds'))} · "
               f"objetivo (+5% EV) ≥{_num(r.get('odds_for_5pct_ev'))} en Winamax</div>"
               if r.get('fair_min_odds') else "")
            + "</article>")
    return ("<h3>🔥 Rachas de jugador · 5 / 10 / 20</h3>"
            "<p class='llano'>Ejemplo: <b>9/10 = 90%</b> en los últimos 10; contrasta siempre con los 20. "
            "Toca un botón para ordenar por esa ventana.</p>"
            "<div class='row' role='group' aria-label='Ventana de racha'>"
            "<button type='button' class='racha-btn' data-w='5' aria-pressed='false'>Últimos 5</button>"
            "<button type='button' class='racha-btn' data-w='10' aria-pressed='true'>Últimos 10</button>"
            "<button type='button' class='racha-btn' data-w='20' aria-pressed='false'>Últimos 20</button></div>"
            "<label for='racha-mercado'>Mercado</label> <select id='racha-mercado'><option value=''>Todos</option>"
            "<option>puntos</option><option>rebotes</option><option>asistencias</option></select>"
            "<div id='rachas-lista'>" + _ver_mas(filas, 8, "Ver más rachas") + "</div>"
            "<script>document.querySelectorAll('.racha-btn').forEach(b=>b.onclick=()=>{"
            "document.querySelectorAll('.racha-btn').forEach(x=>x.setAttribute('aria-pressed',x===b));"
            "const w=b.dataset.w,lista=document.getElementById('rachas-lista');"
            "[...lista.querySelectorAll('.racha')].sort((a,c)=>c.dataset['f'+w]-a.dataset['f'+w])"
            ".forEach(x=>lista.appendChild(x));});"
            "document.getElementById('racha-mercado').onchange=e=>{"
            "document.querySelectorAll('.racha').forEach(x=>x.style.display="
            "!e.target.value||x.dataset.mercado===e.target.value?'':'none');};</script>")


def _seccion_mymatch(datos, ahora=None):
    ahora = ahora or datetime.now(timezone.utc).astimezone(CANARY)
    """Combinadas MyMatch desde data/mymatch.json (foto, caducidad viva).

    Solo la candidata top visible; el resto plegado tras «Ver más»."""
    if not datos:
        return ("<p class='muted'>Foto MyMatch pendiente de generar "
                "(ESPN, sin gasto OddsPapi).</p>")
    out = [_frescura("MyMatch", datos.get("generated_at"), ahora),
           "<p class='llano'>4-5 patas fáciles del <b>mismo partido</b>, "
           "añadiendo pata si hace falta para apuntar a cuota "
           "<b>estimada &gt;1,50</b> en Winamax (3 patas seguras se "
           "quedaban en ~1,39). La estimada lleva el recorte "
           "observado; comprueba la real. <b>Pasar de 1,50 no es "
           "valor</b> si no alcanza la cuota mínima justa.</p>",
           "<details class='vermas'><summary>Reglas MyMatch y escalones Winamax</summary>"
           "<p class='llano'>✅ <b>Solo combinaciones montables:</b> "
           "puntos, rebotes o asistencias simples, <b>una pata por "
           "jugador</b>. Fuera <b>puntos+rebotes+asistencias</b> "
           "(no se combina con puntos/rebotes de otros) y fuera "
           "triples en MyMatch.</p>"
           "<p class='llano'>🎯 <b>Escalones exactos Winamax:</b> "
           "puntos <b>4,5/9,5/14,5/19,5/24,5</b> (de 5 en 5); "
           "rebotes y asistencias <b>2,5/4,5/6,5/9,5/12,5/14,5</b>. "
           "No existen líneas intermedias tipo 12,5 o 16,5 puntos "
           "en MyMatch: ya no se proponen.</p></details>",
           f"<p class='muted'>{datos.get('games_considered', 0)} partidos "
           f"de hoy y esta madrugada mirados.</p>",
           "<details class='vermas'><summary>Cómo se calcula (detalle)</summary>"
           f"<p class='muted'>{html.escape(datos.get('method_note', ''))}</p>"
           f"<p class='muted'>{html.escape(datos.get('risk_note', ''))}</p></details>"]
    tarjetas = [_tarjeta_mymatch(c) for c in datos.get("candidates", [])]
    if tarjetas:
        out.append(_ver_mas(tarjetas, 1, "Ver más combinadas"))
    else:
        out.append("<p class='muted'>Ningún partido dio patas al nivel "
                   "exigido; no se fuerza ninguna combinada.</p>")
    cross = [_tarjeta_cross(c) for c in datos.get("cross_game_candidates", [])]
    if cross:
        out.append("<h3>🎲 Combinadas entre partidos · cuota alta</h3>"
                   "<p class='llano'>4 patas de partidos distintos, líneas bajas. "
                   "Cuota estimada alta, conjunta honesta baja: <b>no es valor</b> "
                   "si Winamax no paga la cuota mínima justa.</p>")
        out.append(_ver_mas(cross, 1, "Ver más combinadas entre partidos"))
    out.append(_radar_winamax(datos))
    out.append(_explorador_rachas(datos))
    sin = datos.get("games_without_candidate", [])
    if sin:
        out.append(f"<details class='vermas'><summary>Sin candidata ({len(sin)})</summary>"
                   + "".join(f"<p class='muted'>{html.escape(g.get('event', ''))} — "
                             f"{html.escape(g.get('reason', ''))}</p>" for g in sin)
                   + "</details>")
    return "".join(out)


def _secciones_foto(foto):
    """HTML de Señales, NBA, Partidos y Consultorio desde pagina-foto.json.

    Todo plegado o con top visible + «Ver más»: ninguna pantalla larga."""
    if not foto:
        vacio = "<p class='muted'>Foto pendiente de refrescar desde el panel.</p>"
        return vacio, vacio, vacio, vacio

    def grupo(titulo, tarjetas, visibles=3):
        return (f"<details class='grupo'><summary>{titulo} "
                f"<span class='muted'>({len(tarjetas)})</span></summary>"
                + _ver_mas(tarjetas, visibles) + "</details>")

    jugadores = []
    for s in foto.get("player_signals", []):
        ult = " · ".join(str(v) for v in s.get("last", []))
        jugadores.append(
            f"<article class='card'><div class='row'><strong>{html.escape(s['player'])}</strong>"
            f"<span class='odds'>{s['hits']}/{s['sample']} · {_num(s['pct'])}%</span></div>"
            f"<div>{html.escape(s['direction'])} {_num(s['line'])} {html.escape(s['stat'])} · {html.escape(s['team'])}</div>"
            f"<div class='muted'>Próximo partido: {html.escape(s.get('next',''))} (Canarias) · últimos 10 valores: {ult}</div></article>")
    equipos = []
    for s in foto.get("team_signals", []):
        equipos.append(
            f"<article class='card'><div class='row'><strong>{html.escape(s['team'])}</strong>"
            f"<span class='odds'>{s['hits']}/{s['sample']} · {_num(s['pct'])}%</span></div>"
            f"<div>{html.escape(s['metric'])}</div>"
            f"<div class='muted'>{html.escape(s.get('detail',''))} · Próximo: {html.escape(s.get('next',''))} (Canarias)</div></article>")
    lesiones = []
    for s in foto.get("injuries", []):
        lesiones.append(
            f"<article class='card'><div class='row'><strong>{html.escape(s['team'])}</strong>"
            f"<span class='odds'>{s['out']} fuera · {s['doubt']} duda</span></div>"
            f"<div class='muted'>Faltan ≈{_num(s.get('missing_points'))} pts y ≈{_num(s.get('missing_minutes'))} min · {html.escape(s.get('players',''))}</div>"
            f"<div class='muted'>Próximo: {html.escape(s.get('next',''))} (Canarias)</div></article>")
    sen = ("<p class='llano'>Rachas y tendencias para <b>mirar</b>, no "
           "picks: una señal sola <b>nunca es alerta</b>. Alerta solo con "
           "doble confirmación y cuota de Winamax.</p>"
           f"<p class='muted'>{html.escape(foto.get('signals_note',''))}</p>"
           + grupo("🔥 Jugadores en racha extrema", jugadores)
           + grupo("📈 Tendencias de equipo", equipos)
           + grupo("🩹 Lesiones NBA que pesan", lesiones))

    filas_nba = []
    for i, p in enumerate(foto.get("players", [])):
        pra = round(p["points"] + p["rebounds"] + p["assists"], 1)
        filas_nba.append(
            f"<article class='card'><div class='row'><strong>{i+1}. {html.escape(p['name'])}</strong>"
            f"<span class='odds'>{_num(p['points'])} pts</span></div>"
            f"<div class='muted'>{html.escape(p['team'])} · {_num(p['rebounds'])} rebotes · {_num(p['assists'])} asistencias · "
            f"{_num(p['threes'])} triples · puntos+rebotes+asistencias {_num(pra)} · {_num(p['minutes'])} min</div></article>")
    nba = ("<p class='muted'>Medias de temporada ESPN, ordenados por "
           "puntos. Ficha completa con 1 contra 1 y frecuencias de los "
           "últimos 5/10/20 partidos en el panel de Muse.</p>"
           + _ver_mas(filas_nba, 5, "Ver más jugadores"))

    filas_par = []
    for g in foto.get("games", []):
        filas_par.append(
            f"<article class='card'><div class='row'><strong>{html.escape(g['match'])}</strong>"
            f"<span class='odds'>{html.escape(g['starts'])}</span></div>"
            f"<div class='muted'>{html.escape(g['league'])} · hora canaria</div></article>")
    par = (f"<p class='muted'>{html.escape(foto.get('games_note',''))}</p>"
           + _ver_mas(filas_par, 4, "Ver más partidos"))

    consult = [f"<article class='card'><strong>{html.escape(c['q'])}</strong>"
               f"<p class='muted'>{html.escape(c['a'])}</p></article>"
               for c in foto.get("consult", [])]
    preguntas = [f"<article class='card'><strong>{html.escape(c['q'])}</strong>"
                 f"<p class='muted'>{html.escape(c['a'])}</p></article>"
                 for c in foto.get("questions", [])]
    con = (f"<p class='muted'>{html.escape(foto.get('consult_note',''))}</p>"
           + grupo("🧮 Consultorio estadístico", consult, visibles=2)
           + grupo("❓ Preguntar", preguntas, visibles=2))
    return sen, nba, par, con


def _seccion_fuentes(datos, ahora, dunk=None):
    dunk_html = ""
    if dunk:
        equipos = sorted(dunk.get("team_stats") or [],
                         key=lambda t: -(t.get("pace") or 0))[:5]
        ritmo = " · ".join(
            f"{html.escape(str(t.get('abbrev','')))} {t.get('pace')}"
            for t in equipos)
        dunk_html = (
            "<article class='card'><strong>DunkAPI NBA (sombra)</strong>"
            f"<p>{len(dunk.get('injuries') or [])} lesiones · "
            f"{len(dunk.get('starting_lineups') or [])} partidos con "
            f"quinteto esperado/confirmado · "
            f"{len(dunk.get('team_stats') or [])} equipos con ritmo y "
            "eficiencia. No crea alertas.</p>"
            f"<p class='muted'>Ritmo más alto: {ritmo} · créditos "
            f"quedan {dunk.get('credits_remaining')} de 500/mes.</p>"
            "</article>")
    # Contexto gratuito en sombra: qué aporta cada fuente, sin picks.
    if not datos:
        return dunk_html or ("<p class='muted'>Foto de fuentes gratuitas "
                             "pendiente (python3 main.py --fuentes-gratis).</p>")
    cov = datos.get("coverage") or {}
    out = [_frescura("fuentes gratuitas", datos.get("generated_at"), ahora),
           "<p class='llano'>Contexto para estudiar mejor. <b>No crea "
           "alertas</b> ni cambia la regla: Winamax ES es la única cuota "
           "apostable y la alerta exige doble confirmación.</p>",
           f"<p class='muted'>{cov.get('football_matches', 0)} partidos de "
           f"fútbol y {cov.get('nba_matches', 0)} NBA con contexto · "
           f"clima en {cov.get('football_weather', 0)} · alineaciones "
           f"publicadas {cov.get('football_lineups_published', 0)} · "
           f"fatiga NBA {cov.get('nba_travel_context', 0)} · defensa por "
           f"posición {cov.get('nba_defense_context', 0)}.</p>"]
    tarjetas = []
    for fuente in datos.get("sources") or []:
        tarjetas.append(
            f"<article class='card'><strong>{html.escape(fuente.get('name',''))}</strong>"
            f"<p>{html.escape(fuente.get('contribution',''))}</p>"
            f"<p class='muted'>Coste: {html.escape(fuente.get('cost',''))} · "
            f"{html.escape(fuente.get('limit',''))} · Fiabilidad: "
            f"{html.escape(fuente.get('reliability',''))}</p>"
            + (f"<p class='muted'>{html.escape(fuente['attribution'])}</p>"
               if fuente.get("attribution") else "")
            + "</article>")
    if dunk_html:
        out.append(dunk_html)
    out.append(_ver_mas(tarjetas, 3, "Ver más fuentes"))
    pitch = datos.get("pitchapi") or {}
    tarjetas_pitch = []
    for m in (pitch.get("matches") or [])[:12]:
        detalle = []
        lin = m.get("lineups") or {}
        if lin.get("any_published"):
            detalle.append("alineación confirmada" if lin.get("any_confirmed") else "alineación prevista")
        xg = m.get("recent_xg") or {}
        for lado in ("home", "away"):
            row = xg.get(lado)
            if row:
                detalle.append(f"{row.get('team')} xG {str(row.get('xg_for_per_match')).replace('.', ',')}/partido")
        tarjetas_pitch.append(
            f"<article class='card'><strong>{html.escape(m.get('event',''))}</strong>"
            f"<div class='muted'>PitchAPI · {html.escape(m.get('competition',''))} · "
            f"{_hora(m.get('start_utc'))} · {html.escape(' · '.join(detalle) or 'sin alineación aún')}</div></article>")
    if tarjetas_pitch:
        out.append(_ver_mas(tarjetas_pitch, 3, "Ver más partidos PitchAPI"))
    partidos = []
    for m in datos.get("matches") or []:
        detalle = []
        if m.get("venue"):
            detalle.append(str(m["venue"]))
        clima = m.get("weather") or {}
        if clima:
            detalle.append(
                f"clima {_num(clima.get('temperature_c'))} °C · lluvia "
                f"{_num(clima.get('precipitation_probability_pct'))}% · "
                f"viento {_num(clima.get('wind_kmh'))} km/h")
        if m.get("lineups_published"):
            detalle.append("alineación publicada")
        if m.get("injuries"):
            detalle.append(f"{len(m['injuries'])} lesiones listadas")
        if any((m.get("travel_fatigue") or {}).values()):
            detalle.append("fatiga/viaje disponible")
        partidos.append(
            f"<article class='card'><strong>{html.escape(m.get('event',''))}</strong>"
            f"<div class='muted'>{html.escape(m.get('competition',''))} · "
            f"{_hora(m.get('start_utc'))} · "
            f"{html.escape(' · '.join(detalle))}</div></article>")
    if partidos:
        out.append("<details class='grupo'><summary>Contexto por partido "
                   f"<span class='muted'>({len(partidos)})</span></summary>"
                   + _ver_mas(partidos, 4) + "</details>")
    return "".join(out)


def _seccion_departamentos():
    """Departamentos (auditoría 2026-12-18) en llano, sin datos personales.

    Resumen estático de docs/departamentos.md: quién vigila qué, con
    los dos departamentos nuevos y las mejoras en sombra de hoy.
    Valor no demostrado: ninguna sección de esta página lo presenta
    como probado."""
    deptos = [
        ("1 · Matemáticas y probabilidad",
         "EV conservador y doble confirmación; ninguna alerta es humo."),
        ("2 · Datos y fuentes",
         "Cada dato con fuente, hora y nivel; lo viejo o sin casar se declara."),
        ("3 · Calidad, erratas y UX",
         "Se entiende de un vistazo, sin duplicados ni caducadas como vigentes."),
        ("4 · Económico y costes",
         "Coste cero sin OK; stakes solo con evidencia, nunca por una racha."),
        ("5 · Riesgo y cumplimiento",
         "Solo alertas, casas con licencia en España, +18 y privacidad."),
        ("6 · Producto y panel",
         "Una app clara: alerta, observación, radar y MyMatch nunca mezclados."),
        ("7 · Operaciones y escaneos",
         "Escaneos, cierre de resultados y paridad entre superficies."),
        ("8 · Detección y cobertura (nuevo)",
         "Dueño de lo que no se vio: embudo y matriz competición × mercado, "
         "también a cero. El radar de 5 mercados NBA vive aquí."),
        ("9 · Calibración, CLV y registro (nuevo)",
         "Mide si lo dicho se cumple: calibración por mercado y lado, "
         "CLV honesto y registro sin duplicados."),
    ]
    tarjetas = [
        f"<article class='card'><strong>{html.escape(nombre)}</strong>"
        f"<p>{html.escape(mision)}</p></article>"
        for nombre, mision in deptos]
    return (
        "<p class='llano'>Trabajamos como una empresa pequeña de "
        "<b>9 departamentos</b> (auditoría 2026-12-18). Ninguno coloca "
        "apuestas ni gasta dinero, y el <b>valor sigue sin estar "
        "demostrado</b>: una racha o una frecuencia alta no es ventaja "
        "probada.</p>"
        "<p class='llano'>Hoy, en sombra y a coste cero: "
        "<b>confirmación externa</b> con el consenso PropLine ya "
        "rastreado (confirma / no confirma / contradice, sin cambiar "
        "ningún estado), <b>auditoría de calibración</b> que declara "
        "también los mercados a cero y <b>fuentes nuevas en sombra</b> "
        "que no crean alertas hasta pasar la puerta de promoción.</p>"
        + _ver_mas(tarjetas, 3, "Ver los 9 departamentos"))


def generar(destino=None):
    foto_datos = _load("pagina-foto.json")
    ahora = datetime.now(timezone.utc).astimezone(CANARY)
    senales_html, nba_html, partidos_html, consultorio_html = _secciones_foto(foto_datos)
    fuentes_datos = _load("contexto-fuentes.json")
    fuentes_html = _seccion_fuentes(fuentes_datos, ahora,
                                    _load("dunkapi-contexto.json"))
    mymatch_datos = _load("mymatch.json")
    mymatch_html = _seccion_mymatch(mymatch_datos, ahora)
    n_mymatch = len(mymatch_datos.get("candidates", []))
    alertas_datos = _load("panel-alertas.json")
    # Winamax solo en la página pública: cualquier otra casa no sale.
    alertas = [a for a in alertas_datos.get("alerts", [])
               if "winamax" in str(a.get("bookmaker", "")).lower()]
    rendimiento = _load("panel-rendimiento.json")
    vigentes = [a for a in alertas if a.get("vigencia") == "vigente"]
    cerradas = [a for a in alertas if a.get("vigencia") == "cerrada"]
    # Caducidad en servidor, no solo en JS: una vigente cuyo partido ya
    # empezó no puede encabezar la decisión aunque nadie la haya cerrado.
    vigentes_futuras = sorted(
        [a for a in vigentes
         if (_dt(a.get("start_time")) is None
             or _dt(a.get("start_time")).astimezone(CANARY) > ahora)],
        key=lambda a: a.get("start_time") or "")
    caducadas_pendientes = len(vigentes) - len(vigentes_futuras)
    mymatch_futuras = [c for c in mymatch_datos.get("candidates", [])
                       if _dt(c.get("start_time")) is None
                       or _dt(c.get("start_time")).astimezone(CANARY) > ahora]
    titulo_estudio, grupos = _picks_estudio()
    # Dentro de cada partido, la alerta primero; luego observaciones.
    for partido in grupos:
        grupos[partido].sort(key=lambda l: 0 if "🔔" in l else 1)
    n_alerta = sum("🔔" in l for items in grupos.values() for l in items)
    n_obs = sum(len(items) for items in grupos.values()) - n_alerta
    overall = rendimiento.get("alerts", {}).get("overall", {})
    foto = f"{ahora:%d/%m/%Y %H:%M} (hora canaria)"
    alertas_gen = _hora(alertas_datos.get("generated_at"))
    foto_gen = _hora(foto_datos.get("as_of"))
    frescura_alertas = _frescura("alertas", alertas_datos.get("generated_at"), ahora)
    frescura_foto = _frescura("señales/NBA/partidos", foto_datos.get("as_of"), ahora)
    frescura_rend = _frescura("rendimiento", rendimiento.get("generated_at"), ahora)

    def grupos_html(datos, render, abrir_primero=False, visibles=3):
        if not datos:
            return "<p class='muted'>Nada por ahora.</p>"
        out = []
        for idx, (partido, items) in enumerate(datos.items()):
            tarjetas = [render(i) for i in items]
            out.append(f"<details class='grupo'{' open' if abrir_primero and idx == 0 else ''}>"
                       f"<summary>{html.escape(partido)} "
                       f"<span class='muted'>({len(items)})</span></summary>"
                       + _ver_mas(tarjetas, visibles) + "</details>")
        return "".join(out)

    hist_grupos = {}
    for a in cerradas:
        hist_grupos.setdefault(a.get("event", ""), []).append(a)

    def pick_html(linea):
        """Tarjeta llana: quién, qué, cuota grande y estado sin jerga.

        El detalle técnico (proyección, EV, motivo) queda en el
        respaldo, traducido: EV conservador = ventaja estimada
        prudente frente a la cuota, no ganancia segura."""
        alerta = "🔔" in linea
        partes = [p.strip() for p in linea.split(" · ")]
        # Formato estudio: liga · partido · jugador · mercado @cuota ·
        # proyección · EV · estado · confianza (motivo)
        if len(partes) >= 8:
            jugador, mercado = partes[2], partes[3]
            m = re.search(r"@\s*([\d.,]+)", mercado)
            cuota = m.group(1) if m else ""
            mercado = re.sub(r"\s*@\s*[\d.,]+", "", mercado)
            datos = " · ".join(partes[4:6])
            confianza, _, motivo = partes[7].partition(" (")
            motivo = motivo.rstrip(")")
        else:  # formato desconocido: no inventar, enseñar tal cual
            jugador, mercado, cuota, datos = linea, "", "", ""
            confianza, motivo = "", ""
        ya_jugado = _pick_ya_jugado(jugador, mercado, alertas)
        if ya_jugado:
            badge = "⌛ Caducada, no apostar · ya se jugó (ver Historial)"
            porque = ("Era alerta del estudio, pero el partido ya se "
                      "jugó: queda como foto para auditar, no como "
                      "pick apostable.")
        elif alerta:
            badge = "🔔 ALERTA · pasa la doble confirmación"
            porque = ("Pasa las dos comprobaciones: hay valor frente a "
                      "la cuota de Winamax y una confirmación "
                      "independiente lo respalda.")
        else:
            badge = "👀 OBSERVACIÓN · no es alerta, no apostar como tal"
            porque = ("Pinta bien, pero falla algo y por eso NO es "
                      "alerta. Está aquí para estudiarlo, no como "
                      "recomendación.")
        respaldo = _explicacion_ia(
            f"{html.escape(jugador)} · {html.escape(mercado)} @{html.escape(cuota)} "
            f"en Winamax ES." + (f" Datos: {html.escape(datos)}." if datos else ""),
            porque + (f" Motivo de la foto: {html.escape(motivo)}." if motivo else ""),
            "Cuota que baja, minutos/rol inestables o baja de última "
            "hora; «EV conservador» es ventaja estimada prudente frente "
            "a la cuota, no es ganancia segura.",
            "Que en Winamax ES la línea y la cuota siguen iguales y el "
            "partido no ha empezado; si cambió, este pick ya no vale "
            "tal cual.")
        copiar = (f"{badge.split(' · ')[0]} · {jugador} · {mercado} "
                  f"@{cuota} en Winamax ES · comprobar cuota en Winamax")
        return (f"<article class='card "
                f"{'alert' if alerta and not ya_jugado else 'obs'}'>"
                f"<div class='row'><strong class='grande'>"
                f"{html.escape(jugador)}</strong>"
                f"<span class='odds'>@{html.escape(cuota)}</span></div>"
                f"<div>{html.escape(mercado)} · Winamax ES</div>"
                f"<div class='badge'>{badge}"
                f"{' · ' + html.escape(confianza) if confianza else ''}</div>"
                + _botones_respaldo_copiar(respaldo, copiar, 'Copiar pick')
                + "</article>")

    # Inicio: solo la alerta top visible; el resto tras «Ver más».
    if vigentes_futuras:
        inicio_alertas = _ver_mas(
            [_tarjeta_alerta(a, ahora=ahora) for a in vigentes_futuras], 1,
            "Ver más alertas")
    else:
        inicio_alertas = ("<p class='card'>Sin alertas vigentes ahora. "
                          "No se fuerza ninguna: solo salen cuando pasan "
                          "la doble confirmación. Mira Picks para ver qué "
                          "quedó en observación y por qué.</p>")

    won, lost = overall.get("won", 0), overall.get("lost", 0)
    roi = overall.get("roi_flat")
    roi_txt = f"{roi*100:+.1f}%".replace(".", ",") if isinstance(roi, (int, float)) else "—"

    edad_alertas = _edad_h(alertas_datos.get("generated_at"), ahora)
    foto_vieja = edad_alertas is None or edad_alertas > 12
    if vigentes_futuras and not foto_vieja:
        top = vigentes_futuras[0]
        veredicto = "✅ Hay decisión: revisa la alerta top"
        siguiente = ("Siguiente acción: comprueba en Winamax ES que línea "
                     "y cuota siguen iguales. Si bajó o el partido empezó, "
                     "no vale tal cual.")
        top_linea = (f"<p class='decision-top'><b>{html.escape(top.get('player') or top.get('outcome',''))}</b> · "
                     f"{html.escape(top.get('outcome',''))} "
                     f"<span class='odds'>@{str(top.get('odds','')).replace('.', ',')}</span> · "
                     f"{_hora(top.get('start_time'))} · "
                     f"{_cuenta_atras(top.get('start_time'), ahora)}</p>")
    elif vigentes_futuras:
        veredicto = "⚠️ Alerta en foto vieja: no decidir todavía"
        siguiente = ("Siguiente acción: espera al próximo escaneo o "
                     "refresca la foto; con datos viejos la cuota puede "
                     "ya no existir.")
        top_linea = ""
    else:
        veredicto = "⏸️ Sin alerta que decidir ahora"
        siguiente = ("Siguiente acción: ninguna como alerta. Lo que haya "
                     "en observación es para estudiar, no para apostar "
                     "como si fuera alerta; espera al próximo escaneo.")
        top_linea = ""
    decision_html = (
        "<div class='decision' aria-labelledby='decision-titulo'>"
        f"<h2 id='decision-titulo' tabindex='-1'>{veredicto}</h2>"
        + top_linea
        + f"<p class='llano'>{siguiente}</p>"
        + _semaforo([("Alertas", alertas_datos.get("generated_at")),
                     ("MyMatch", mymatch_datos.get("generated_at")),
                     ("Señales/NBA", foto_datos.get("as_of"))], ahora)
        + f"<p class='muted'>{len(vigentes_futuras)} alerta(s) sin empezar · "
          f"{n_obs} en observación · {len(mymatch_futuras)} MyMatch sin empezar"
          + (f" · ⌛ {caducadas_pendientes} caducada(s) sin cerrar: no apostar"
             if caducadas_pendientes else "")
          + " · Solo Winamax ES · doble confirmación o no es alerta.</p></div>")

    page = f"""<!DOCTYPE html>
<html lang="es"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="description" content="QUILLO LAB: alertas con doble confirmación, MyMatch y rachas 5/10/20, solo Winamax ES, con frescura y caducidad visibles.">
<title>QUILLO LAB — Análisis deportivo que se audita solo</title>
<style>
:root{{--bg:#0b0f0c;--card:#151b16;--text:#eef3ee;--muted:#c2d4c5;--lime:#b6f09c;--amber:#f5c86b;--red:#f08c8c;--line:#2c3a2e}}
*{{box-sizing:border-box}}
body{{margin:0;background:var(--bg);color:var(--text);font-family:system-ui,-apple-system,sans-serif;font-size:17px;line-height:1.45;padding:64px 0 84px}}
header{{position:fixed;top:0;left:0;right:0;z-index:10;background:#0e130e;border-bottom:1px solid var(--line);padding:8px 16px}}
h1{{margin:0;font-size:22px;letter-spacing:.5px;display:inline}}h1 span{{color:var(--lime)}}
.foto{{color:var(--muted);font-size:13px;margin-left:8px}}
main{{padding:10px 14px;max-width:720px;margin:auto}}
section{{display:none}}section.activa{{display:block}}
h2{{font-size:20px;margin:8px 0}}
.card{{background:var(--card);border:1px solid var(--line);border-radius:14px;padding:10px 12px;margin:8px 0}}
.card.alert{{border-color:var(--lime)}}.card.ok{{border-left:5px solid var(--lime)}}.card.bad{{border-left:5px solid var(--red)}}
.row{{display:flex;justify-content:space-between;gap:12px;align-items:baseline}}
.grande{{font-size:20px}}.odds{{color:var(--lime);font-weight:800;font-size:21px;white-space:nowrap}}
.muted{{color:var(--muted);font-size:14px}}.badge{{color:var(--amber);font-weight:700;margin-top:4px}}
.card.obs{{border-style:dashed}}
.llano{{font-size:16px;margin:6px 0}}
.frescura{{color:var(--muted);font-size:14px;margin:4px 0}}
.frescura.revisar{{color:var(--amber);font-weight:700}}
.frescura.vieja{{color:var(--red);font-weight:800}}
.leyenda{{background:var(--card);border:1px solid var(--line);border-radius:14px;padding:10px 12px;margin:10px 0;display:grid;gap:8px;font-size:15px}}
.pick{{margin:2px 0}}
.pata{{border-top:1px solid var(--line);padding:7px 0 2px;margin-top:7px}}
.grandes{{display:grid;grid-template-columns:1fr 1fr;gap:10px;margin:6px 0 4px}}
.grandes button{{min-height:56px;font-size:18px;font-weight:800;border-radius:16px;border:1px solid var(--line);background:var(--card);color:var(--text);cursor:pointer;padding:10px}}
.grandes button small{{display:block;font-size:13px;font-weight:600;color:var(--muted)}}
.grandes button:active{{border-color:var(--lime)}}
.acciones{{display:flex;gap:8px;margin-top:10px}}
.accion{{flex:1;min-height:56px;font-size:17px;font-weight:800;border-radius:12px;border:1px solid var(--lime);background:#1b261b;color:var(--lime);cursor:pointer;padding:10px}}
.accion.copiar{{background:var(--lime);color:#10200c}}
.respaldo{{border-top:1px dashed var(--line);margin-top:10px;padding-top:4px;font-size:15px}}
details.grupo,details.vermas{{margin:8px 0}}
summary{{font-weight:800;font-size:17px;padding:14px 12px;cursor:pointer;background:var(--card);border:1px solid var(--line);border-radius:12px;list-style:none}}
summary::-webkit-details-marker{{display:none}}
summary::after{{content:" ▾";color:var(--lime)}}
details[open]>summary::after{{content:" ▴"}}
details.vermas>summary{{text-align:center;color:var(--lime);min-height:56px}}
.kpis{{display:grid;grid-template-columns:repeat(3,1fr);gap:8px;margin-top:10px}}
.kpi{{background:var(--card);border:1px solid var(--line);border-radius:14px;padding:8px;text-align:center}}
.kpi b{{font-size:21px;display:block}}.kpi span{{color:var(--muted);font-size:12px}}
nav{{position:fixed;bottom:0;left:0;right:0;z-index:10;background:#10150f;border-top:1px solid var(--line);display:flex;overflow-x:auto}}
nav button{{flex:1 0 auto;min-height:64px;background:none;border:0;border-top:3px solid transparent;color:var(--muted);padding:12px 14px;font-size:16px;font-weight:700;cursor:pointer;white-space:nowrap}}
nav button.activo{{color:var(--lime);border-top-color:var(--lime)}}
button:focus-visible,summary:focus-visible{{outline:3px solid var(--amber);outline-offset:2px}}
#toast{{position:fixed;left:50%;bottom:76px;transform:translateX(-50%);background:var(--lime);color:#10200c;font-weight:800;font-size:17px;padding:12px 20px;border-radius:999px;display:none;z-index:20}}
.skip{{position:absolute;left:-9999px;top:0;background:var(--lime);color:#10200c;font-weight:800;padding:14px 18px;z-index:30;border-radius:0 0 12px 0}}
.skip:focus{{left:0}}
.decision{{background:linear-gradient(160deg,#1a2a1a,#121a12);border:2px solid var(--lime);border-radius:18px;padding:12px 14px;margin:4px 0 10px}}
.decision h2{{font-size:23px;line-height:1.2;margin:2px 0 6px}}
.decision-top{{font-size:18px;margin:4px 0}}
.semaforo{{display:flex;flex-wrap:wrap;gap:6px;margin:8px 0}}
.chip{{border:1px solid var(--line);border-radius:999px;padding:6px 10px;font-size:14px;background:#0e130e}}
.chip.verde b{{color:var(--lime)}}.chip.ambar b{{color:var(--amber)}}.chip.rojo b{{color:var(--red)}}
.ia ol{{margin:4px 0 4px 20px;padding:0;display:grid;gap:5px}}
.barra{{background:#333;border-radius:6px;height:10px;margin:2px 0 6px}}
.barra>div{{background:var(--lime);height:10px;border-radius:6px}}
.racha-btn,select{{min-height:52px;font-size:16px;font-weight:700;border-radius:12px;border:1px solid var(--line);background:var(--card);color:var(--text);padding:10px 14px;margin:4px 4px 8px 0;cursor:pointer}}
.racha-btn[aria-pressed="true"]{{border-color:var(--lime);color:var(--lime)}}
button:focus-visible,summary:focus-visible,select:focus-visible,a:focus-visible{{outline:3px solid var(--amber);outline-offset:2px}}
@media (prefers-reduced-motion:reduce){{*{{scroll-behavior:auto!important;transition:none!important;animation:none!important}}}}
@media (forced-colors:active){{.card,.decision,.chip,summary,button{{border:1px solid CanvasText}}}}
</style></head><body>
<a class="skip" href="#contenido">Saltar al contenido</a>
<header><h1>QUILLO <span>LAB</span></h1><span class="foto">Página {foto} · Alertas: {alertas_gen}</span></header>
<main id="contenido" tabindex="-1">
<section id="inicio" class="activa" aria-labelledby="decision-titulo">
{decision_html}
<div class="grandes">
<button type="button" data-goto="inicio">🔔 Alertas<small>{len(vigentes_futuras)} sin empezar · lo único «bueno»</small></button>
<button type="button" data-goto="mymatch">🎯 MyMatch<small>{len(mymatch_futuras)} combinada(s) NBA por comprobar</small></button>
<button type="button" data-goto="picks">⭐ Picks<small>{n_alerta} alerta(s) · {n_obs} en observación</small></button>
<button type="button" data-goto="senales">📈 Señales<small>rachas de hoy y madrugada</small></button>
</div>
{frescura_alertas}
<h2>🔔 Alerta top</h2>
{inicio_alertas}
<details class="vermas"><summary>Qué significa alerta / observación / sin valor</summary>
{_leyenda_estados()}</details>
<div class="kpis"><div class="kpi"><b>{won}-{lost}</b><span>alertas cerradas (ganadas-perdidas)</span></div>
<div class="kpi"><b>{roi_txt}</b><span>rendimiento hipotético a stake plano</span></div>
<div class="kpi"><b>{len(vigentes_futuras)}</b><span>alertas sin empezar ahora</span></div></div>
<p class="muted">Cobertura fútbol: cinco grandes ligas + Champions League, Europa League y Conference League, con la misma doble confirmación; más mercado no baja el listón.</p>
<p class="muted">Esto es análisis, no apuestas colocadas y no es ganancia segura. Solo cuotas de Winamax ES. Muestra pequeña: orienta, no demuestra ventaja.</p></section>
<section id="picks" aria-labelledby="titulo-picks"><h2 id="titulo-picks" tabindex="-1">⭐ Picks del último estudio</h2>
<p class="muted">{html.escape(titulo_estudio)} · {n_alerta} alerta(s) y {n_obs} en observación. Lo «sin valor» se descarta y no sale aquí.</p>
{_leyenda_estados()}
{grupos_html(grupos, pick_html, abrir_primero=True, visibles=2)}</section>
<section id="mymatch" aria-labelledby="titulo-mymatch"><h2 id="titulo-mymatch" tabindex="-1">🎯 MyMatch · mismo partido NBA</h2>{mymatch_html}</section>
<section id="senales" aria-labelledby="titulo-senales"><h2 id="titulo-senales" tabindex="-1">📈 Señales</h2>{frescura_foto}{senales_html}</section>
<section id="nba" aria-labelledby="titulo-nba"><h2 id="titulo-nba" tabindex="-1">🏀 NBA · Jugadores</h2>{frescura_foto}{nba_html}</section>
<section id="partidos" aria-labelledby="titulo-partidos"><h2 id="titulo-partidos" tabindex="-1">📅 Partidos</h2>{frescura_foto}{partidos_html}</section>
<section id="consultorio" aria-labelledby="titulo-consultorio"><h2 id="titulo-consultorio" tabindex="-1">🧮 Consultorio y Preguntar</h2>{frescura_foto}{consultorio_html}</section>
<section id="historial" aria-labelledby="titulo-historial"><h2 id="titulo-historial" tabindex="-1">🗂 Historial de alertas</h2>
{frescura_alertas}
<p class="muted">Cerradas: {won} ganadas · {lost} perdidas. Toca un partido para verlas y qué pasó en cada una.</p>
{grupos_html(hist_grupos, lambda a: _tarjeta_alerta(a, cerrada=True, ahora=ahora), visibles=2)}</section>
<section id="fuentes" aria-labelledby="titulo-fuentes"><h2 id="titulo-fuentes" tabindex="-1">🧭 Fuentes gratuitas</h2>{fuentes_html}</section>
<section id="departamentos" aria-labelledby="titulo-departamentos"><h2 id="titulo-departamentos" tabindex="-1">🏢 Departamentos</h2>{_seccion_departamentos()}</section>
<section id="rendimiento" aria-labelledby="titulo-rendimiento"><h2 id="titulo-rendimiento" tabindex="-1">📊 Rendimiento honesto</h2>
{frescura_rend}
<div class="kpis"><div class="kpi"><b>{won}-{lost}</b><span>ganadas-perdidas</span></div>
<div class="kpi"><b>{roi_txt}</b><span>rendimiento hipotético a stake plano</span></div>
<div class="kpi"><b>n={overall.get('clv_n', 0)}</b><span>cuotas de cierre comparadas</span></div></div>
<p class="llano">En llano: con tan pocas alertas cerradas, el resultado <b>orienta pero no demuestra</b> que haya ventaja. {html.escape(overall.get('small_sample_warning',''))}.</p>
<p class="muted">La comparación con la cuota de cierre solo cuenta si hay foto de la cuota ≤60 min antes del inicio; nunca se inventa. Evaluaciones cerradas: {rendimiento.get('coverage',{}).get('evaluations_deduped_closed','—')} de {rendimiento.get('coverage',{}).get('evaluations_deduped_total','—')} sin duplicados.</p>
<p class="muted">Página generada {foto}. Ojo: generar la página no refresca los datos; cada sección dice de cuándo es su foto en hora canaria. Sin datos personales en esta página.</p></section>
</main>
<nav aria-label="Secciones">
<button type="button" class="activo" data-t="inicio" aria-current="page">Inicio</button><button type="button" data-t="picks">Picks</button>
<button type="button" data-t="mymatch">MyMatch</button>
<button type="button" data-t="senales">Señales</button><button type="button" data-t="nba">NBA</button>
<button type="button" data-t="partidos">Partidos</button><button type="button" data-t="consultorio">Consultorio</button>
<button type="button" data-t="historial">Historial</button><button type="button" data-t="fuentes">Fuentes</button><button type="button" data-t="departamentos">Departamentos</button><button type="button" data-t="rendimiento">Rendimiento</button></nav>
<div id="toast" role="status" aria-live="polite">Copiado ✅</div>
<script>
function irA(id){{
document.querySelectorAll('section').forEach(s=>s.classList.remove('activa'));
document.getElementById(id).classList.add('activa');
document.querySelectorAll('nav button').forEach(x=>{{
const activo=x.dataset.t===id;x.classList.toggle('activo',activo);
if(activo)x.setAttribute('aria-current','page');else x.removeAttribute('aria-current');}});
window.scrollTo(0,0);
const titulo=document.querySelector('#'+id+' h2');if(titulo)titulo.focus({{preventScroll:true}});}}
document.querySelectorAll('nav button').forEach(b=>b.onclick=()=>irA(b.dataset.t));
document.querySelectorAll('[data-goto]').forEach(b=>b.onclick=()=>irA(b.dataset.goto));
document.querySelectorAll('[data-respaldo]').forEach(b=>b.onclick=()=>{{
const r=b.closest('article').querySelector('.respaldo');
const abrir=r.hidden;r.hidden=!abrir;
b.setAttribute('aria-expanded',abrir);
b.textContent=abrir?'🙈 Ocultar respaldo':'👀 Ver respaldo';}});
document.querySelectorAll('[data-copy]').forEach(b=>b.onclick=async()=>{{
const texto=b.dataset.copy;
try{{await navigator.clipboard.writeText(texto);}}
catch(e){{const t=document.createElement('textarea');t.value=texto;
document.body.appendChild(t);t.select();document.execCommand('copy');t.remove();}}
const toast=document.getElementById('toast');toast.style.display='block';
setTimeout(()=>toast.style.display='none',1800);}});
function refrescarEdad(){{
document.querySelectorAll('.frescura[data-ts]').forEach(p=>{{
const t=Date.parse(p.dataset.ts); if(isNaN(t)) return;
const h=(Date.now()-t)/3600000, edad=p.querySelector('.edad');
if(edad) edad.textContent=h<1?'hace '+Math.max(0,Math.round(h*60))+' min'
:h<48?'hace '+h.toFixed(1).replace('.',',')+' h'
:'hace '+(h/24).toFixed(1).replace('.',',')+' días';
p.classList.toggle('vieja',h>12); p.classList.toggle('revisar',h>6&&h<=12);
if(h>12&&!p.dataset.avisado){{p.dataset.avisado='1';
p.insertAdjacentText('beforeend',' · ⚠️ foto vieja: espera al próximo escaneo antes de fiarte de cuotas');}}
}});}}
function refrescarSemaforo(){{
document.querySelectorAll('.chip[data-ts]').forEach(c=>{{
const t=Date.parse(c.dataset.ts),estado=c.querySelector('.chip-estado');
if(isNaN(t)){{c.className='chip rojo';if(estado)estado.textContent='sin fecha';return;}}
const h=(Date.now()-t)/3600000;
c.className='chip '+(h<=6?'verde':h<=12?'ambar':'rojo');
if(estado)estado.textContent=h<=6?'fresco':h<=12?'revisar cuota':'foto vieja';}});}}
function refrescarCuentas(){{
document.querySelectorAll('.cuenta[data-start]').forEach(c=>{{
const t=Date.parse(c.dataset.start);if(isNaN(t))return;
const h=(t-Date.now())/3600000;
c.textContent=h<=0?'⌛ ya empezó: caducada, no apostar'
:h<1?'empieza en '+Math.max(1,Math.round(h*60))+' min'
:'empieza en '+h.toFixed(1).replace('.',',')+' h';}});}}
refrescarEdad();refrescarSemaforo();refrescarCuentas();
setInterval(()=>{{refrescarEdad();refrescarSemaforo();refrescarCuentas();}},60000);
document.querySelectorAll('article[data-vigente="1"]').forEach(c=>{{
const t=Date.parse(c.dataset.start); if(!isNaN(t)&&t<=Date.now()){{
c.classList.remove('alert'); const bd=c.querySelector('.badge');
if(bd) bd.textContent='⌛ Caducada, no apostar · el partido ya empezó';
c.querySelectorAll('[data-copy]').forEach(b=>{{b.disabled=true;
b.setAttribute('aria-disabled','true');b.textContent='⌛ Caducada';}});
}}}});
</script></body></html>"""

    destino = Path(destino) if destino else ROOT / "docs"
    destino.mkdir(parents=True, exist_ok=True)
    (destino / "index.html").write_text(page, encoding="utf-8")
    (destino / ".nojekyll").write_text("", encoding="utf-8")
    return destino / "index.html"


if __name__ == "__main__":
    print(generar(sys.argv[1] if len(sys.argv) > 1 else None))
