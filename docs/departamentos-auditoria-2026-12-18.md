# Auditoría de departamentos y fuentes — 2026-12-18

Alcance: solo documentación. No se tocó código, panel ni GitHub.
Leído: `docs/departamentos.md` (7 departamentos),
`docs/operaciones-calidad.md`, `fuentes-informacion.md`,
`AUDITORIA-2026-12-18.md`, `INFORME-precision-2026-12-17.md` y la
configuración de fuentes de `config.json` (notas incluidas), más
las exportaciones `data/contexto-fuentes.json`,
`data/fuentes-sombra-extra.json`, `data/dunkapi-contexto.json`,
`data/pitchapi-contexto.json`, `data/auditoria-calibracion.json` y
`data/panel-rendimiento.json` como foto de estado.

Veredicto en llano: los 7 departamentos cubrían bien juzgar,
presentar y entregar, pero **nadie era dueño de lo que el sistema
no ve ni de si lo que afirma se cumple**. De ahí los dos
departamentos nuevos (8 Detección y cobertura; 9 Calibración, CLV
y registro). No se crea un departamento de fuentes: sería duplicar
al 2; lo que faltaba era una puerta de promoción y una matriz, que
quedan aquí. **Valor no demostrado**: alertas únicas cerradas 6-2
con intervalo amplio y CLV n=0 según la auditoría del 2026-12-18;
ninguna cifra de este documento debe leerse como promesa.

## 1. Huecos encontrados (evidencia → dueño)

| # | Hueco | Evidencia | Dueño tras la auditoría |
|---|---|---|---|
| H1 | Cegueras de mercado sin dueño: feed Winamax ES con 0 líneas de puntos/asistencias/PRA (418 rebotes + 360 triples evaluados, 0 del resto) | AUDITORIA-2026-12-18 | 8 Detección (matriz por familia, ceros explicados) |
| H2 | Candidatos perdidos entre fuentes: 21.610 outcomes milestone de PropLine descartados al parsear; consenso partido por variantes de nombre | AUDITORIA-2026-12-18 | 8 (embudo) + 2 (casado de nombres) |
| H3 | Cobertura de partidos baja y desigual: 2-4 de 16-18 por escaneo; fútbol 7 partidos/95 lados frente a NBA 14/709; Ligue 1 y UEFA 0 evaluados pese a estar en alcance | AUDITORIA + INFORME 2026-12-17 | 8 (reparto de huecos) + 4 (presupuesto total) |
| H4 | CLV n=0 estructural: sin foto de cierre ≤60 min no hay CLV; nadie tenía asignada la captura | INFORME 2026-12-17, auditoría calibración | 9 Calibración/CLV |
| H5 | Conteos contradictorios: panel 12 alertas/6-3 cerradas frente a evaluaciones n=7, 5-2; duplicados por revalidación; alertas de estudio fuera de la tabla | INFORME 2026-12-17, AUDITORIA-2026-12-18 | 9 (definición única de cada n) |
| H6 | Sesgo over/under sin seguimiento asignado: over triples predicho 48,9 %, real 37,0 % (n=81); techo EV >+15 % bloqueó 5 que entraron | AUDITORIA-2026-12-18 | 9 mide, 1 decide con n≥150-200 y sombra |
| H7 | Doble confirmación de props no independiente (modelo y frecuencia salen del mismo gamelog ESPN); confirmación externa PropLine solo propuesta | AUDITORIA-2026-12-18 | 1 (criterio) + 9 (experimento en sombra) |
| H8 | Fuentes sin gobierno: DunkAPI, Fantasy Premier League y Polymarket Gamma integradas en sombra pero sin entrada en `config.json`; sin nivel, fecha de revisión ni criterio de subida/bajada por fuente | config.json frente a exportaciones | 2 Datos y fuentes (catálogo + puerta, §4) |
| H9 | Scroll y 1 vs 1 sin medida: «sin scroll infinito» era deseo, no KPI; la comparación contra el rival existía pero enterrada | departamentos.md anterior, caso Edgecombe enterrado en rachas | 6 fija presupuesto, 3 lo verifica |
| H10 | Niveles mezclables: alerta / cerca / radar / MyMatch / señales pueden leerse como lo mismo; «altísimo valor» sin definición custodiada | AUDITORIA-2026-12-18 (radar no es alerta) | 6 (etiqueta) + 1 (definición) + 5 (texto) |
| H11 | Paridad entre superficies sin KPI: compartido y Pages son fotos que pueden ir por detrás sin declararse | operaciones-calidad.md | 7 Operaciones |
| H12 | Correlación no vigilada: varias alertas del mismo partido/estadística; MyMatch (estilo) frente a valor | AUDITORIA-2026-12-18 (tope 1-2 propuesto) | 1 + 4 |
| H13 | Fútbol/UEFA: modelo de goles solo veto suave y no validado entre ligas; lesiones de fútbol solo Premier (FPL); PitchAPI en sombra sin fecha de veredicto | config.json, INFORME 2026-12-17 | 2 + 1, veredicto en sesión semanal |
| H14 | Deuda de coherencia ya conocida: config conserva campos históricos (directo, The Odds API, DAZN Bet/YoSports, Telegram) que no describen la operación conectada | operaciones-calidad.md | 2 + 7; corregir texto, no tocar valores sin director |

