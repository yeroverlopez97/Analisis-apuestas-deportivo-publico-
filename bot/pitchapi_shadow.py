"""PitchAPI en sombra: xG y alineaciones de fútbol, nunca alertas.

Clave gratuita vía segura `custom.pitchapi` (header X-API-KEY, host
api.pitchapi.dev, 15.000 peticiones/día verificadas 2026-12-16).
Aporta contexto para estudiar: próximos partidos de las cinco
grandes ligas, alineación prevista/confirmada cuando PitchAPI la
publica y xG reciente por equipo calculado tiro a tiro de partidos
jugados. No es feed licenciado para apuestas: no crea ni promueve
alertas, no sustituye Winamax ES ni baja la doble confirmación.
Fallo blando siempre; foto cacheada en data/pitchapi-contexto.json.
"""
from __future__ import annotations
import json, sys, urllib.error, urllib.parse, urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

BASE_URL="https://api.pitchapi.dev/v1"; API_HOST="api.pitchapi.dev"
CREDENTIAL_NAME="custom.pitchapi"
_DYNAMIC="/opt/muse/skills/custom-connector-setup/bin"
# IDs verificados en vivo 2026-12-16 (nombres repetidos entre países:
# manda el ID, no el nombre).
LEAGUES={"laliga":("l_0ErfuF","LaLiga"),"premier_league":("l_4WFCIZ","Premier League"),
"bundesliga":("l_1Isor4","Bundesliga"),"serie_a":("l_0ALvwF","Serie A"),
"ligue_1":("l_3FJFUl","Ligue 1"),
"champions_league":("l_0bfbkO","Champions League"),
"europa_league":("l_38d9HA","Europa League"),
"conference_league":("l_2WZ2tt","Conference League")}
LEAGUE_BY_ID={v[0]:(k,v[1]) for k,v in LEAGUES.items()}

class PitchApiError(RuntimeError): pass

def _fetch_live(path, params=None):
    if _DYNAMIC not in sys.path: sys.path.insert(0,_DYNAMIC)
    try:
        from dynamic_credentials import add_surrogate_to_request, read_json_response
    except Exception as exc: raise PitchApiError(f"credencial segura no disponible: {exc}") from exc
    class NoRedirect(urllib.request.HTTPRedirectHandler):
        def redirect_request(self,*a): raise PitchApiError("redirect rechazado en PitchAPI")
    url=BASE_URL+path
    if params: url+="?"+urllib.parse.urlencode(params)
    req=urllib.request.Request(url,headers={"Accept-Encoding":"gzip"})
    add_surrogate_to_request(req,CREDENTIAL_NAME,allowed_hosts=[API_HOST])
    try:
        with urllib.request.build_opener(NoRedirect()).open(req,timeout=60) as r:
            headers={k.lower():v for k,v in r.headers.items()}; payload=read_json_response(r)
    except PitchApiError: raise
    except urllib.error.HTTPError as exc: raise PitchApiError(f"HTTP {exc.code} en PitchAPI") from exc
    except Exception as exc: raise PitchApiError(f"red PitchAPI: {exc}") from exc
    quota={}
    for name,key in (("x-quota-remaining","remaining"),("x-quota-limit","limit")):
        try: quota[key]=int(headers[name])
        except (KeyError,TypeError,ValueError): pass
    return payload,quota

def _data(payload): return payload.get("data",payload) if isinstance(payload,dict) else payload
def _matches(payload):
    d=_data(payload); return d.get("matches",[]) if isinstance(d,dict) else []
def _parse_dt(v):
    try:
        dt=datetime.fromisoformat(str(v).replace("Z","+00:00"))
        return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
    except (TypeError,ValueError): return None

def parse_lineups(payload):
    d=_data(payload) or {}; out={}
    for side in ("home","away"):
        row=d.get(side) or {}; starters=row.get("starters") or []
        names=[p.get("name") if isinstance(p,dict) else str(p) for p in starters]
        out[side]={"formation":row.get("formation") or None,
                   "confirmed":bool(row.get("confirmed")),
                   "starters":[n for n in names if n],
                   "published":bool(names)}
    published=[out[s]["published"] for s in ("home","away")]
    out["any_published"]=any(published)
    out["any_confirmed"]=any(out[s]["confirmed"] and out[s]["published"] for s in ("home","away"))
    return out

