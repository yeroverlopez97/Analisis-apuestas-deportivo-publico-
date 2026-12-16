"""Genera docs/index.html: página estática QUILLO LAB para GitHub Pages.

Pantallas cortas con pestañas fijas (abajo) y cabecera fija compacta:
Inicio sin scroll largo (4 botones grandes Alertas/MyMatch/Picks/Señales
y solo la alerta top visible), resto plegado con «Ver más», tarjetas
compactas, texto grande y acciones directas de un toque: «Ver respaldo»
(despliega el porqué) y «Copiar combinada/alerta». Secciones completas:
Inicio, Picks agrupados, MyMatch (data/mymatch.json), Señales de
hoy/madrugada, NBA jugadores, Partidos, Consultorio/Preguntar (foto;
preguntar en vivo sigue en Muse), Historial y Rendimiento.
Sin bankroll, sin secretos y sin datos personales. Alertas/picks salen de
data/panel-*.json y estudios/; Señales/NBA/Partidos/Consultorio salen de
data/pagina-foto.json, que se refresca desde las acciones del panel tras
cada escaneo. Se sube al repo público; GitHub Pages la sirve tal cual.

Uso:
    python3 -m bot.pagina_github [directorio_salida]
Por defecto escribe en docs/ del proyecto.
"""
from __future__ import annotations

import html
import json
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


def _tarjeta_alerta(a, cerrada=False):
    estado = a.get("estado", "")
    badge = {"ganada": "✅ Ganada", "perdida": "❌ Perdida"}.get(estado, "🔔 Alerta vigente")
    respaldo = ""
    if a.get("reason"):
        respaldo += f"<p>{html.escape(a['reason'])}</p>"
    if cerrada and a.get("result_detail"):
        respaldo += f"<p>{html.escape(a['result_detail'])}</p>"
    elif a.get("hit_rate"):
        respaldo += f"<p>{html.escape(a['hit_rate'])}</p>"
    cuota = str(a.get('odds', '')).replace('.', ',')
    copiar = (f"{a.get('player') or a.get('outcome','')} · {a.get('outcome','')} "
              f"@{cuota} en {a.get('bookmaker','')} · {a.get('event','')} · "
              f"{_hora(a.get('start_time'))}")
    return f"""<article data-start="{html.escape(a.get('start_time',''))}" data-vigente="{1 if estado not in ('ganada','perdida') else 0}" class="card {'ok' if estado=='ganada' else 'bad' if estado=='perdida' else 'alert'}">
<div class="row"><strong class="grande">{html.escape(a.get('player') or a.get('outcome',''))}</strong>
<span class="odds">@{cuota}</span></div>
<div>{html.escape(a.get('outcome',''))} · {html.escape(a.get('bookmaker',''))}</div>
<div class="muted">{html.escape(a.get('event',''))} · {_hora(a.get('start_time'))}</div>
<div class="badge">{badge} · confianza {html.escape(a.get('confidence',''))}</div>
{_botones_respaldo_copiar(respaldo, copiar, 'Copiar alerta')}</article>"""


def _num(v):
    return str(v).replace(".", ",") if v is not None else "—"


def _pct(v):
    return f"{v * 100:.1f}%".replace(".", ",") if isinstance(v, (int, float)) else "—"


