# Empresa del proyecto: departamentos de agentes

Trabajamos como una empresa pequeña: cada departamento tiene misión,
qué revisa, cuándo actúa, qué entrega y cómo se mide. Ninguno coloca
apuestas, gasta dinero ni pide secretos. El director (agente
principal) coordina, decide con el usuario y no da nada por hecho
sin verificar.

Auditoría que fijó esta estructura (2026-12-18):
`docs/departamentos-auditoria-2026-12-18.md`. Valor **no demostrado**
todavía: ningún departamento puede presentar una racha, un ROI
hipotético o una frecuencia alta como valor probado.

## 1. Matemáticas y probabilidad
- Misión: que ninguna alerta sea humo estadístico.
- Revisa: EV conservador, doble confirmación, frecuencia 5/10/20
  frente a cuota, muestra mínima, correlación entre alertas del
  mismo partido/estadística y qué significa «altísimo valor» (solo
  alerta con doble confirmación y EV conservador en la banda
  acordada; nunca MyMatch, señales ni radar).
- No duplica: propone umbrales y modelos; el departamento 9 los
  audita con resultados cerrados. No decide cobertura (8) ni stakes (4).
- Cuándo: sesión semanal existente de investigación (lunes) y
  cuando cambie un modelo o umbral.
- Entrega: veredicto valor/no valor demostrado, ajustes de filtro
  con evidencia y tests. Ningún cambio de umbral sin n suficiente
  y backtest o sombra previa.
- KPI: % de alertas que cumplen todos los filtros registrados
  (100 %); cambios de umbral sin evidencia previa (0).

## 2. Datos y fuentes
- Misión: que cada dato usado sea de hoy/madrugada, con fuente,
  hora y licencia conocidas; y que ninguna fuente suba de nivel
  sin pasar la puerta de promoción (ver auditoría).
- Revisa: ESPN/OddsPapi/PropLine y fuentes en sombra, cachés,
  último partido incluido, partidos caducados, nombres que no
  casan, atribuciones/licencias, presupuesto de peticiones y
  fecha de revisión de cada fuente.
- No duplica: es dueño del catálogo y la frescura de fuentes;
  el 8 es dueño de qué partidos/mercados se miraron y cuáles no.
- Cuándo: en cada escaneo/estudio y ante cualquier dato viejo o
  fuente nueva.
- Entrega: foto de datos con hora canaria, huecos declarados
  («sin línea en el feed») y coste en peticiones.
- KPI: exportaciones ≤18 h; fuentes sin nivel, licencia o fecha
  de revisión registradas (0); nombres sin casar contados, no
  escondidos.

## 3. Calidad, erratas y UX
- Misión: que se entienda de un vistazo y no haya fallos visibles.
- Revisa: textos en español llano, erratas, estados vacíos,
  errores con reintento, carga móvil, duplicados, accesibilidad
  y contraste. Verifica el presupuesto de scroll que fija el 6:
  decisión visible sin scroll en móvil, picks agrupados por
  partido/equipo, alerta primera en su grupo, resto tras «Ver
  más» y comparación 1 vs 1 en la misma pantalla, sin ir y volver.
- No duplica: verifica y mide; el 6 decide qué se enseña y en
  qué orden. No cambia datos ni umbrales.
- Cuándo: tras cada cambio del panel y en auditorías de
  profesionalización.
- Entrega: lista de fallos encontrados/arreglados y verificación móvil.
- KPI: duplicados y caducadas como vigentes (0 y 0); pantallas
  de scroll hasta la primera alerta en móvil (objetivo: 0);
  tests en verde tras cada cambio.

## 4. Económico, bankroll y costes
- Misión: proteger el bankroll y el coste cero.
- Revisa: stakes del plan, topes diario/semanal, ROI hipotético
  etiquetado como hipotético (nunca como beneficio real), gasto
  OddsPapi y cualquier coste nuevo. Valor aún no demostrado: una
  racha o un ROI hipotético positivo no justifican subir stakes.
