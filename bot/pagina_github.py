"""Genera docs/index.html: página estática QUILLO LAB para GitHub Pages.

Foto de datos (alertas, picks del último estudio, historial y rendimiento)
sin bankroll, sin secretos y sin datos personales. Se regenera tras cada
escaneo/estudio y se sube al repo público; GitHub Pages la sirve tal cual.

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
    return f"""<article class="card {'ok' if estado=='ganada' else 'bad' if estado=='perdida' else 'alert'}">
<div class="row"><strong>{html.escape(a.get('player') or a.get('outcome',''))}</strong>
<span class="odds">@{str(a.get('odds','')).replace('.', ',')}</span></div>
<div>{html.escape(a.get('outcome',''))} · {html.escape(a.get('bookmaker',''))}</div>
<div class="muted">{html.escape(a.get('competition',''))} · {html.escape(a.get('event',''))} · {_hora(a.get('start_time'))}</div>
<div class="badge">{badge} · confianza {html.escape(a.get('confidence',''))}</div>
<p class="muted">{html.escape(a.get('reason',''))}</p>{detalle}</article>"""


def generar(destino=None):
    alertas = _load("panel-alertas.json").get("alerts", [])
    rendimiento = _load("panel-rendimiento.json")
    vigentes = [a for a in alertas if a.get("vigencia") == "vigente"]
    cerradas = [a for a in alertas if a.get("vigencia") == "cerrada"]
    titulo_estudio, grupos = _picks_estudio()
    overall = rendimiento.get("alerts", {}).get("overall", {})
    ahora = datetime.now(timezone.utc).astimezone(CANARY)
    foto = f"{ahora:%d/%m/%Y %H:%M} (hora canaria)"

    def grupos_html(datos, render):
        if not datos:
            return "<p class='muted'>Nada por ahora.</p>"
        out = []
        for partido, items in datos.items():
            out.append(f"<details open><summary>{html.escape(partido)} "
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
nav{{position:fixed;bottom:0;left:0;right:0;background:#10150f;border-top:1px solid var(--line);display:flex}}
nav button{{flex:1;background:none;border:0;color:var(--muted);padding:14px 4px;font-size:15px;cursor:pointer}}
nav button.activo{{color:var(--lime);font-weight:700}}
</style></head><body>
<header><h1>QUILLO <span>LAB</span></h1>
<div class="sub">Análisis deportivo que se audita solo · Foto de datos: {foto}</div>
<div class="sub">Esto es análisis, no apuestas colocadas. Solo alertas con doble confirmación.</div></header>
<main>
<section id="inicio" class="activa"><h2>Alertas vigentes</h2>
{grupos_html(vig_grupos, lambda a: _tarjeta_alerta(a))}
<div class="kpis"><div class="kpi"><b>{won}-{lost}</b><span>alertas cerradas</span></div>
<div class="kpi"><b>{roi_txt}</b><span>ROI plano hipotético</span></div>
<div class="kpi"><b>{len(vigentes)}</b><span>alertas vigentes</span></div></div>
<p class="muted">Muestra pequeña: orienta, no demuestra ventaja. Sin bankroll ni datos personales en esta página.</p></section>
<section id="picks"><h2>Picks del último estudio</h2><p class="muted">{html.escape(titulo_estudio)}</p>
{grupos_html(grupos, pick_html)}
<p class="muted">«Cerca» es observación para estudiar, no recomendación. ALERTA solo con doble confirmación.</p></section>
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
<button data-t="historial">Historial</button><button data-t="rendimiento">Rendimiento</button></nav>
<script>
document.querySelectorAll('nav button').forEach(b=>b.onclick=()=>{{
document.querySelectorAll('section').forEach(s=>s.classList.remove('activa'));
document.getElementById(b.dataset.t).classList.add('activa');
document.querySelectorAll('nav button').forEach(x=>x.classList.remove('activo'));
b.classList.add('activo');window.scrollTo(0,0);}});
</script></body></html>"""

    destino = Path(destino) if destino else ROOT / "docs"
    destino.mkdir(parents=True, exist_ok=True)
    (destino / "index.html").write_text(page, encoding="utf-8")
    (destino / ".nojekyll").write_text("", encoding="utf-8")
    return destino / "index.html"


if __name__ == "__main__":
    print(generar(sys.argv[1] if len(sys.argv) > 1 else None))
