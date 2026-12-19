# Panel de análisis deportivo (Muse)

El panel que usa el usuario —Picks de valor agrupados por partido/equipo
sin scroll infinito (alerta primera, resto tras «Ver más»), Señales de
hoy/madrugada, Consultorio estadístico, Preguntar, NBA (equipos y
jugadores), Partidos y Rendimiento— es una **app interactiva
de Muse** (`panel-de-analisis-deportivo`), no un proyecto web normal.

## Por qué su código fuente no está en este repositorio

Muse no ofrece una vía para exportar el código fuente de una app
interactiva (con servidor y datos guardados): solo las páginas estáticas
se pueden exportar o compartir por enlace público. Por eso aquí no hay una
copia del fuente del panel, y cualquier copia sacada por fuera de las
herramientas de Muse quedaría desactualizada en cuanto el panel cambie.

Lo que sí está en este repo es todo lo que el panel consume del bot y el
contrato entre ambos, que es la parte que se puede trabajar desde GitHub:

- `bot/panel_sync.py` y `python3 main.py --export-panel-alerts`: exportan
  las alertas reales del bot a `data/panel-alertas.json` (generado, no se
  versiona), deduplicadas, con confianza, motivo, frecuencia, hora de
  inicio, estado (pendiente/ganada/perdida) y vigencia (vigente solo antes
  del partido; caducada si ya empezó sin cerrar).
- El estudio del bot (`python3 main.py --estudio`) alimenta los picks de
  valor y las combinadas dobles que enseña el panel.

## Contrato de datos bot → panel

`data/panel-alertas.json`:

```json
{
  "generated_at": "2026-12-16T10:56:00+00:00",
  "alerts": [
    {
      "dedupe_key": "fecha|partido|jugador|selección|cuota",
      "created_at": "...", "start_time": "...", "source": "scan|estudio",
      "competition": "NBA", "event": "Equipo A vs Equipo B",
      "market": "Rebotes del jugador", "outcome": "Más de 7,5 rebotes",
      "player": "...", "line": 7.5, "side": "over|under",
      "bookmaker": "Winamax ES", "odds": 1.92,
      "fair_probability": 0.567, "ev": 0.088,
      "confidence": "alta|media|baja", "reason": "...", "hit_rate": "...",
      "status": "alerta", "result": "won|lost|null",
      "result_detail": "...", "score": "113-117",
      "alert_id": 15, "estado": "pendiente|ganada|perdida",
      "vigencia": "vigente|caducada|cerrada"
    }
  ]
}
```

Regla permanente: ninguna alerta cuenta como entregada si no está visible
en el panel antes del partido, una sola vez, sin caducadas como apostables
y con el último partido jugado incluido en el respaldo.

## Qué hace el panel (acciones)

Picks y combinadas del estudio fusionados con las alertas del bot
(`getpicks`, `refreshpicks`, `savepicks`, `savepanelalerts`); tarjetas de
prop con frecuencia 5/10/20 y últimos 10 valores (`getpropstrips`,
`getplayerevidence`, `getfootballevidence`); Señales de fútbol y NBA
(`getsignals`); Consultorio (`consultmatch`); Preguntar (`askquestion`);
NBA: jugadores, equipos y plantillas (`getplayers`, `getnbateams`,
`getteamroster`, `getplayerdetail`); Partidos de hoy (`getboard`).
Datos de ESPN (sin clave); cuotas Winamax ES vía el bot/OddsPapi.
Solo partidos de hoy y de esta madrugada en Picks y Señales.

## Versión compartida

`panel-de-analisis-deportivo-compartido` es una foto estática de solo
lectura para un amigo, con enlace público que abre cualquiera que lo
tenga. No se actualiza sola: tras cada escaneo se prepara refrescada y
se republica el mismo enlace (permiso permanente del usuario desde el
2026-12-16; el toque técnico de aprobación de Muse puede seguir
apareciendo). Sin bankroll ni datos personales.

## Cómo cambiar el panel

