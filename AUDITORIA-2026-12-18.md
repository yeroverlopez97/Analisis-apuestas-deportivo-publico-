# Auditoría 2026-12-18 — «el sistema está muy verde» (caso Edgecombe)

el usuario detectó en Winamax VJ Edgecombe más de 2,5 asistencias, que hace
casi siempre, y la app no lo había señalado. Tenía razón en lo esencial.

## El dato

- Edgecombe +2,5 asistencias: **5/5, 10/10, 19/20**, media 20 = 5,2.
- El explorador de rachas sí lo tenía (prob. suavizada 84,4 %), pero
  enterrado, sin cuota mínima a comprobar y sin referencia de mercado.
- Mercado milestone de referencia (PropLine, 15 casas): mediana @1,224,
  implícita 81,7 %, justa ~76,4 %, conservadora ~74,3 %.
  **Cuota mínima justa ~1,35; objetivo +5 % EV ~1,41.**
  La frecuencia bruta (95 %) sobreestima: si Winamax paga 1,20, no hay
  valor aunque entre casi siempre. Sin saber la cuota que vio el usuario no
  se puede decir que era valor; sí que el sistema no le dio la herramienta
  para juzgarla en 5 segundos. Eso ya está arreglado (radar abajo).

## Por qué no lo detectó (tres cegueras)

1. **Feed Winamax ES incompleto**: en todos los snapshots, puntos,
   asistencias y PRA = 0 líneas vistas; solo rebotes y triples activos.
   Las líneas bajas/milestone existen en la app, no en el feed gratuito.
   Evaluaciones históricas: 418 rebotes + 360 triples, 0 del resto.
2. **PropLine ya traía las milestones y las tirábamos**: 21.610 outcomes
   N+ en la caché real, descartados al parsear (line_type va en el
   mercado, no en el outcome; y se exigía over/under). Además el consenso
   agrupaba por nombre y partía jugadores con variantes «(PHI)».
3. **Cobertura de partidos**: escaneos miran 2-4 partidos de 16-18 por
   presupuesto OddsPapi (133/250 restantes, ámbar). PropLine rastrea
   todos, pero solo ordenaba fixtures y tiraba el detalle del candidato.

## Arreglado hoy (sin bajar el listón, coste cero)

- Parser milestone PropLine (`milestone_reference`): N+ → línea N−0,5,
  ≥3 clústeres de precio, justa = implícita/1,07, conservadora /1,10
  (vig medido cruzando 248 grupos con consenso two-way de-vig).
- Consenso two-way: agrupado por `player_id`, line_type del mercado
  (main+alternate), suspendidos fuera.
- Radar «Comprobar en Winamax» en MyMatch/página: rachas fuertes de
  puntos/asistencias/PRA con frecuencia 5/10/20, cuota mínima justa y
  cuota objetivo (+5 % EV), mandando la probabilidad menor entre
  frecuencia suavizada y mercado conservador. No son alertas: sin cuota
  real de Winamax ES no hay doble confirmación.
- Rachas con cuota mínima/objetivo visibles en cada tarjeta.

## Precisión: lo que dicen los datos (muestra pequeña)

- Alertas únicas cerradas 6-2 (75 % vs 62,9 % predicho, IC95 ~41-93 %):
  **valor no demostrado**, CLV n=0 estructural.
- Sesgo triples: over predicho 48,9 %, real 37,0 % (n=81 líneas, 10
  partidos correlacionados). Unders espejo +12,1 % ROI en muestra.
  Calibración asimétrica solo en sombra hasta n≥150-200.
- «Cerca» que nunca alertó: ROI −1,7 %; el listón separa, bajarlo no
  tiene apoyo. EV conservador <+5 % bloqueado: −35,5 % ROI (bien).
- Techo EV conservador >+15 % bloqueó 5 que entraron todos: revisar con
  confirmación externa PropLine en sombra, no subir a ciegas.
- Doble confirmación de props no es independiente (modelo y frecuencia
  salen del mismo gamelog; encogido hacia la propia Winamax). Falta
  confirmación externa: consenso PropLine de-vig es la candidata.
- Minutos/lesión ciegos al lado: bloquean unders de rol bajo donde
  puede haber valor. Cambiar solo en sombra con n suficiente.
- Registro: alertas duplicadas por revalidación y alertas de estudio
  fuera de la tabla `alerts`; contar ever-alerta / primera foto /
  última foto por separado.

## Siguiente nivel (orden, sin prometer ganancias)

1. Confirmación externa PropLine en sombra para toda alerta prop y
   obligatoria en estudio para EV >+12 % y under 0,5 triples.
2. Foto de cierre sombra T-60/T-15 (Gamma/PropLine) etiquetada, para
   que CLV deje de ser n=0 sin inventar cuota Winamax.
3. Modelo props con rival/ritmo/localía/descanso (hoy factores = 1,0),
   sd escalada con minutos, submodelo intentos×% para triples.
4. Tope 1-2 alertas por partido/estadística (correlación).
5. Cobertura fútbol/UEFA: 0 alertas y EV máx −0,9 % en lo mirado; ahí
   no bloquea el umbral, falta mirar más partidos, no bajar el listón.

Nada de esto garantiza ganar dinero: el margen de la casa y el vig
milestone (~7 %) juegan en contra. La mejora real es ver todas las
líneas, juzgar cada cuota contra una probabilidad honesta y medir.