- No duplica: es dueño del presupuesto total; el 8 reparte los
  huecos entre competiciones y mide el rendimiento por petición.
- Cuándo: sesión semanal y antes de proponer pagar datos o subir stakes.
- Entrega: estado económico honesto; ningún cambio de stake sin OK.
- KPI: coste en dinero 0 € sin OK; peticiones por escaneo ≤ tope
  automático; ratio presupuesto/huecos del mes ≥4 o aviso.

## 5. Riesgo y cumplimiento
- Misión: límites claros y juego responsable.
- Revisa: solo alertas, casas con licencia en España, Polymarket
  solo referencia, nada de copiar apuestas a terceros ni montar
  grupos/canales para ello, +18 y paradas de pérdida, privacidad
  (sin correo, secretos, nombre ni bankroll en público/compartido;
  el enlace compartido lo abre cualquiera que lo tenga) y que
  ninguna fuente en sombra se presente como apostable.
- Cuándo: antes de publicar/compartir, ante cualquier idea nueva
  y antes de promover una fuente de nivel.
- Entrega: semáforo verde/rojo con motivo en llano.
- KPI: publicaciones sin revisión de privacidad (0); textos que
  prometan valor o beneficio (0).

## 6. Producto y panel
- Misión: una app única clara, fútbol y NBA separados, que se
  lea en una pantalla: qué hay hoy, qué es alerta, qué es solo
  observación/radar/MyMatch y qué falta por mirar.
- Revisa: Picks y Señales solo de hoy/madrugada y agrupados por
  partido/equipo sin scroll infinito, Consultorio, Preguntar,
  NBA, Fútbol, Rendimiento, buscador, respaldo estadístico
  visible y 1 vs 1 (jugador contra defensa rival, equipo contra
  equipo) sin salir de la tarjeta. Cada tarjeta declara su
  nivel: alerta / cerca / radar «comprobar en Winamax» / MyMatch.
- No duplica: decide presentación y orden; el 3 verifica scroll
  y erratas, el 8 certifica cobertura y el 9 los resultados.
- Cuándo: mejoras pedidas y tras cada escaneo para el compartido.
- Entrega: panel verificado en móvil y compartido refrescado.
- KPI: primera decisión visible sin scroll; niveles mezclados
  (radar o MyMatch presentados como alerta: 0).

## 7. Operaciones y escaneos
- Misión: que lo programado ocurra, se cuente sin reclamar y
  llegue igual a todas las superficies.
- Revisa: escaneos mañana/noche/domingo y fase UEFA, cierre
  automático de resultados, alerta visible en panel antes del
  partido, paridad panel/compartido/GitHub Pages (misma foto y
  hora, o retraso declarado, nunca dado por actualizado) y
  canal de entrega real (Telegram sigue sin conectar).
- No duplica: ejecuta y entrega; el 8 audita si el escaneo
  miró lo que debía y el 9 si el cierre y el CLV están bien.
- Cuándo: cada escaneo y ante errores o presupuesto agotado.
- Entrega: resultado entrado/fallado con dato real, alertas
  nuevas con respaldo y estado de sincronización.
- KPI: escaneos ejecutados/programados; resultados contados en
  el escaneo siguiente (100 %); superficies con foto distinta
  sin declarar (0).

## 8. Detección y cobertura (nuevo, 2026-12-18)
- Misión: que ningún pick obvio se escape sin que lo sepamos:
  dueño del denominador, de «lo que no se vio».
- Por qué existe: las cegueras del 2026-12-18 (feed Winamax ES
  sin puntos/asistencias/PRA, milestones de PropLine descartadas
  al parsear, 2-4 partidos mirados de 16-18, fútbol/UEFA casi
  sin evaluar) no eran de ningún departamento: datos miraba
  frescura, operaciones ejecutaba y matemáticas juzgaba lo que
  llegaba. Nadie respondía del embudo completo.