Los cambios del panel se piden en Muse («mejora el panel…») y se verifican
en móvil antes de darlos por hechos. Desde GitHub se puede trabajar el bot
y este contrato; el fuente del panel no es editable desde aquí.

## Contrato de rendimiento / precisión medible (2026-12-16)

`data/panel-rendimiento.json` (generado, no se versiona) se exporta
junto a `panel-alertas.json` tras escaneo, estudio y cierres, y a mano
con `python3 main.py --export-panel-rendimiento`. El cierre total se
lanza a mano con `python3 main.py --close-evaluations` y corre solo al
empezar `--scan`/`--estudio`: cierra con ESPN gratuito props NBA
(alertas y evaluaciones), partidos NBA (ganador/hándicap/total) y
fútbol de las cinco ligas. Futuro, aplazado o sin casar queda pendiente
con motivo en `coverage.pending_reasons`; cancelado e igualdad de
línea entera son `void` (push).

Ejemplo de forma (cifras ilustrativas, no la foto actual):

```json
{
  "generated_at": "2026-12-16T15:40:00+00:00",
  "timezone": "Atlantic/Canary",
  "method": {
    "evaluation_dedupe": "una fila por fixture+mercado+selección, la primera registrada",
    "roi_flat": "1 unidad hipotética por cerrada; push devuelve la unidad; no es bankroll",
    "hit_rate": "ganadas/(ganadas+perdidas), push fuera",
    "closing_criterion": "foto posterior misma selección/casa <=60 min antes del inicio; si no, CLV nulo",
    "small_sample_n": 50
  },
  "coverage": {
    "evaluations_raw_total": 648, "evaluations_raw_closed": 0,
    "evaluations_raw_pending": 0, "evaluations_raw_clv_n": 0,
    "evaluations_deduped_total": 0, "evaluations_deduped_closed": 0,
    "evaluations_deduped_pending": 0, "evaluations_deduped_clv_n": 0,
    "alerts_total": 9, "alerts_closed": 8, "alerts_pending": 1,
    "alerts_clv_n": 0,
    "pending_reasons": {"partido aún no jugado": 0}
  },
  "alerts": {
    "overall": {"n": 8, "n_total": 9, "n_pending": 1, "won": 6,
      "lost": 2, "push": 0, "hit_rate": 0.75, "roi_flat": 0.0,
      "profit_units_flat": 0.0, "mean_odds": 0.0, "mean_ev": 0.0,
      "mean_fair_probability": 0.0, "clv_mean": null, "clv_n": 0,
      "small_sample": true, "small_sample_warning": "..."},
    "by_sport": {}, "by_competition": {},
    "football_by_competition": {"LaLiga": {}, "Premier League": {},
      "Bundesliga": {}, "Serie A": {}, "Ligue 1": {}},
    "by_market": {}, "by_confidence": {}, "by_status": {}
  },
  "evaluations": {
    "overall": {}, "by_sport": {}, "by_competition": {},
    "football_by_competition": {},
    "by_market": {}, "by_confidence": {}, "by_status": {}
  },
  "football_by_competition": {},
  "market_coverage": {
    "latest_feed_observation": null,
    "prop_markets": {
      "player_points": {"stat": "player_points", "label": "puntos",
        "market_label": "Puntos del jugador", "in_scope": true,
        "evaluated_lines": 0, "evaluated_sides": 0,
        "closed_sides": 0, "alerts": 0, "alerts_closed": 0,
        "feed": null,
        "feed_status": "sin observación del feed registrada todavía"}
    },
    "note": "..."
  }
}
```

Cada segmento (`overall`, `by_sport`, `by_market`, `by_confidence`,
`by_status`, igual en `alerts` y `evaluations`) trae `n` cerradas
deduplicadas, `n_total`, `n_pending`, `won/lost/push`, `hit_rate`,
`roi_flat`, `profit_units_flat`, `mean_odds`, `mean_ev`,
`mean_fair_probability` (sobre ganadas+perdidas, comparable con
`hit_rate`), `clv_mean`, `clv_n`, `small_sample` y
`small_sample_warning` cuando `n < 50`. Sin bankroll ni datos
personales. En `panel-alertas.json` cada alerta añade además
`closing_odds`, `clv`, `closing_source`, `closing_snapshot_at` y
`closing_minutes_to_start` (null si no hay foto válida de cierre).