## 2. Departamentos nuevos: justificación y límites

### 8. Detección y cobertura — sí, justificado
El fallo que el usuario detectó («muy verde») no fue de cálculo ni
de presentación: fue de **recall**. Con 7 departamentos, cada
ceguera caía entre tres sillas. El 8 es dueño del denominador:
partidos en ventana, rastreados, preseleccionados, confirmados,
evaluados y con qué resultado, por competición y familia.
Límites para no duplicar: no baja el listón, no crea alertas, no
juzga valor (1), no es dueño de la fuente (2) ni del presupuesto
total (4); sí reparte huecos y mide candidatos por petición.

### 9. Calibración, CLV y registro — sí, justificado
Separar quien propone umbrales (1) de quien los audita (9) es el
control básico para no autoengañarse con muestras pequeñas. Además
la captura de cierre es trabajo de cada escaneo, no de la sesión
semanal: sin dueño diario, CLV seguirá en n=0. Límites: no cambia
umbrales ni stakes; entrega evidencia con n y «muestra pequeña».

### Alternativas descartadas
- **Departamento de fuentes**: duplicaría al 2. Se resuelve con
  catálogo, matriz (§3) y puerta de promoción (§4) dentro del 2,
  con firma del 1 (criterio estadístico) y del 5 (licencia).
- **Departamento de fútbol y otro de NBA**: partiría matemáticas,
  detección y calibración por deporte y duplicaría sesiones. En su
  lugar, cada KPI de cobertura/calibración se corta por deporte y
  competición; si un deporte queda a cero, se ve en la matriz.
- **Departamento de MyMatch/rachas**: es estilo del usuario, no
  valor; lo custodian 6 (presentación y etiqueta honesta) y 1
  (cuota mínima/objetivo). Crear departamento propio inflaría su
  peso frente a las alertas.
- **Fusionar 3 Calidad con 6 Producto**: tentador por solape, pero
  la separación «6 decide, 3 verifica» es justo lo que hace
  medible el scroll. Se mantiene con fronteras escritas.

## 3. Matriz de fuentes: fiabilidad, frescura y uso

Niveles de uso: **A** = puede sostener una alerta (solo la cuota
real de Winamax ES y las referencias de partido acordadas);
**R** = referencia/confirmación, nunca apostable; **P** =
preselección/rastreo; **S** = sombra/contexto (no crea, no promueve
y no veta alertas hasta pasar la puerta de §4); **M** = manual.

