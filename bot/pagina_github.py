"""Genera docs/index.html: página estática QUILLO LAB para GitHub Pages.

Espejo completo del panel en foto de datos: Inicio, Picks agrupados,
MyMatch (combinadas mismo partido NBA, data/mymatch.json), Señales de
hoy/madrugada, NBA jugadores, Partidos, Consultorio/Preguntar
(foto; preguntar en vivo sigue en Muse), Historial y Rendimiento.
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
    detalle = ""
    if cerrada and a.get("result_detail"):
        detalle = f"<p class='muted'>{html.escape(a['result_detail'])}</p>"
    elif a.get("hit_rate"):
        detalle = f"<p class='muted'>{html.escape(a['hit_rate'])}</p>"
    return f"""<article data-start="{html.escape(a.get('start_time',''))}" data-vigente="{1 if estado not in ('ganada','perdida') else 0}" class="card {'ok' if estado=='ganada' else 'bad' if estado=='perdida' else 'alert'}">
<div class="row"><strong>{html.escape(a.get('player') or a.get('outcome',''))}</strong>
<span class="odds">@{str(a.get('odds','')).replace('.', ',')}</span></div>
<div>{html.escape(a.get('outcome',''))} · {html.escape(a.get('bookmaker',''))}</div>
<div class="muted">{html.escape(a.get('competition',''))} · {html.escape(a.get('event',''))} · {_hora(a.get('start_time'))}</div>
<div class="badge">{badge} · confianza {html.escape(a.get('confidence',''))}</div>
<p class="muted">{html.escape(a.get('reason',''))}</p>{detalle}</article>"""


def _num(v):
    return str(v).replace(".", ",") if v is not None else "—"


def _pct(v):
    return f"{v * 100:.1f}%".replace(".", ",") if isinstance(v, (int, float)) else "—"


def _seccion_mymatch(datos):
    """Combinadas MyMatch desde data/mymatch.json (foto, caducidad viva)."""
    if not datos:
        return ("<p class='muted'>Foto MyMatch pendiente: generar con "
                "<code>python3 main.py --mymatch</code> (ESPN, sin gasto "
                "OddsPapi).</p>")
    out = [f"<p class='muted'>Foto: {_hora(datos.get('generated_at'))} · "
           f"{datos.get('games_considered', 0)} partidos en ventana "
           "hoy/madrugada · ESPN sin gasto OddsPapi.</p>",
           f"<p class='muted'>{html.escape(datos.get('method_note', ''))}</p>",
           f"<p class='muted'>{html.escape(datos.get('risk_note', ''))}</p>"]
    for cand in datos.get("candidates", []):
        patas = []
        for leg in cand.get("legs", []):
            f = lambda w: f"{leg[w]['hits']}/{leg[w]['sample']}"
            ult = "-".join(str(v) for v in leg.get("last_values", []))
            patas.append(
                f"<article class='card'><div class='row'><strong>"
                f"{html.escape(leg['player'])} ({html.escape(leg['team'])})"
                f"</strong><span class='odds'>{_pct(leg.get('prob'))}</span></div>"
                f"<div>{html.escape(leg.get('label_es', ''))} · más de "
                f"{_num(leg.get('line'))}</div>"
                f"<div class='muted'>Frecuencia 5/10/20: {f('freq5')} · "
                f"{f('freq10')} · {f('freq20')} · "
                f"{_num((leg.get('minutes') or {}).get('last10'))} min últ.10 · "
                f"{html.escape(str(leg.get('injury_status', '')))}</div>"
                f"<div class='muted'>Últimos 10: {ult}</div></article>")
        avisos = "".join(f"<p class='muted'>Aviso: {html.escape(w)}</p>"
                         for w in cand.get("warnings", []))
        rango = cand.get("joint_range") or [None, None]
        out.append(
            f"<details><summary>{html.escape(cand.get('event', ''))} · "
            f"{_hora(cand.get('start_time'))} · {len(cand.get('legs', []))} patas · "
            f"conjunta {_pct(cand.get('joint_probability'))} · cuota mínima "
            f"{_num(cand.get('min_fair_odds'))}</summary>"
            f"<article data-start=\"{html.escape(cand.get('start_time', ''))}\" "
            f"data-vigente=\"1\" class='card alert'>"
            f"<div class='badge'>Candidata a comprobar en Winamax · objetivo "
            f"cuota &gt;1,50 y &gt;= cuota mínima justa "
            f"{_num(cand.get('min_fair_odds'))} (la cuota MyMatch no viene "
            f"en el feed, no se inventa)</div>"
            f"<p class='muted'>Conjunta conservadora "
            f"{_pct(cand.get('joint_probability'))} · rango "
            f"{_pct(rango[0])}-{_pct(rango[1])} · producto de referencia "
            f"{_pct(cand.get('joint_product_reference'))} · pata débil: "
            f"{html.escape((cand.get('weakest_leg') or {}).get('player', ''))} "
            f"{html.escape((cand.get('weakest_leg') or {}).get('label_es', ''))} "
            f"({_pct((cand.get('weakest_leg') or {}).get('prob'))})</p>"
            + "".join(patas) + avisos + "</article></details>")
    for game in datos.get("games_without_candidate", []):
        out.append(f"<p class='muted'>Sin candidata: "
                   f"{html.escape(game.get('event', ''))} — "
                   f"{html.escape(game.get('reason', ''))}</p>")
    if not datos.get("candidates"):
        out.append("<p class='muted'>Ningún partido dio patas al nivel "
                   "exigido; no se fuerza ninguna combinada.</p>")
    return "".join(out)


def _secciones_foto(foto):
    """HTML de Señales, NBA, Partidos y Consultorio desde pagina-foto.json."""
    if not foto:
        vacio = "<p class='muted'>Foto pendiente de refrescar desde el panel.</p>"
        return vacio, vacio, vacio, vacio
    sen = [f"<p class='muted'>{html.escape(foto.get('signals_note',''))}</p>"]
    sen.append("<details><summary>Jugadores en racha extrema "
               f"<span class='muted'>({len(foto.get('player_signals',[]))})</span></summary>")
    for s in foto.get("player_signals", []):
        ult = " · ".join(str(v) for v in s.get("last", []))
        sen.append(f"<article class='card'><div class='row'><strong>{html.escape(s['player'])}</strong>"
                   f"<span class='odds'>{s['hits']}/{s['sample']} · {_num(s['pct'])}%</span></div>"
                   f"<div>{html.escape(s['direction'])} {_num(s['line'])} {html.escape(s['stat'])} · {html.escape(s['team'])}</div>"
                   f"<div class='muted'>Próximo: {html.escape(s.get('next',''))} (Canarias)</div>"
                   f"<div class='muted'>Últimos 10: {ult}</div></article>")
    sen.append("</details><details><summary>Tendencias de equipo "
               f"<span class='muted'>({len(foto.get('team_signals',[]))})</span></summary>")
    for s in foto.get("team_signals", []):
        sen.append(f"<article class='card'><div class='row'><strong>{html.escape(s['team'])}</strong>"
                   f"<span class='odds'>{s['hits']}/{s['sample']} · {_num(s['pct'])}%</span></div>"
                   f"<div>{html.escape(s['metric'])}</div><div class='muted'>{html.escape(s.get('detail',''))}</div>"
                   f"<div class='muted'>Próximo: {html.escape(s.get('next',''))} (Canarias)</div></article>")
    sen.append("</details><details><summary>Lesiones NBA que pesan "
               f"<span class='muted'>({len(foto.get('injuries',[]))})</span></summary>")
    for s in foto.get("injuries", []):
        sen.append(f"<article class='card'><div class='row'><strong>{html.escape(s['team'])}</strong>"
                   f"<span class='odds'>{s['out']} fuera · {s['doubt']} en duda</span></div>"
                   f"<div class='muted'>Faltan ≈{_num(s.get('missing_points'))} puntos y ≈{_num(s.get('missing_minutes'))} minutos por partido</div>"
                   f"<div class='muted'>{html.escape(s.get('players',''))}</div>"
                   f"<div class='muted'>Próximo: {html.escape(s.get('next',''))} (Canarias)</div></article>")
    sen.append("</details>")

    nba = ["<p class='muted'>Medias de temporada ESPN, ordenadas por puntos. "
           "La ficha completa con 1 vs 1 y frecuencias 5/10/20 está en el panel de Muse.</p>"]
    for i, p in enumerate(foto.get("players", [])):
        pra = round(p["points"] + p["rebounds"] + p["assists"], 1)
        nba.append(f"<article class='card'><div class='row'><strong>{i+1}. {html.escape(p['name'])}</strong>"
                   f"<span class='odds'>{_num(p['points'])} pts</span></div>"
                   f"<div class='muted'>{html.escape(p['team'])} · {_num(p['rebounds'])} reb · {_num(p['assists'])} ast · "
                   f"{_num(p['threes'])} triples · PRA {_num(pra)} · {_num(p['minutes'])} min</div></article>")

    par = [f"<p class='muted'>{html.escape(foto.get('games_note',''))}</p>"]
    for g in foto.get("games", []):
        par.append(f"<article class='card'><div class='row'><strong>{html.escape(g['match'])}</strong>"
                   f"<span class='odds'>{html.escape(g['starts'])}</span></div>"
                   f"<div class='muted'>{html.escape(g['league'])} · hora canaria</div></article>")

    con = [f"<p class='muted'>{html.escape(foto.get('consult_note',''))}</p>",
           "<details><summary>Consultorio estadístico</summary>"]
    for c in foto.get("consult", []):
        con.append(f"<article class='card'><strong>{html.escape(c['q'])}</strong>"
                   f"<p class='muted'>{html.escape(c['a'])}</p></article>")
    con.append("</details><details><summary>Preguntar</summary>")
    for c in foto.get("questions", []):
        con.append(f"<article class='card'><strong>{html.escape(c['q'])}</strong>"
                   f"<p class='muted'>{html.escape(c['a'])}</p></article>")
    con.append("</details>")
    return "".join(sen), "".join(nba), "".join(par), "".join(con)


def generar(destino=None):
    foto_datos = _load("pagina-foto.json")
    senales_html, nba_html, partidos_html, consultorio_html = _secciones_foto(foto_datos)
    mymatch_html = _seccion_mymatch(_load("mymatch.json"))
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

    def grupos_html(datos, render, abrir=False):
        if not datos:
            return "<p class='muted'>Nada por ahora.</p>"
        out = []
        for idx, (partido, items) in enumerate(datos.items()):
            out.append(f"<details{' open' if abrir and idx == 0 else '' }><summary>{html.escape(partido)} "
                       f"<span class='muted'>({len(items)})</span></summary>"
                       + "".join(render(i) for i in items) + "</details>")
        return "".join(out)

    vig_grupos = {}
    for a in vigentes:
        vig_grupos.setdefault(a.get("event", ""), []).append(a)
    hist_grupos = {}
    for a in cerradas:
        hist_grupos.setdefault(a.get("event", ""), []).append(a)

    def pick_html(linea):
        alerta = "🔔" in linea
        limpio = html.escape(linea.replace("🔔 ALERTA", "ALERTA"))
        return f"<article class='card {'alert' if alerta else ''}'><p>{limpio}</p></article>"

    won, lost = overall.get("won", 0), overall.get("lost", 0)
    roi = overall.get("roi_flat")
    roi_txt = f"{roi*100:+.1f}%".replace(".", ",") if isinstance(roi, (int, float)) else "—"

    page = f"""<!DOCTYPE html>