## Fase 2: reparto, cobertura de props y rendimiento por liga (2026-12-16)

El escaneo (`--scan`) elige partidos con reparto equilibrado entre
las 9 competiciones dentro del mismo tope/presupuesto: primero lo
que empieza en ≤6 h, después rondas de un partido por competición
con prioridad ≤14 h («última oportunidad») y ≤24 h, y orden
rotativo por día/tramo mañana-noche para que ninguna liga quede
siempre fuera cuando el tope es menor que 6. La salida del escaneo
y el informe de estudio dicen el reparto y la **cobertura de props
por tipo** (vistas/activas/inactivas o incompletas/evaluadas):
puntos, rebotes, asistencias, triples y
puntos+rebotes+asistencias siempre, también a cero («sin línea
activa en el feed»); otros tipos del feed (p. ej. tapones) se
cuentan como solo cobertura, sin evaluarse ni alertar.

En `panel-rendimiento.json`, `alerts` y `evaluations` añaden
`by_competition` y `football_by_competition` (las cinco ligas
siempre, también a cero; el bloque de primer nivel
`football_by_competition` repite el de evaluaciones). El bloque
`market_coverage.prop_markets` trae los cinco mercados acordados
siempre presentes, con `evaluated_lines`/`evaluated_sides`/
`closed_sides` históricos deduplicados, `alerts`/`alerts_closed`,
la foto `feed` de la última observación real guardada en
escaneo/estudio (`seen_lines`, `active_lines`,
`inactive_or_incomplete_lines`, `evaluated_lines`,
`evaluated_sides`, `in_scope`) y `feed_status` listo para mostrar:
«con línea activa en la última observación», «sin línea activa en
el feed… (solo inactivas o incompletas)», «sin línea Winamax en el
feed en la última observación» o «sin observación del feed
registrada todavía» cuando `latest_feed_observation` es null (no
mirado no es sin líneas). Tipos fuera del alcance vistos en la foto
aparecen con `in_scope: false`. Así el panel puede decir «sin línea
Winamax en el feed» en vez de que el mercado desaparezca.
## Picks: valor del modelo frente a valor confirmado

En Picks, un EV alto no basta para ser ALERTA. Cada tarjeta que no
alerta debe abrir con una banda grande «No es alerta porque: …» con
el bloqueo principal en lenguaje llano (muestra o minutos
insuficientes, lesión/duda, frecuencia que no confirma, EV
conservador fuera de la banda +5 % a +15 %, cuota fuera de rango,
referencias que discrepan o veto PropLine), y el resto de motivos
plegados. En props NBA se separan siempre «Valor según el modelo»
(`ev`) y «Valor confirmado prudente» (`conservativeEv`, el menor
entre modelo y frecuencia suavizada): manda el confirmado. En
partidos, el EV es contra la referencia sharp y solo confirma si
Pinnacle y Polymarket están de acuerdo. Los EV se muestran con un
decimal y coma española (p. ej. +8,7 %), sin redondear a entero ni
mostrar «-0,0 %». El veto PropLine es real solo para bajar una
alerta contradicha (EV externo < −3 %) a observación; PropLine
nunca promueve un pick a alerta.
Valor estadístico (presentación, 2026-12-18): Picks destaca con
filtro y etiqueta los picks de cuota >1,50 cuyo respaldo
(frecuencia 5/10/20 o proyección frente a línea) supera el listón
de la cuota («necesitas acertar» = 100/cuota; a 1,60, 62,5 %).
Es una forma de mirar primero lo que el usuario considera valor, no
una rebaja de puertas: si no pasa muestra, minutos, lesión,
frecuencia, banda de EV confirmado +5 % a +15 % y veto PropLine,
sigue en observación con su «No es alerta porque…», nunca como
alerta confirmada.