def _tarjeta_mymatch(cand):
    patas, lineas_copiar = [], []
    for leg in cand.get("legs", []):
        f = lambda w: f"{leg[w]['hits']}/{leg[w]['sample']}"
        ult = "-".join(str(v) for v in leg.get("last_values", []))
        patas.append(
            f"<div class='pata'><div class='row'><strong>{html.escape(leg['player'])}"
            f" ({html.escape(leg['team'])})</strong>"
            f"<span class='odds'>{_pct(leg.get('prob'))}</span></div>"
            f"<div>{html.escape(leg.get('label_es', ''))} · más de {_num(leg.get('line'))}</div>"
            f"<div class='muted'>5/10/20: {f('freq5')} · {f('freq10')} · {f('freq20')} · "
            f"{_num((leg.get('minutes') or {}).get('last10'))} min · "
            f"{html.escape(str(leg.get('injury_status', '')))} · últ.10: {ult}</div></div>")
        lineas_copiar.append(
            f"- {leg['player']} ({leg['team']}): {leg.get('label_es','')} "
            f"más de {_num(leg.get('line'))}")
    avisos = "".join(f"<p class='muted'>Aviso: {html.escape(w)}</p>"
                     for w in cand.get("warnings", []))
    rango = cand.get("joint_range") or [None, None]
    respaldo = (f"<p>Conjunta conservadora {_pct(cand.get('joint_probability'))} · "
                f"rango {_pct(rango[0])}-{_pct(rango[1])} · producto de referencia "
                f"{_pct(cand.get('joint_product_reference'))} · pata débil: "
                f"{html.escape((cand.get('weakest_leg') or {}).get('player', ''))} "
                f"{html.escape((cand.get('weakest_leg') or {}).get('label_es', ''))} "
                f"({_pct((cand.get('weakest_leg') or {}).get('prob'))}). "
                f"La cuota MyMatch no viene en el feed: comprobar en Winamax que "
                f"paga &gt;1,50 y ≥ cuota mínima justa {_num(cand.get('min_fair_odds'))}.</p>"
                + avisos)
    copiar = (f"MyMatch · {cand.get('event','')} · {_hora(cand.get('start_time'))}\n"
              + "\n".join(lineas_copiar)
              + f"\nCuota mínima justa: {_num(cand.get('min_fair_odds'))} "
                f"(objetivo >1,50, comprobar en Winamax)")
    return (f"<article data-start=\"{html.escape(cand.get('start_time', ''))}\" "
            f"data-vigente=\"1\" class='card alert'>"
            f"<div class='row'><strong class='grande'>{html.escape(cand.get('event', ''))}</strong>"
            f"<span class='odds'>≥{_num(cand.get('min_fair_odds'))}</span></div>"
            f"<div class='muted'>{_hora(cand.get('start_time'))} · "
            f"{len(cand.get('legs', []))} patas · conjunta "
            f"{_pct(cand.get('joint_probability'))}</div>"
            + "".join(patas)
            + _botones_respaldo_copiar(respaldo, copiar, 'Copiar combinada')
            + "</article>")