| Fuente | Qué aporta | Fiabilidad / límites | Frescura exigida | Nivel |
|---|---|---|---|---|
| OddsPapi — Winamax ES | Única cuota apostable; props activas rebotes/triples | Alta en lo que trae; **ciega** en puntos/asistencias/PRA y props inactivas; prepartido, directo no incluido (403) | Foto del escaneo con hora; cuota sin hora no alerta | **A** |
| OddsPapi — Pinnacle | Referencia sharp de partido (peso 70 %) | Alta; una sola referencia no basta para alerta de partido | Misma foto que Winamax ES | **R** |
| OddsPapi — Polymarket | Referencia de partido (peso 30 %) | Media; solo referencia, sin licencia DGOJ en España, nunca apostar | Misma foto; desacuerdo con Pinnacle veta | **R** |
| PropLine | Rastreo NBA/fútbol, consenso no-vig, milestones N+ para radar y cuota mínima/objetivo | Media-alta como consenso (≥3 clústeres, vig milestone ~7 % medido); Winamax FR excluido, no es Winamax ES; tope propio 20 llamadas/día, caché 30 min sobre 1.000/día verificadas | Caché ≤30 min; candidato sin detalle guardado = pérdida contada por el 8 | **P/R en sombra** |
| ESPN NBA/fútbol/summary + gamelog | Estadísticas, frecuencia 5/10/20, lesiones, último partido, cierre de resultados, sede/alineación cerca del inicio | Media-alta en datos; API no oficial sin SLA; lesiones más gruesas que el informe oficial NBA; nombres que no casan = cierre pendiente | Gamelog debe incluir el último partido jugado; caché diaria declarada | **S** (soporte de cálculo, no cuota) |
| NBA oficial (CDN/Stats) | Ritmo/eficiencia oficiales | Alta en origen, pero 403/timeout desde este entorno: no se puede depender de ella | Solo si responde; ESPN es el respaldo real | **S** |
| PitchAPI | xG/xGOT tiro a tiro, alineaciones previstas/confirmadas, árbitro (cinco ligas y UEFA) | Media: servicio nuevo, sin SLA, no es feed licenciado para apuestas; 15.000/día verificadas | Contexto de la ventana de 36 h; medir 2-4 semanas contra ESPN antes de veredicto | **S** |
| DunkAPI | NBA: lesiones con hora, quintetos, ritmo/eficiencia | Media; 500 créditos/mes, foto 2026-12-17 con 474 restantes; sin entrada en config.json (H8) | Foto por escaneo o declarada vieja; no sustituye frescura ESPN | **S** |
| Fantasy Premier League | Disponibilidad Premier: duda/lesionado/sancionado, probabilidad de jugar | Media; JSON no documentado oficialmente; **solo Premier**, no extrapolar a otras ligas/UEFA | Caché 6 h declarada | **S** |
| Polymarket Gamma directo | Referencia NBA/fútbol con liquidez, auditoría de la referencia y futura foto de cierre sombra | Media; fail-closed por liquidez/ventana/precio; solo referencia | Ventana 72 h; cierre sombra etiquetado T-60/T-15, nunca CLV oficial | **S/R sombra** |
| Open-Meteo | Clima a la hora del partido de fútbol | Alta como previsión; CC BY 4.0, uso no comercial, atribución | Previsión de la ventana de 36 h | **S** |
| Hoops Menu / Hoops Nightly | Fatiga/viaje NBA; defensa contra G/F/C y minutos perdidos por bajas | Media; analítica derivada CC BY 4.0, no oficial | Foto de contexto por escaneo | **S** |
| OpenFootball / OpenLigaDB | Contraste calendario/resultados (cinco ligas / Bundesliga) | Media; comunitario, puede retrasarse; CC0 / ODbL | Contraste, nunca única fuente | **S** |
| Modelo de goles propio (Poisson/Dixon-Coles) | Segunda opinión en totales y ambos marcan | Veto suave tras backtest; no validado entre ligas (UEFA) | Recalibrar con resultados ESPN | **S** (veta a observación, no crea) |
| Radar «comprobar en Winamax» + rachas/MyMatch | Frecuencia 5/10/20 con cuota mínima justa y objetivo | Honesto si manda la probabilidad menor (frecuencia suavizada vs mercado conservador); MyMatch es estilo con EV estimado que puede ser negativo | Foto del día; sin cuota real de Winamax ES no hay alerta | **S** |
| Candidatas sin integrar (PulseScore, The Odds API, football-data.org, beyondELO) | Segunda referencia/CLV, Elo/estructura con licencia clara | Sin verificar en vivo aquí; necesitan clave gratuita del usuario por vía segura | — | **M** hasta integrar en sombra |
| Descartadas/manual (API-Football free sin temporada actual, Understat, WhoScored, FotMob/Sofascore, Transfermarkt, Basketball-Reference, Kalshi por términos) | Contraste humano puntual | Sin API/licencia clara para automatizar o sin temporada actual | Manual | **M** |

Reglas que la matriz hace explícitas:
1. Solo Winamax ES pone cuota apostable. Ninguna fuente en sombra
   crea, promueve o veta una alerta hasta pasar la puerta de §4.
2. Toda foto lleva hora canaria y edad; foto vieja se declara, no
   se disfraza de fresca.
3. Fuente sin entrada en el catálogo (nivel, licencia/atribución,
   límite, fecha de revisión) no se usa para decidir: hoy eso
   afecta a DunkAPI, FPL y Gamma (H8), que siguen en sombra.

## 4. Puerta de promoción de fuentes (sombra → uso real)

Una fuente sube de nivel solo si cumple todo, registrado por el 2
con firma del 1 y del 5, y con fecha de revisión:

