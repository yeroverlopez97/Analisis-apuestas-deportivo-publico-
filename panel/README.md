# Panel de análisis deportivo (Muse)

El panel que usa el usuario —Picks de valor, Señales, Consultorio estadístico,
Preguntar, NBA (equipos y jugadores) y Partidos— es una **app interactiva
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
lectura para un amigo, con enlace público. No se actualiza sola: tras cada
escaneo se prepara refrescada y el usuario da el toque para republicar el
mismo enlace. Sin bankroll ni datos personales.

## Cómo cambiar el panel

Los cambios del panel se piden en Muse («mejora el panel…») y se verifican
en móvil antes de darlos por hechos. Desde GitHub se puede trabajar el bot
y este contrato; el fuente del panel no es editable desde aquí.