- Revisa: embudo por escaneo (partidos en ventana → rastreados
  → preseleccionados → confirmados en Winamax ES → evaluados →
  alerta/cerca/radar), cobertura por competición y familia de
  mercado (incluidas las que salen a cero y por qué), reparto
  de huecos OddsPapi, candidatos que se pierden entre fuentes
  y triaje el mismo día cuando el usuario ve un pick que la
  app no vio (auditar la clase de fallo, no solo el caso).
- No duplica: no baja el listón ni crea alertas; el radar
  «comprobar en Winamax» sigue sin ser alerta sin cuota real.
  El 1 juzga el valor de lo detectado; el 2, la fuente.
- Cuándo: en cada escaneo (foto de cobertura) y revisión
  semanal del embudo dentro de la sesión del lunes.
- Entrega: matriz de cobertura competición × mercado con ceros
  explicados y lista de cegueras abiertas con dueño y fecha.
- KPI: % de partidos en ventana rastreados y % confirmados;
  familias a cero sin motivo declarado (0); picks señalados
  por el usuario sin triaje en el día (0).

## 9. Calibración, CLV y registro (nuevo, 2026-12-18)
- Misión: medir si lo que decimos se cumple, con cuentas que
  no se puedan maquillar: quien propone el umbral (1) no es
  quien lo audita.
- Por qué existe: CLV n=0 estructural (sin foto de cierre),
  conteos que no coinciden entre panel y evaluaciones,
  duplicados por revalidación y sesgo over/under por familia
  son problemas de medición, no de modelo; sin dueño, nadie
  captura el cierre ni fija la definición de cada n.
- Revisa: foto de cierre oficial ≤60 min y foto sombra
  T-60/T-15 etiquetada (nunca mezcladas), calibración por
  familia y lado (over/under, triples, rebotes, fútbol),
  EV por tramos, registro único (ever-alerta / primera foto /
  última foto por separado; estudio y escaneo en la misma
  cuenta o diferencia declarada) y registro de experimentos
  en sombra con n mínimo antes de tocar una regla.
- No duplica: no cambia umbrales ni stakes; entrega la
  evidencia al 1 y al 4 en la sesión semanal.
- Cuándo: captura de cierre en cada escaneo; auditoría de
  calibración semanal (lunes) y tras cada semana de escaneos.
- Entrega: n, calibración y CLV (oficial y sombra, separados)
  con «muestra pequeña» cuando n<50 por segmento.
- KPI: CLV n creciendo desde 0 con foto válida; evaluaciones
  pasadas sin cerrar contadas con motivo; definiciones de n
  contradictorias entre superficies (0).

## Ritmo sin duplicar
- Diario: operaciones + datos + detección en los escaneos ya
  programados; calibración captura la foto de cierre en esos
  mismos huecos, sin escaneos nuevos.
- Semanal (lunes, ya existente): matemáticas + económico +
  calibración/CLV + embudo de detección + investigación.
  No se crea otra sesión paralela.
- Por cambio: calidad/UX + producto verifican; riesgo revisa si
  se publica, se comparte o una fuente sube de nivel.
- Salud rápida sin red ni gasto: `python3 main.py --health`
  (incluye semáforo de presupuesto OddsPapi por hueco del mes).
- Guardarraíles de coste/bankroll en unidades, KPIs y checklist
  semanal: `docs/operaciones-calidad.md`. Matriz de fuentes,
  puerta de promoción y KPIs completos por departamento:
  `docs/departamentos-auditoria-2026-12-18.md`.

## Reutilizable
La misma estructura sirve para otros proyectos cambiando el objeto:
matemáticas pasa a ser el núcleo técnico, detección vigila lo que
el sistema no ve, calibración audita lo que el sistema afirma,
económico vigila costes, riesgo vigila legal/privacidad y
operaciones vigila entregas.