1. **Licencia y coste**: uso permitido para alertas, atribución
   cumplida y coste 0 € o OK expreso. Sin scraping contra términos.
2. **Cobertura medida**: % de partidos/mercados en ventana que
   realmente trae, por competición, durante 2-4 semanas en sombra.
3. **Frescura medida**: edad típica y peor caso frente a la hora
   del partido; qué pasa cuando falla (fallo blando declarado).
4. **Acuerdo con la referencia**: contraste contra ESPN/Pinnacle/
   consenso según el caso; desacuerdos contados, no promediados.
5. **Efecto en sombra**: qué habría cambiado (vetos, confirmaciones)
   y con qué n; sin n suficiente no sube, aunque «parezca» buena.
6. **Bajada automática**: si deja de responder, cambia términos o
   su cobertura cae, vuelve a sombra sin esperar a la sesión semanal.

Aplicación inmediata propuesta (sin tocar código aquí): PropLine
como confirmación externa de props y Gamma como foto de cierre
sombra son las dos candidatas a medir primero, porque atacan H7 y
H4; PitchAPI y DunkAPI siguen en sombra hasta su veredicto fechado.

## 5. KPIs medibles por departamento

Objetivos operativos, no promesas de beneficio. «Bien» es el
guardarraíl; si no se cumple, se declara en el aviso del escaneo o
en la sesión del lunes, según la cadencia.

| Dept. | KPI (definición) | Bien | Cadencia / fuente |
|---|---|---|---|
| 1 Matemáticas | Alertas que cumplen todos los filtros registrados / alertas emitidas | 100 % | Cada escaneo / registro |
| 1 | Cambios de umbral sin n mínimo y sombra/backtest previos | 0 | Semanal |
| 1 | Alertas del mismo partido+estadística por escaneo | ≤2 o excepción razonada | Cada escaneo |
| 2 Datos/fuentes | Edad de exportaciones y foto de contexto | ≤18 h o aviso | Cada escaneo / `--health` |
| 2 | Fuentes en uso sin nivel, licencia o fecha de revisión | 0 (hoy: DunkAPI, FPL, Gamma por registrar) | Semanal / catálogo |
| 2 | Nombres sin casar y cierres pendientes por ese motivo | Contados con n y antigüedad | Cada escaneo |
| 3 Calidad/UX | Duplicados y caducadas como vigentes | 0 y 0 | Cada escaneo / `--health` |
| 3 | Pantallas de scroll hasta la primera alerta (móvil) | 0 | Tras cada cambio de panel |
| 3 | Tests | Todos OK | Tras cada cambio |
| 4 Económico | Coste en dinero sin OK | 0 € | Semanal |
| 4 | Peticiones OddsPapi por escaneo y ratio presupuesto/huecos | ≤ tope automático; ratio ≥4 o aviso | Cada escaneo / `--health` |
| 4 | ROI mostrado sin n o sin etiqueta «hipotético» | 0 | Antes de publicar |
| 5 Riesgo | Publicaciones sin revisión de privacidad; textos con promesa de valor | 0 y 0 | Antes de publicar |
| 6 Producto | Primera decisión visible sin scroll; 1 vs 1 dentro de la tarjeta | Sí / sí en móvil | Tras cada cambio |
| 6 | Radar/MyMatch/señales presentados como alerta o «altísimo valor» | 0 | Cada escaneo |
| 7 Operaciones | Escaneos ejecutados / programados (mañana, UEFA, noche, domingo) | 100 % o error contado | Diario |
| 7 | Resultados contados en el escaneo siguiente | 100 % | Cada escaneo |
| 7 | Superficies (panel/compartido/Pages) con foto distinta sin declarar | 0 | Tras cada escaneo |
| 8 Detección | Partidos en ventana rastreados / en ventana; confirmados en Winamax ES / preseleccionados | Declarado por escaneo; tendencia a la alza sin gastar más | Cada escaneo / embudo |
| 8 | Celdas competición × familia a cero sin motivo («sin línea en el feed», «sin hueco») | 0 sin motivo | Cada escaneo |
| 8 | Candidatos preseleccionados que se pierden sin detalle guardado | 0 o contados con causa | Cada escaneo |
| 8 | Picks vistos por el usuario y no por la app, con triaje el mismo día | 100 % triados; clase de fallo registrada | Por caso + semanal |
| 8 | Candidatos útiles por petición OddsPapi, por competición | Medido; reasignar huecos si una competición queda a cero con partidos en ventana | Semanal |
| 9 Calibración | CLV oficial n (foto ≤60 min) y CLV sombra n (T-60/T-15), separados | n creciendo desde 0; nunca mezclados | Cada escaneo / semanal |
| 9 | Calibración por familia y lado: acierto frente a probabilidad media, con n | Diferencia explicada; «muestra pequeña» si n<50 | Semanal |
| 9 | Evaluaciones pasadas sin cerrar, con motivo y antigüedad | Contadas; ninguna sin motivo | Cada escaneo |
| 9 | Definiciones de n contradictorias entre panel, rendimiento y auditoría | 0 (ever-alerta / primera / última foto por separado) | Semanal |
| 9 | Experimentos en sombra sin n mínimo ni fecha de veredicto | 0 | Semanal |