def xg_by_team_id(payload):
    """xG/xGOT sumados tiro a tiro por team_id (periods[].shots[])."""
    d=_data(payload) or {}; agg={}
    for period in d.get("periods") or []:
        for shot in period.get("shots") or []:
            tid=shot.get("team_id")
            if not tid: continue
            row=agg.setdefault(tid,{"shots":0,"xg":0.0,"xgot":0.0})
            row["shots"]+=1
            row["xg"]+=float(shot.get("expected_goals") or 0)
            row["xgot"]+=float(shot.get("expected_goals_on_target") or 0)
    for row in agg.values():
        row["xg"]=round(row["xg"],3); row["xgot"]=round(row["xgot"],3)
    return agg

def build_context(*, now=None, hours=96, fetcher=None, max_lineups=40, max_xg_matches=60):
    now=now or datetime.now(timezone.utc); fetcher=fetcher or _fetch_live
    calls=0; quota={}; errors=[]
    def call(path,params=None):
        nonlocal calls,quota
        payload,q=fetcher(path,params); calls+=1
        if q: quota=q
        return payload
    upcoming=[]; seen=set()
    for offset in range(int(hours//24)+2):
        day=(now+timedelta(days=offset)).date().isoformat()
        try: rows=_matches(call(f"/date/{day}",{"status":"upcoming"}))
        except Exception as exc: errors.append(f"PitchAPI {day}: {exc}"); continue
        for m in rows:
            league=(m.get("league") or {}).get("id")
            start=_parse_dt(m.get("time_utc"))
            if league not in LEAGUE_BY_ID or start is None: continue
            if not (now-timedelta(hours=6) <= start <= now+timedelta(hours=hours)): continue
            if m.get("id") in seen: continue
            seen.add(m.get("id")); comp,label=LEAGUE_BY_ID[league]
            upcoming.append({"id":m.get("id"),"competition_id":comp,"competition":label,
                "event":f"{(m.get('home_team') or {}).get('name')} vs {(m.get('away_team') or {}).get('name')}",
                "home":(m.get('home_team') or {}).get('name'),"away":(m.get('away_team') or {}).get('name'),
                "home_id":(m.get('home_team') or {}).get('id'),"away_id":(m.get('away_team') or {}).get('id'),
                "start_utc":m.get("time_utc"),"referee":m.get("referee"),"stadium":m.get("stadium")})
    upcoming.sort(key=lambda r:r["start_utc"] or "")
    # xG reciente: últimos 7 días jugados de las cinco ligas.
    team_xg={}
    finished=[]
    for offset in range(1,8):
        day=(now-timedelta(days=offset)).date().isoformat()
        try: rows=_matches(call(f"/date/{day}"))
        except Exception as exc: errors.append(f"PitchAPI xG {day}: {exc}"); continue
        for m in rows:
            if (m.get("league") or {}).get("id") in LEAGUE_BY_ID and m.get("status")=="finished":
                finished.append(m)
    finished.sort(key=lambda m:m.get("time_utc") or "",reverse=True)
    xg_matches=0
    for m in finished[:max_xg_matches]:
        try: agg=xg_by_team_id(call(f"/matches/{m['id']}/shots"))
        except Exception as exc: errors.append(f"PitchAPI tiros {m.get('id')}: {exc}"); continue
        if not agg: continue
        xg_matches+=1
        for side,opp in (("home_team","away_team"),("away_team","home_team")):
            team=m.get(side) or {}; tid=team.get("id"); row=agg.get(tid)
            if not tid or row is None: continue
            opp_row=agg.get((m.get(opp) or {}).get("id"),{})
            t=team_xg.setdefault(tid,{"team":team.get("name"),"matches":0,"xg_for":0.0,"xg_against":0.0,"shots":0})
            t["matches"]+=1; t["xg_for"]+=row["xg"]; t["xg_against"]+=opp_row.get("xg",0.0); t["shots"]+=row["shots"]
    for t in team_xg.values():
        n=max(t["matches"],1)
        t["xg_for_per_match"]=round(t["xg_for"]/n,2); t["xg_against_per_match"]=round(t["xg_against"]/n,2)
        t["xg_for"]=round(t["xg_for"],2); t["xg_against"]=round(t["xg_against"],2)
    for m in upcoming:
        m["recent_xg"]={"home":team_xg.get(m.pop("home_id")),"away":team_xg.get(m.pop("away_id"))}
    lineups_published=0
    for m in upcoming[:max_lineups]:
        try:
            m["lineups"]=parse_lineups(call(f"/matches/{m['id']}/lineups"))
            lineups_published+=bool(m["lineups"]["any_published"])
        except Exception as exc:
            m["lineups"]=None; errors.append(f"PitchAPI alineación {m['event']}: {exc}")
    return {"generated_at":now.isoformat(),"window_hours":hours,
      "purpose":"Contexto en sombra (xG/alineaciones). No crea alertas ni sustituye Winamax ES ni la doble confirmación.",
      "source":"PitchAPI (gratis, clave vía segura; no es feed licenciado para apuestas)",
      "matches":upcoming,"team_recent_xg":team_xg,
      "coverage":{"upcoming_matches":len(upcoming),"lineups_published":lineups_published,
                  "xg_matches_read":xg_matches,"teams_with_recent_xg":len(team_xg)},
      "calls_used":calls,"quota":quota,"errors":errors}

def refresh_pitchapi(base,*,force=False,now=None,fetcher=None,hours=96,cache_hours=2):
    base=Path(base); out=base/"data"/"pitchapi-contexto.json"; now=now or datetime.now(timezone.utc)
    if not force and out.exists():
        try:
            cached=json.loads(out.read_text(encoding="utf-8"))
            gen=_parse_dt(cached.get("generated_at"))
            if gen and now-gen<=timedelta(hours=cache_hours): return out,cached,0
        except (OSError,ValueError,json.JSONDecodeError): pass
    context=build_context(now=now,hours=hours,fetcher=fetcher)
    out.parent.mkdir(parents=True,exist_ok=True)
    out.write_text(json.dumps(context,ensure_ascii=False,indent=2),encoding="utf-8")
    return out,context,context["calls_used"]

def merge_into_free_context(base,pitch):
    """Deja PitchAPI dentro de contexto-fuentes.json para panel/Pages."""
    path=Path(base)/"data"/"contexto-fuentes.json"
    try: context=json.loads(path.read_text(encoding="utf-8"))
    except (OSError,ValueError,json.JSONDecodeError): return None
    context["pitchapi"]=pitch
    cov=context.setdefault("coverage",{})
    cov["pitchapi_matches"]=(pitch.get("coverage") or {}).get("upcoming_matches",0)
    cov["pitchapi_lineups"]=(pitch.get("coverage") or {}).get("lineups_published",0)
    cov["pitchapi_xg_teams"]=(pitch.get("coverage") or {}).get("teams_with_recent_xg",0)
    path.write_text(json.dumps(context,ensure_ascii=False,indent=2),encoding="utf-8")
    return path

def format_pitchapi_es(context,calls=None):
    cov=context.get("coverage") or {}; quota=context.get("quota") or {}
    q=f"; cuota {quota.get('remaining')}/{quota.get('limit')} hoy" if quota else ""
    return (f"PitchAPI en sombra: {cov.get('upcoming_matches',0)} partidos de fútbol (cinco ligas y UEFA), "
      f"alineaciones publicadas {cov.get('lineups_published',0)}, xG reciente de "
      f"{cov.get('teams_with_recent_xg',0)} equipos ({cov.get('xg_matches_read',0)} partidos leídos)"
      f"{q}. No crea alertas.")