<html lang="es"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>QUILLO LAB — Análisis deportivo que se audita solo</title>
<style>
:root{{--bg:#0b0f0c;--card:#151b16;--text:#eef3ee;--muted:#9db3a2;--lime:#b6f09c;--amber:#f5c86b;--red:#f08c8c;--line:#263128}}
*{{box-sizing:border-box}}body{{margin:0;background:var(--bg);color:var(--text);font-family:system-ui,-apple-system,sans-serif;padding-bottom:76px}}
header{{padding:20px 16px 8px}}h1{{margin:0;font-size:26px;letter-spacing:.5px}}h1 span{{color:var(--lime)}}
.sub{{color:var(--muted);margin-top:4px}}main{{padding:8px 16px;max-width:720px;margin:auto}}
section{{display:none}}section.activa{{display:block}}h2{{font-size:19px;margin:14px 0 8px}}
.card{{background:var(--card);border:1px solid var(--line);border-radius:14px;padding:12px 14px;margin:8px 0}}
.card.alert{{border-color:var(--lime)}}.card.ok{{border-left:4px solid var(--lime)}}.card.bad{{border-left:4px solid var(--red)}}
.row{{display:flex;justify-content:space-between;gap:12px}}.odds{{color:var(--lime);font-weight:700;font-size:18px}}
.muted{{color:var(--muted);font-size:14px}}.badge{{color:var(--amber);font-weight:600;margin-top:6px}}
details{{margin:10px 0}}summary{{font-weight:700;padding:10px 4px;cursor:pointer;position:sticky;top:0;background:var(--bg)}}
.kpis{{display:grid;grid-template-columns:repeat(3,1fr);gap:8px}}.kpi{{background:var(--card);border:1px solid var(--line);border-radius:14px;padding:12px;text-align:center}}
.kpi b{{font-size:22px;display:block}}.kpi span{{color:var(--muted);font-size:13px}}
nav{{position:fixed;bottom:0;left:0;right:0;background:#10150f;border-top:1px solid var(--line);display:flex;overflow-x:auto}}
nav button{{flex:1 0 auto;background:none;border:0;color:var(--muted);padding:14px 10px;font-size:14px;cursor:pointer;white-space:nowrap}}
nav button.activo{{color:var(--lime);font-weight:700}}
</style></head><body>
<header><h1>QUILLO <span>LAB</span></h1>
<div class="sub">Análisis deportivo que se audita solo · Página generada: {foto} · Alertas: {alertas_gen} · Señales/NBA/Partidos: {foto_gen}</div>
<div class="sub">Esto es análisis, no apuestas colocadas. Solo alertas con doble confirmación.</div></header>
<main>
<section id="inicio" class="activa"><h2>Alertas vigentes</h2>
{grupos_html(vig_grupos, lambda a: _tarjeta_alerta(a), abrir=True)}
<div class="kpis"><div class="kpi"><b>{won}-{lost}</b><span>alertas cerradas</span></div>
<div class="kpi"><b>{roi_txt}</b><span>ROI plano hipotético</span></div>
<div class="kpi"><b>{len(vigentes)}</b><span>alertas vigentes</span></div></div>
<p class="muted">Muestra pequeña: orienta, no demuestra ventaja. Sin bankroll ni datos personales en esta página.</p>
<p class="muted">En esta foto también van: Picks agrupados por partido, MyMatch, Señales de hoy/madrugada, NBA jugadores, Partidos, Consultorio/Preguntar, Historial y Rendimiento. Toca las pestañas de abajo.</p></section>
<section id="picks"><h2>Picks del último estudio</h2><p class="muted">{html.escape(titulo_estudio)}</p>
{grupos_html(grupos, pick_html, abrir=True)}
<p class="muted">«Cerca» es observación para estudiar, no recomendación. ALERTA solo con doble confirmación.</p></section>
<section id="mymatch"><h2>MyMatch · combinadas mismo partido NBA</h2>{mymatch_html}</section>
<section id="senales"><h2>Señales</h2>{senales_html}</section>
<section id="nba"><h2>NBA · Jugadores</h2>{nba_html}</section>
<section id="partidos"><h2>Partidos</h2>{partidos_html}</section>
<section id="consultorio"><h2>Consultorio y Preguntar</h2>{consultorio_html}</section>
<section id="historial"><h2>Historial de alertas</h2>
{grupos_html(hist_grupos, lambda a: _tarjeta_alerta(a, cerrada=True))}</section>
<section id="rendimiento"><h2>Rendimiento honesto</h2>
<div class="kpis"><div class="kpi"><b>{won}-{lost}</b><span>ganadas-perdidas</span></div>
<div class="kpi"><b>{roi_txt}</b><span>ROI plano</span></div>
<div class="kpi"><b>n={overall.get('clv_n', 0)}</b><span>CLV medido</span></div></div>
<p class="muted">{html.escape(overall.get('small_sample_warning',''))}. El CLV solo cuenta con foto de cuota ≤60 min antes del inicio; nunca se inventa.</p>
<p class="muted">Cobertura: {rendimiento.get('coverage',{}).get('evaluations_deduped_closed','—')} evaluaciones cerradas de {rendimiento.get('coverage',{}).get('evaluations_deduped_total','—')} deduplicadas.</p></section>
</main>
<nav>
<button class="activo" data-t="inicio">Inicio</button><button data-t="picks">Picks</button>
<button data-t="mymatch">MyMatch</button>
<button data-t="senales">Señales</button><button data-t="nba">NBA</button>
<button data-t="partidos">Partidos</button><button data-t="consultorio">Consultorio</button>
<button data-t="historial">Historial</button><button data-t="rendimiento">Rendimiento</button></nav>
<script>
document.querySelectorAll('nav button').forEach(b=>b.onclick=()=>{{
document.querySelectorAll('section').forEach(s=>s.classList.remove('activa'));
document.getElementById(b.dataset.t).classList.add('activa');
document.querySelectorAll('nav button').forEach(x=>x.classList.remove('activo'));
b.classList.add('activo');window.scrollTo(0,0);}});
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