## 6. Picks de alto valor, scroll y 1 vs 1 (quién decide qué)

- **«Altísimo valor»** lo define el 1 (solo alerta con doble
  confirmación y EV conservador en la banda acordada), lo etiqueta
  el 6, lo audita el 9 por tramos de EV y lo vigila el 5 en textos.
  Radar, rachas, MyMatch y señales nunca llevan esa etiqueta.
- **Techo de EV**: que el tramo >+15 % bloqueara 5 que entraron no
  autoriza subirlo; el 9 lo mide con confirmación externa en sombra
  y el 1 decide con n suficiente.
- **Presupuesto de scroll** (6 decide, 3 verifica en móvil):
  veredicto y primera alerta sin scroll; agrupado por
  partido/equipo; alerta primera en su grupo; resto tras «Ver
  más»; cobertura y cegueras en una línea («mirados X de Y;
  puntos/asistencias sin línea en el feed: ver radar»).
- **1 vs 1** dentro de la tarjeta, sin pantalla nueva: jugador
  contra defensa rival por posición y equipo contra equipo, con
  frecuencia 5/10/20, último partido incluido y cuota
  mínima/objetivo cuando no haya cuota real. Si el dato 1 vs 1 no
  existe, se dice «sin dato», no se rellena.

## 7. Ritmo sin duplicar

| Cuándo | Quién actúa | Qué entrega (una sola vez) |
|---|---|---|
| Cada escaneo (mañana, fase UEFA, noche, domingo) | 7 ejecuta, 2 foto de fuentes, 8 embudo/cobertura, 9 foto de cierre y cierre de resultados | Un aviso: alertas con respaldo, cobertura y cegueras, resultados entrados/fallados, presupuesto y paridad de superficies |
| Estudio diario | 7 + 8 (preselección) | Informe; no registra alertas ni gasta fuera del tope |
| Lunes (sesión ya existente) | 1 + 4 + 9 + 8 + investigación; 2 trae catálogo de fuentes | Veredicto de valor, calibración/CLV, embudo semanal, veredictos de fuentes en sombra y una sola decisión pendiente como máximo |
| Por cambio de panel | 6 decide, 3 verifica scroll/erratas/tests | Panel móvil verificado |
| Antes de publicar/compartir o promover fuente | 5 semáforo, 2 catálogo, 1 criterio | Verde/rojo con motivo |
| Cuando el usuario ve un pick que la app no vio | 8 triaje el mismo día | Clase de fallo, si era valor o solo frecuencia, y arreglo de sistema o motivo honesto |

Sin sesiones nuevas: el 8 y el 9 trabajan dentro de los escaneos y
de la sesión del lunes que ya existen.

## 8. Orden de arreglo propuesto (decide el director)

1. Registrar DunkAPI, FPL y Gamma en el catálogo de fuentes con
   nivel, licencia y fecha de revisión (H8); declarar la matriz de
   cobertura competición × familia en cada escaneo (H1, H3).
2. Foto de cierre sombra T-60/T-15 etiquetada para que CLV deje de
   ser n=0 sin inventar cuota de Winamax ES (H4), y definición
   única de conteos (H5).
3. Confirmación externa PropLine en sombra para props (H7) y
   seguimiento over/under por familia hasta n≥150-200 (H6).
4. Reparto de huecos OddsPapi con mínimo para fútbol/UEFA cuando
   haya partidos en ventana, medido por candidatos/petición (H3).
5. Presupuesto de scroll y 1 vs 1 verificados en móvil con el KPI
   del §5 (H9, H10).

Nada de esto garantiza ganar dinero: el margen de la casa y el vig
juegan en contra. La mejora real es ver todas las líneas, juzgar
cada cuota contra una probabilidad honesta y medir sin maquillar.