def _seccion_mymatch(datos):
    """Combinadas MyMatch desde data/mymatch.json (foto, caducidad viva).

    Solo la candidata top visible; el resto plegado tras «Ver más»."""
    if not datos:
        return ("<p class='muted'>Foto MyMatch pendiente: generar con "
                "<code>python3 main.py --mymatch</code> (ESPN, sin gasto "
                "OddsPapi).</p>")
    out = [f"<p class='muted'>Foto {_hora(datos.get('generated_at'))} · "
           f"{datos.get('games_considered', 0)} partidos hoy/madrugada.</p>",
           "<details class='vermas'><summary>Cómo leerlo</summary>"
           f"<p class='muted'>{html.escape(datos.get('method_note', ''))}</p>"
           f"<p class='muted'>{html.escape(datos.get('risk_note', ''))}</p></details>"]
    tarjetas = [_tarjeta_mymatch(c) for c in datos.get("candidates", [])]
    if tarjetas:
        out.append(_ver_mas(tarjetas, 1, "Ver más combinadas"))
    else:
        out.append("<p class='muted'>Ningún partido dio patas al nivel "
                   "exigido; no se fuerza ninguna combinada.</p>")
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
            f"<div class='muted'>Próximo: {html.escape(s.get('next',''))} (Canarias) · últ.10: {ult}</div></article>")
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
    sen = (f"<p class='muted'>{html.escape(foto.get('signals_note',''))}</p>"
           + grupo("🔥 Jugadores en racha extrema", jugadores)
           + grupo("📈 Tendencias de equipo", equipos)
           + grupo("🩹 Lesiones NBA que pesan", lesiones))

    filas_nba = []
    for i, p in enumerate(foto.get("players", [])):
        pra = round(p["points"] + p["rebounds"] + p["assists"], 1)
        filas_nba.append(
            f"<article class='card'><div class='row'><strong>{i+1}. {html.escape(p['name'])}</strong>"
            f"<span class='odds'>{_num(p['points'])} pts</span></div>"
            f"<div class='muted'>{html.escape(p['team'])} · {_num(p['rebounds'])} reb · {_num(p['assists'])} ast · "
            f"{_num(p['threes'])} triples · PRA {_num(pra)} · {_num(p['minutes'])} min</div></article>")
    nba = ("<p class='muted'>Medias de temporada ESPN por puntos. Ficha completa "
           "con 1 vs 1 y frecuencias 5/10/20 en el panel de Muse.</p>"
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


def generar(destino=None):
    foto_datos = _load("pagina-foto.json")
    senales_html, nba_html, partidos_html, consultorio_html = _secciones_foto(foto_datos)
    mymatch_datos = _load("mymatch.json")
    mymatch_html = _seccion_mymatch(mymatch_datos)
    n_mymatch = len(mymatch_datos.get("candidates", []))
    alertas = _load("panel-alertas.json").get("alerts", [])
    rendimiento = _load("panel-rendimiento.json")
    vigentes = [a for a in alertas if a.get("vigencia") == "vigente"]
    cerradas = [a for a in alertas if a.get("vigencia") == "cerrada"]
    titulo_estudio, grupos = _picks_estudio()
    overall = rendimiento.get("alerts", {}).get("overall", {})
    ahora = datetime.now(timezone.utc).astimezone(CANARY)
    foto = f"{ahora:%d/%m/%Y %H:%M} (hora canaria)"
    alertas_gen = _hora(_load("panel-alertas.json").get("generated_at"))
    foto_gen = _hora(foto_datos.get("as_of"))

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
        alerta = "🔔" in linea
        limpio = linea.replace("🔔 ALERTA", "ALERTA")
        principal, _, resto = limpio.partition(" (")
        respaldo = f"<p>{html.escape(resto.rstrip(')'))}</p>" if resto else ""
        return (f"<article class='card {'alert' if alerta else ''}'>"
                f"<p class='pick'>{html.escape(principal)}</p>"
                + _botones_respaldo_copiar(respaldo, limpio, 'Copiar pick')
                + "</article>")

    # Inicio: solo la alerta top visible; el resto tras «Ver más».
    if vigentes:
        inicio_alertas = _ver_mas([_tarjeta_alerta(a) for a in vigentes], 1,
                                  "Ver más alertas")
    else:
        inicio_alertas = ("<p class='card'>Sin alertas vigentes ahora. "
                          "Solo salen con doble confirmación.</p>")

    won, lost = overall.get("won", 0), overall.get("lost", 0)
    roi = overall.get("roi_flat")
    roi_txt = f"{roi*100:+.1f}%".replace(".", ",") if isinstance(roi, (int, float)) else "—"

    page = f"""<!DOCTYPE html>
<html lang="es"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>QUILLO LAB — Análisis deportivo que se audita solo</title>
<style>
:root{{--bg:#0b0f0c;--card:#151b16;--text:#eef3ee;--muted:#a9bfae;--lime:#b6f09c;--amber:#f5c86b;--red:#f08c8c;--line:#2c3a2e}}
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
.pick{{margin:2px 0}}
.pata{{border-top:1px solid var(--line);padding:7px 0 2px;margin-top:7px}}
.grandes{{display:grid;grid-template-columns:1fr 1fr;gap:10px;margin:6px 0 4px}}
.grandes button{{min-height:64px;font-size:19px;font-weight:800;border-radius:16px;border:1px solid var(--line);background:var(--card);color:var(--text);cursor:pointer;padding:8px}}
.grandes button small{{display:block;font-size:13px;font-weight:600;color:var(--muted)}}
.grandes button:active{{border-color:var(--lime)}}
.acciones{{display:flex;gap:8px;margin-top:10px}}
.accion{{flex:1;min-height:52px;font-size:17px;font-weight:800;border-radius:12px;border:1px solid var(--lime);background:#1b261b;color:var(--lime);cursor:pointer;padding:8px}}
.accion.copiar{{background:var(--lime);color:#10200c}}
.respaldo{{border-top:1px dashed var(--line);margin-top:10px;padding-top:4px;font-size:15px}}
details.grupo,details.vermas{{margin:8px 0}}
summary{{font-weight:800;font-size:17px;padding:14px 12px;cursor:pointer;background:var(--card);border:1px solid var(--line);border-radius:12px;list-style:none}}
summary::-webkit-details-marker{{display:none}}
summary::after{{content:" ▾";color:var(--lime)}}
details[open]>summary::after{{content:" ▴"}}
details.vermas>summary{{text-align:center;color:var(--lime);min-height:52px}}
.kpis{{display:grid;grid-template-columns:repeat(3,1fr);gap:8px;margin-top:10px}}
.kpi{{background:var(--card);border:1px solid var(--line);border-radius:14px;padding:8px;text-align:center}}
.kpi b{{font-size:21px;display:block}}.kpi span{{color:var(--muted);font-size:12px}}
nav{{position:fixed;bottom:0;left:0;right:0;z-index:10;background:#10150f;border-top:1px solid var(--line);display:flex;overflow-x:auto}}
nav button{{flex:1 0 auto;min-height:60px;background:none;border:0;border-top:3px solid transparent;color:var(--muted);padding:10px 12px;font-size:15px;font-weight:700;cursor:pointer;white-space:nowrap}}
nav button.activo{{color:var(--lime);border-top-color:var(--lime)}}
button:focus-visible,summary:focus-visible{{outline:3px solid var(--amber);outline-offset:2px}}
#toast{{position:fixed;left:50%;bottom:76px;transform:translateX(-50%);background:var(--lime);color:#10200c;font-weight:800;font-size:17px;padding:12px 20px;border-radius:999px;display:none;z-index:20}}
</style></head><body>
<header><h1>QUILLO <span>LAB</span></h1><span class="foto">Foto {foto} · Alertas: {alertas_gen}</span></header>
<main>
<section id="inicio" class="activa">
<div class="grandes">
<button type="button" data-goto="inicio">🔔 Alertas<small>{len(vigentes)} vigente(s) · doble confirmación</small></button>
<button type="button" data-goto="mymatch">🎯 MyMatch<small>{n_mymatch} combinada(s) NBA</small></button>
<button type="button" data-goto="picks">⭐ Picks<small>del último estudio</small></button>
<button type="button" data-goto="senales">📈 Señales<small>hoy y madrugada</small></button>
</div>
<h2>🔔 Alerta top</h2>
{inicio_alertas}
<div class="kpis"><div class="kpi"><b>{won}-{lost}</b><span>alertas cerradas</span></div>
<div class="kpi"><b>{roi_txt}</b><span>ROI plano hipotético</span></div>
<div class="kpi"><b>{len(vigentes)}</b><span>alertas vigentes</span></div></div>
<p class="muted">Análisis, no apuestas colocadas. Muestra pequeña: orienta, no demuestra ventaja.</p></section>
<section id="picks"><h2>⭐ Picks del último estudio</h2><p class="muted">{html.escape(titulo_estudio)}</p>
{grupos_html(grupos, pick_html, abrir_primero=True)}
<p class="muted">«Cerca» es observación para estudiar, no recomendación. ALERTA solo con doble confirmación.</p></section>
<section id="mymatch"><h2>🎯 MyMatch · mismo partido NBA</h2>{mymatch_html}</section>
<section id="senales"><h2>📈 Señales</h2><p class="muted">Foto: {foto_gen}</p>{senales_html}</section>
<section id="nba"><h2>🏀 NBA · Jugadores</h2>{nba_html}</section>
<section id="partidos"><h2>📅 Partidos</h2>{partidos_html}</section>
<section id="consultorio"><h2>🧮 Consultorio y Preguntar</h2>{consultorio_html}</section>
<section id="historial"><h2>🗂 Historial de alertas</h2>
<p class="muted">Cerradas: {won} ganadas · {lost} perdidas. Toca un partido para verlas.</p>
{grupos_html(hist_grupos, lambda a: _tarjeta_alerta(a, cerrada=True))}</section>
<section id="rendimiento"><h2>📊 Rendimiento honesto</h2>
<div class="kpis"><div class="kpi"><b>{won}-{lost}</b><span>ganadas-perdidas</span></div>
<div class="kpi"><b>{roi_txt}</b><span>ROI plano</span></div>
<div class="kpi"><b>n={overall.get('clv_n', 0)}</b><span>CLV medido</span></div></div>
<p class="muted">{html.escape(overall.get('small_sample_warning',''))}. El CLV solo cuenta con foto de cuota ≤60 min antes del inicio; nunca se inventa.</p>
<p class="muted">Cobertura: {rendimiento.get('coverage',{}).get('evaluations_deduped_closed','—')} evaluaciones cerradas de {rendimiento.get('coverage',{}).get('evaluations_deduped_total','—')} deduplicadas.</p>
<p class="muted">Foto generada {foto} · Alertas: {alertas_gen} · Señales/NBA/Partidos: {foto_gen}. Sin datos personales en esta página.</p></section>
</main>
<nav aria-label="Secciones">
<button class="activo" data-t="inicio">Inicio</button><button data-t="picks">Picks</button>
<button data-t="mymatch">MyMatch</button>
<button data-t="senales">Señales</button><button data-t="nba">NBA</button>
<button data-t="partidos">Partidos</button><button data-t="consultorio">Consultorio</button>
<button data-t="historial">Historial</button><button data-t="rendimiento">Rendimiento</button></nav>
<div id="toast" role="status">Copiado ✅</div>
<script>
function irA(id){{
document.querySelectorAll('section').forEach(s=>s.classList.remove('activa'));
document.getElementById(id).classList.add('activa');
document.querySelectorAll('nav button').forEach(x=>x.classList.toggle('activo',x.dataset.t===id));
window.scrollTo(0,0);}}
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
document.querySelectorAll('article[data-vigente="1"]').forEach(c=>{{
const t=Date.parse(c.dataset.start); if(!isNaN(t)&&t<=Date.now()){{
c.classList.remove('alert'); const bd=c.querySelector('.badge');
if(bd) bd.textContent='⌛ Caducada, no apostar · el partido ya empezó';
}}}});
</script></body></html>"""

    destino = Path(destino) if destino else ROOT / "docs"
    destino.mkdir(parents=True, exist_ok=True)
    (destino / "index.html").write_text(page, encoding="utf-8")
    (destino / ".nojekyll").write_text("", encoding="utf-8")
    return destino / "index.html"


if __name__ == "__main__":
    print(generar(sys.argv[1] if len(sys.argv) > 1 else None))
