# Auditoría probabilidad 2026-12-18 (tarde) — «se puede analizar mucho mejor»

El usuario no estaba contento: quiere alertas con mejores índices de
probabilidad. Tenía fundamento: el modelo de props ignoraba el
contexto que ya teníamos guardado.

## Diagnóstico con números

- **Contexto muerto**: el escaneo llamaba a la proyección sin rival,
  ritmo, localía ni descanso. Factores siempre 1,0 pese a tener
  DunkAPI (pace/def_rating 30 equipos) y gamelog con fechas.
- **Mezcla 50/50** temporada/reciente sin ponderar por exposición;
  minutos 50/50; sd bruta últimos 20 sin incertidumbre de rol.
- **Sobreconfianza en extremos**: lados prop cerrados con
  probabilidad >65 %: predicha 69,5 %, real 57,6 % (n=33).
  Overs rebotes brecha −5,9 pp (n=134), triples −7,0 pp (n=113);
  partidos correlacionados, no independientes.
- Alertas cerradas 5-3 en evaluaciones deduplicadas (n=8, ROI plano
  +8,8 %): **valor no demostrado**. «Cerca» n=52, ROI −5,9 %:
  bajar el listón sigue sin apoyo.
- CLV: 11 filas con foto, todas fútbol Serie A y negativas
  (−0,02 a −0,15); en props CLV sigue sin foto válida.

## Implementado: modelo props v2 (`bot/prop_model.py`)

- Tasa por minuto con decaimiento (vida media 8 partidos) encogida
  hacia temporada según minutos efectivos (prior 300 min).
- Minutos esperados EWMA 65/35 temporada; dispersión residual por
  minuto + incertidumbre de minutos (rol oscilante engorda cola).
- Contexto real encogido al 50 % y total capado ±7 %: ritmo de
  partido y defensa rival (DunkAPI foto ≤36 h; puntos/triples/PRA),
  localía ±0,5 %, descanso (B2B −1,5 %, ≥2 días +0,5 %) desde el
  último gamelog. Sin foto fresca, factor 1,0 declarado.
- Temperatura logit 0,92: probabilidades extremas menos extremas.
- Parsers guardan posición (ESPN) y localía histórica (gamelog).
- Fotos de contexto archivadas por día en `data/snapshots/`:
  sin as-of, aplicar la foto de hoy al pasado sería fuga.
- Umbrales de alerta intactos. En el fixture de tests, una alerta
  de asistencias bajó a «cerca» por calibración: eso es subir el
  listón donde el modelo prometía de más, no bajarlo.

## Backtest walk-forward (`python3 -m bot.prop_backtest`)

214 jugadores, 902 predicciones por mercado, línea sintética
media previa +,5, solo partidos anteriores. Sin cuotas: mide
probabilidad, no ROI.

| Mercado | Brier anterior | Brier v2 | Log-loss ant. | Log-loss v2 |
|---|---|---|---|---|
| Puntos | 0,2461 | 0,2473 | 0,6853 | 0,6877 |
| Rebotes | 0,2481 | **0,2459** | 0,6894 | **0,6848** |
| Asistencias | 0,2387 | 0,2402 | 0,6702 | 0,6734 |
| Triples | 0,2206 | **0,2191** | 0,6212 | **0,6177** |
| PRA | 0,2470 | 0,2476 | 0,6871 | 0,6882 |
| **Pooled** | 0,2401 | **0,2400** | 0,6706 | **0,6704** |

Lectura honesta: v2 mejora rebotes/triples (donde vivían las
alertas y el sesgo) y empeora ligeramente puntos/asistencias/PRA
sin contexto en el backtest (el contexto rival/ritmo no se puede
validar hacia atrás sin fuga; vale hacia adelante desde hoy con
las fotos archivadas). La frecuencia 20 sola es peor que ambos
(Brier pooled 0,2453): el índice de probabilidad no debe ser la
racha bruta.

## Fútbol

Backtest reproducido: validación 2026-27 log-loss 1X2 1,0209 vs
1,0711 media liga; totales/BTTS también bate, BTTS sobreestimado
+4,1 pp. En DB solo 9 partidos evaluados, 0 lados EV≥0 (máx
−0,71 %): el veto nunca se ejerció; problema = cobertura/precio.
Implementado arrastre de temporada anterior al 50 % (validación:
LL veto 2,4841→2,4705, 1X2 1,0209→0,9982, cobertura 65,8 %→
90,6 %), alias Inter Milano/Internazionale y veto en totales
0,5/4,5. Umbrales intactos; 1X2/hándicap solo sombra.

## Siguiente nivel medible

1. Defensa por posición Hoops Nightly normalizada por liga y cuota
   de minutos (hoy solo def_rating equipo), validada hacia
   adelante con snapshots.
2. Foto de cierre props T-60 (PulseScore/PropLine) para CLV real.
3. Reajuste por mercado cuando n cerrado por mercado ≥150 con
   partidos distintos; no tocar umbrales con n=8 alertas.
4. Cobertura fútbol/UEFA antes que más mercados.

Nada garantiza ganancias: margen de casa y vig juegan en contra.
