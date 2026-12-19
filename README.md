# Análisis deportivo del usuario — bot de alertas + panel

## Qué hay en este repositorio y cómo trabajar desde GitHub

Este repo privado (`yeroverlopez97/analisis-apuestas-deportivas`) guarda el
**código del bot** completo: `main.py`, `bot/`, `tests/`, `config.json`,
`fuentes-informacion.md` y la documentación del panel en `panel/`.

- **Ejecutar el bot**: Python 3.10+, sin dependencias. Clona el repo y
  sigue «Ejecutarlo hoy» más abajo (`--demo`, tests, `--scan`, `--estudio`).
  Las claves (OddsPapi, PropLine, Telegram) nunca van en el repo: viven en el
  almacenamiento seguro de Muse / variables de entorno.
- **Trabajar desde GitHub**: puedes leer y editar el código del bot aquí.
  Ojo: los cambios hechos en Muse **no suben solos** a GitHub, y los
  hechos en GitHub tampoco bajan solos a Muse. Para sincronizar, pide en
  Muse «sube el proyecto a GitHub» (o avisa de qué cambiaste en GitHub
  para bajarlo). Cada subida es una foto verificada, sin cachés, sin base
  de datos, sin secretos y sin estudios con datos.
- **El panel no está como código**: es una app interactiva de Muse y su
  fuente no se puede exportar; en `panel/README.md` está qué hace, el
  contrato de datos bot → panel y cómo pedir cambios. La versión
  compartida para un amigo es una foto estática que se republica con el
  toque del usuario tras cada escaneo.
- **No se sincroniza**: `data/alerts.sqlite`, `data/panel-alertas.json`,
  cachés, estudios generados ni claves. Son datos vivos de Muse.

---

# Bot de análisis deportivo — prototipo de solo alertas

Sistema para el usuario: vigila cuotas de las **cinco grandes ligas y UEFA (Champions, Europa y Conference)**
(LaLiga, Premier League, Bundesliga, Serie A y Ligue 1) y la **NBA** en
**prepartido** (el plan gratuito de OddsPapi no incluye el directo: ver
«Limitaciones») y avisa cuando una cuota parece tener valor frente a la
referencia de mercado, con el respaldo estadístico visible.

**Lo que NO hace:** no coloca apuestas automáticamente, no se registra en
ningún servicio, no gasta dinero y no promete ganancias. Solo alerta y
registra, para medir si las señales tienen ventaja real antes de arriesgar
un euro.

Decisiones vigentes (2026-12-13, actualizadas el 2026-12-16):

- Modo **solo alertas**, a **coste cero**; nunca coloca apuestas.
- Competiciones: las cinco grandes ligas + Champions/Europa/Conference + NBA.
- **Prepartido conectado**; el directo era objetivo inicial pero el plan
  gratuito no lo incluye, así que no está cubierto.
- Casa vigilada: **solo Winamax ES** (decisión del 2026-12-16; DAZN Bet,
  YoSports y bet365 no se vigilan, ni en modo sombra). Pinnacle y
  Polymarket son solo referencias de precio.
- **Alertas por el chat de Muse**: Telegram sigue sin conectar (el token
  guardado fue rechazado repetidamente); no darlo por conectado ni pedir
  que se repita el pegado sin una vía nueva.
- Escaneos programados en Muse (fuera de este repo): mañana y noche, más
  el domingo por la tarde, en hora canaria; cada uno cierra resultados y
  cuenta si las alertas entraron o fallaron.

## Ejecutarlo hoy, sin clave ni registro

Solo necesita Python 3.10+ (sin dependencias externas, solo stdlib):

```bash
cd ~/workspace/bot-analisis-deportivo
python3 main.py --demo          # datos FICTICIOS etiquetados [DEMO]
python3 -m unittest discover -s tests -v
python3 main.py --budget-check  # coste en créditos del directo
python3 main.py --health        # salud sin red ni gasto: frescura, duplicados, caducadas, cobertura 5+5, respaldo, cierre, presupuesto
python3 main.py --fuentes-gratis # contexto gratuito en sombra: ESPN summary, clima, fatiga/defensa NBA, contrastes
python3 main.py --list-alerts   # alertas registradas en SQLite
```

El modo demo usa equipos inventados para probar la tubería completa
(de-vig → EV → alerta → registro). **Nunca son señales reales.**

## Cómo funciona

1. **Referencia justa**: se toma el consenso del mercado (mediana de cuotas
   entre casas) y se le quita el margen (*de-vig* proporcional) para
   estimar la probabilidad real de cada resultado.
2. **Detección de valor**: si una casa vigilada paga una cuota con valor
   esperado `EV = prob. justa × cuota − 1` igual o superior al umbral
   (por defecto **+3 %**, configurable en `config.json`), salta la alerta
   con partido, mercado, casa, cuota, probabilidad justa, cuota justa,
   EV y hora. (El camino histórico The Odds API añadía minuto y
   marcador en directo; el escaneo conectado es prepartido.)
3. **Registro y CLV**: cada alerta se guarda en SQLite
   (`data/alerts.sqlite`) con hueco para la cuota de cierre y el resultado.
   Al anotar el cierre se calcula el CLV (cuánto mejor fue la cuota
   alertada que la de cierre). Batir el cierre de forma sistemática es la
   métrica para validar el sistema:

   ```bash
   python3 main.py --close-alert 1 --closing-odds 1.95 --result won
   ```

Mercados configurados — fútbol: 1X2, más/menos 1,5/2,5/3,5 goles,
ambos marcan, hándicap asiático; NBA: ganador, hándicap de puntos,
total de puntos.
En la primera versión con datos reales solo se consulta `h2h` (1X2 /
ganador) para cuidar los créditos; el resto está en `config.json` listo
para ampliar.

### Mercados de jugador NBA (puntos, rebotes, asistencias…)

A petición del usuario (2026-12-13), la NBA añade mercados de jugador
**adicionales** a ganador/hándicap/total, configurados en
`config.json` → NBA → `player_markets`: puntos, rebotes, asistencias,
triples y puntos+rebotes+asistencias del jugador (más/menos).

El modelo vive en `bot/player_props.py` y es una **plantilla sin
validar**, no una predicción: estima la media del jugador desde su
producción reciente por minuto × minutos esperados, ajustada por ritmo
del partido, defensa del rival en esa estadística, local/visitante y
descanso (back-to-back penaliza); la dispersión sale de su desviación
reciente o de un coeficiente por defecto según la estadística. Con
aproximación normal (y empate posible si la línea es entera) calcula
P(más)/P(menos) y el EV frente a la cuota, alertando con el mismo
umbral del proyecto (+3 %). Supuestos y límites están documentados en
el propio módulo: no modela cambios de rol, bajas de compañeros,
faltas ni palizas, y los factores local/descanso no están calibrados.

Con datos reales, el escaneo OddsPapi (abajo) evalúa solo props
**activas de winamax.es** con medias de temporada de ESPN como
producción reciente y minutos esperados = media de minutos. Cobertura
verificada el 2026-12-13: irregular. En un partido las props solo
venían de Stake; en otro winamax.es traía rebotes/triples/tapones
pero casi todo **inactivo**, y en el escaneo real de prueba no vino
ninguna prop activa de Winamax. Es decir: líneas de jugador de
Winamax ES **sin confirmar de forma estable** en el feed gratuito; si
no vienen, el escaneo lo dice y no inventa líneas. Nunca se usan
props de otra casa como si fueran de Winamax.

### Frecuencia del jugador (hit-rate)

A petición del usuario, cada candidato lleva el contexto de
frecuencia: en cuántos de sus últimos 5/10/20 partidos superó la
línea (p. ej. «Superó 24,5 puntos en 15 de 20»), calculado del
gamelog público de ESPN sin clave, con caché diaria por jugador
(`bot/hit_rate.py`). Es contexto junto a proyección y EV, **no señal
única**: un hit-rate alto con cuota baja puede no tener valor, porque
la casa ya lo paga barato. Consulta manual verificada en vivo:

```bash
python3 main.py --player-hit-rate "Luka Doncic" --stat points --line 27.5
# Superó 27,5 puntos en 16 de 20 de sus últimos 20 partidos
python3 main.py --player-hit-rate "Luka Doncic" --stat pra --line 45.5
```

## Alertas por Telegram

Canal intentado: Telegram, **todavía sin conectar** (token rechazado
repetidamente por la vía segura; las alertas van por el chat de Muse).
El notificador (`bot/telegram.py`, solo stdlib)
envía cada alerta en español con competición, partido, mercado, casa,
cuota, probabilidad estimada, EV, cuota justa, fase (prepartido o directo
con minuto/marcador si aplica) y hora en **Atlantic/Canary**.

Sin token o sin `chat_id` funciona en **dry-run**: imprime en consola el
mensaje tal y como se enviaría y no envía nada real. Así se puede probar
hoy con `python3 main.py --demo`.

### Crear el bot y obtener el chat_id (lo hace el usuario)

El bot de Telegram existe, pero la conexión no quedó activada. No repetir
el pegado del token sin una vía nueva; estos pasos quedan como referencia
histórica de cómo se creó:

1. En Telegram, habla con **@BotFather** y envía `/newbot`. Te pedirá un
   nombre y un usuario terminado en `bot` (p. ej. `alertas_yerover_bot`).
2. BotFather te dará un **token**. Ese token es una contraseña:
   **no lo pegues en el chat** (ni aquí ni en ningún sitio), no va en el
   código ni en `config.json`. Se guardará de forma segura y el programa
   lo leerá de la variable de entorno `TELEGRAM_BOT_TOKEN`.
3. Abre tu bot nuevo en Telegram y envíale `/start` (un bot no puede
   escribirte hasta que tú le escribas primero).
4. Con el token ya en el entorno seguro, descubre tu `chat_id`:

   ```bash
   export TELEGRAM_BOT_TOKEN="..."   # solo en un entorno seguro, nunca en el chat
   python3 main.py --fetch-chat-ids
   ```

5. Guarda el `chat_id` en `config.json` (campo `telegram.chat_id`, no es
   secreto) o en la variable `TELEGRAM_CHAT_ID`. A partir de ahí, cada
   alerta se enviará a ese chat. Con `--no-telegram` se desactiva.

## El directo a coste cero: polling, no tiempo real (histórico, no cubierto)

> Sección histórica del camino The Odds API. Hoy el directo **no está
> cubierto**: el plan gratuito de OddsPapi devuelve 403 en partidos
> empezados y el escaneo conectado es prepartido.

Con coste cero el directo sería por **consultas periódicas (polling)**,
no tiempo real continuo. La frecuencia real dependerá de la clave/plan
de datos que se conecte.

La guarda de créditos (`bot/budget.py`) evita agotar el plan gratuito
(de referencia, 500 créditos/mes en The Odds API; verificar al
registrarse). Cada ronda cuesta aprox. competiciones × mercados ×
regiones créditos. Ejemplos (`python3 main.py --budget-check`):

- Consultar 1 competición en directo cada 5 minutos durante 2 h/día
  ya serían ~720 créditos/mes: más que todo el plan gratuito.
- Por eso la configuración trae tope diario (16 créditos) y mensual
  (500), intervalo configurable (`live.poll_interval_seconds`, 300 s por
  defecto) y la idea de consultar **solo competiciones con partidos en
  vivo**. La guarda bloquea la ronda si se pasaría del tope.

En la práctica, a coste cero el directo será selectivo: ratos concretos
y partidos concretos, no las 9 competiciones a la vez todo el día.

## Casas .es y cobertura: la parte honesta

La casa vigilada hoy es **solo Winamax ES** (2026-12-16). DAZN Bet y
YoSports quedan en `config.json` solo como aliases históricos del
camino The Odds API, sin vigilarse ni en modo sombra. El alias es exacto a
propósito: una cuota de «Winamax DE» o «Winamax FR» **no** se presenta
como si fuera la de Winamax .es.

Cobertura comprobada en buscador (diciembre 2026):

- **The Odds API** (gratuito, proveedor seleccionado): su lista EU
  muestra Winamax DE y Winamax FR, **sin Winamax ES ni DAZN Bet/YoSports
  a la vista**. A coste cero sirve para validar la lógica, el de-vig, el
  EV, el registro/CLV y la referencia o consenso de mercado, pero
  **puede no dar las cuotas exactas .es de las tres casas elegidas**.
  Si esas casas no vienen en la respuesta, simplemente no habrá alertas
  de ellas; el programa lo avisa y no inventa cuotas.
- **odds-api.io** (de pago): lista Winamax ES, DAZN Bet ES y YoSports ES
  entre sus casas españolas, con prepartido y en vivo. Es la vía
  probable para las cuotas exactas .es, pero **no es coste cero**.

El proveedor está abstraído en `bot/providers.py` (`demo`,
`the_odds_api`, `odds_api_io`) para poder cambiarlo sin tocar la lógica.
El cliente de odds-api.io **no está implementado** a propósito: requiere
clave de pago y una decisión expresa de gastar. Alternativa sin gastar:
comprobación manual de la cuota .es cuando salte una señal de referencia.

**No se promete cobertura gratuita de Winamax ES, DAZN Bet ES ni
YoSports ES.** Eso depende del proveedor que se acabe conectando.

## Fuentes conectadas (2026-12-13)

### NBA oficial, sin clave (`bot/nba_official.py`)

Cliente stdlib de los endpoints públicos de la liga (CDN + NBA Stats).
**No es una API oficial soportada**: sin SLA, puede cambiar o bloquear
IP de cloud sin aviso; los fallos salen como error claro, sin reintentos
en bucle. Estadísticas y calendario se cachean a diario en
`data/cache/nba/` para no martillear el servicio.

```bash
python3 main.py --nba-test          # marcador de hoy (solo lectura)
python3 main.py --nba-teams         # ritmo, ORtg, DRtg, neto por equipo
python3 main.py --nba-players       # minutos y medias pts/reb/ast/triples
python3 main.py --nba-injury-report # URL del PDF oficial de lesiones
```

El informe de lesiones se publica como PDFs fechados enlazados desde
`official.nba.com/nba-injury-report-<temporada>-season/` (sin JSON
público); el cliente localiza el PDF más reciente, pero **parsearlo
queda como hueco** (stdlib no trae lector PDF fiable).

**Verificado el 2026-12-13:** desde este entorno la NBA oficial
devuelve **HTTP 403** en el CDN y **timeout** en Stats, así que ESPN
actúa de respaldo automático (abajo). No se insiste en bucle contra
nba.com.

### ESPN, respaldo NBA sin clave (`bot/espn_nba.py`)

API pública **no oficial** de ESPN (la de su web): sin clave ni
registro, verificada OK el 2026-12-13 en marcador, clasificación,
lesiones, estadísticas de equipo y medias de jugadores. Puede cambiar
o bloquear sin aviso. Datos lentos con caché diaria en
`data/cache/espn-nba/`; el marcador va sin caché.

Fallback automático (`NbaWithEspnFallback`): se intenta primero la
NBA oficial y, si falla con 403/timeout, responde ESPN; la salida
siempre registra la fuente (`Fuente: NBA oficial` o
`Fuente: ESPN (respaldo)`). Matices honestos del respaldo: las medias
de jugador ESPN son de temporada (no últimos N partidos) y el resumen
de equipos cae a clasificación V-D, sin ritmo ni ratings.

```bash
python3 main.py --nba-test          # marcador: oficial -> ESPN si falla
python3 main.py --nba-standings     # clasificación (ESPN)
python3 main.py --nba-injuries      # lesiones por jugador (ESPN)
python3 main.py --nba-players       # medias: oficial -> ESPN si falla
python3 main.py --nba-teams         # ritmo/ratings -> clasificación ESPN
python3 main.py --nba-injury-report # PDF oficial -> lista ESPN si falla
```

### OddsPapi conectado: escaneo real (`bot/oddspapi.py`, `bot/oddspapi_scan.py`)

Clave gratuita guardada por la vía segura como conexión
`custom.odds-papi` (host `api.oddspapi.io`, query_param `apiKey`;
respaldo: variable `ODDSPAPI_API_KEY`; nunca en código, config, logs
ni chat). Guarda mensual en SQLite de 250 peticiones.

Verificado en vivo el 2026-12-13: catálogo de 326 casas con
`winamax.es`; un `/odds` prepartido trae winamax.es y pinnacle en la
misma respuesta; los partidos ya empezados devuelven **HTTP 403**:
el directo **no está incluido** en el plan gratuito (se salta el
partido, sin reintentar en bucle). DAZN Bet y YoSports no están en
este catálogo.

```bash
python3 main.py --oddspapi-check  # presupuesto y catálogo/winamax.es
python3 main.py --scan            # 9 competiciones, ventana 48 h
python3 main.py --scan --competition nba --scan-max-fixtures 3
```

El escaneo descubre con caché local (`data/cache/oddspapi/catalog.json`,
TTL 30 días) los tournamentId de las 9 competiciones (LaLiga 8,
Premier League 17, Bundesliga 35, Serie A 23, Ligue 1 34, NBA 132) y
el mapeo de mercados útiles (~1.200 de ~74.000); el catálogo no se
pide en cada escaneo. Los fixtures se piden **por deporte**
(`/fixtures?sportId=10/11`, verificado en vivo el 2026-12-13 que
devuelve `tournamentId` en cada fixture para filtrar localmente las
9 competiciones): 2 peticiones en vez de 6. La lista de fixtures se
cachea 6 h (`data/cache/oddspapi/fixtures.json`), así que el segundo
escaneo del día reutiliza la lista y gasta solo en `/odds`.
Objetivo: **≤6 peticiones por escaneo** (2 fixtures + hasta 4 odds;
con caché, hasta 6 odds). Cálculo mensual honesto: 250 peticiones
a 2 escaneos/día dan ~4 por escaneo en un mes completo
(250/30/2 = 4,16), no 12/día todo el mes; por eso hay un **tope
automático** que reparte el presupuesto restante entre los escaneos
que quedan del mes y degrada los partidos por escaneo cuando hace
falta (con `--scan-max-requests` manual se salta el tope). Después:
fixtures no empezados con cuotas en la ventana (48 h por defecto,
elegidos con el reparto equilibrado de la fase 2, ver abajo) y
`/odds` por partido comparando
**winamax.es contra Pinnacle + Polymarket** como
referencias sharp combinadas (mejora 3 del departamento,
2026-12-13: de-vig **Shin** de cada referencia y media ponderada
**Pinnacle 70 % / Polymarket 30 %**, configurable en
`config.json` → `data_sources.oddspapi.scan.reference_weights` y
`devig_method`; si falta una, se sigue con la otra renormalizada y
la alerta dice referencias y pesos). Antes era mediana a partes
iguales con de-vig proporcional, que sobreestima longshots y daba
a Polymarket el mismo voto que a Pinnacle. Polymarket es **solo referencia informativa**, nunca casa
donde apostar: en España no tiene licencia DGOJ y tiene
expediente/bloqueo cautelar en 2026.

Mercados comparados (misma línea en ambas casas): fútbol 1X2,
más/menos 1,5/2,5/3,5 goles, ambos marcan y hándicap asiático
(línea principal .5); NBA ganador, hándicap y total de puntos
(línea principal .5). Los totales 1,5 y 3,5 salen del mismo
payload `/odds` que el 2,5: **cero peticiones OddsPapi extra**.
Como varias líneas de goles son en gran parte la misma señal,
alerta **máximo una selección por familia de mercado y partido**
(la de mayor calidad); el resto queda registrado como evaluado.
Alertas a SQLite e impresión; Telegram solo si hay token/chat_id,
si no dry-run claro. La salida reporta partidos mirados,
peticiones gastadas y presupuesto restante.

Prueba real acotada (2026-12-13): escaneo NBA de 3 partidos, 7
peticiones (descubrimiento + fixtures + 3 odds), presupuesto
22→29/250, **cero alertas** sobre el umbral y sin props activas de
Winamax en esos partidos. Es un resultado válido: la mayoría de
escaneos no encontrarán valor del +3 % contra referencias sharp.

### PropLine conectado: rastreo gratuito de preselección (`bot/propline.py`)

Clave gratuita guardada por la vía segura como conexión
`custom.propline` (host `api.prop-line.com`, header `X-API-Key`;
nunca en código, config, logs ni chat). Plan gratuito verificado el
2026-12-16: **1.000 peticiones/día**. El bot se autoimpone un tope
conservador de **20 llamadas/día** y caché de 30 minutos por deporte.

Cada escaneo/estudio rastrea con **una llamada por deporte** todos
los partidos NBA de la ventana (props de puntos, rebotes,
asistencias, triples y PRA) y los de las cinco ligas (1X2 y totales
1,5/2,5/3,5), calcula un **consenso no-vig entre casas
tradicionales** (fuera DFS pick'em, exchanges y el Winamax francés,
que no trae props NBA ni es Winamax ES; fuera también libros con
cobertura testimonial) y ordena los partidos por candidatos
desalineados frente a ese consenso. OddsPapi se gasta después solo
confirmando la **cuota real de Winamax ES** en los partidos
elegidos, dentro del mismo tope de presupuesto de siempre y
respetando inminentes (≤6 h) y reparto por competición.

Límite honesto: PropLine es **referencia de mercado, no cuota
apostable en España**. Nunca crea alertas ni baja umbrales: la
doble confirmación (Winamax ES + referencia sharp / frecuencia)
sigue mandando. Si PropLine falla, el escaneo sigue como antes
(fallo blando). La salida del escaneo/estudio reporta partidos
rastreados, candidatos top de rastreo y partidos confirmados con
OddsPapi. Prueba real 2026-12-16: 6 llamadas PropLine rastrearon
los 13 partidos NBA de la madrugada (antes se miraban 3-4 con
OddsPapi) más el fútbol en ventana de 48 h; gasto OddsPapi cero.

### Confirmación externa PropLine: sombra y veto (2026-12-18)

La doble confirmación de props (modelo + frecuencia) sale del mismo
gamelog, así que el consenso PropLine del **mismo payload ya
rastreado (cero llamadas extra: consenso two-way de-vig de todas
las líneas en `consensus_reference` y milestones N+) clasifica cada
prop evaluada (`bot/shadow_confirmation.py`): veredicto
confirma / no confirma / contradice / sin referencia, EV externo
conservador contra la cuota real de Winamax ES y estado hipotético
si la confirmación externa fuera obligatoria. La clasificación en
sí es en sombra y nunca promueve una «cerca» a alerta; pero desde
la integración de PulseScore el escáner sí aplica un **veto real**:
si una prop ya era ALERTA por modelo+frecuencia y PropLine la
contradice (EV externo < −3 %), baja a observación con ese bloqueo
visible. Sin referencia PropLine suficiente no hay veto. Una
«cerca» bloqueada solo por el techo de EV con respaldo externo
queda como candidata a revisión en sombra. Casos marcados de confirmación obligatoria en
estudio: EV conservador >+12 % y under 0,5 triples. El mismo módulo
da señales de equipo con frecuencia 5/10/20, probabilidad suavizada
y cuota mínima justa/objetivo (contexto para comprobar en Winamax,
no alerta). La auditoría de calibración declara siempre las 8
competiciones de fútbol, las 5 props NBA y las familias de partido
también a cero (ciego/no mirado visible, no ausente) y calibra por
mercado y lado (over/under) y por deporte+familia.

### Modo estudio (`--estudio`)

Para analizar partidos como en Props.Cash/Outlier, pero con las
cuotas reales de Winamax ES:

```bash
python3 main.py --estudio                     # próximos 36 h, 9 competiciones
python3 main.py --estudio --competition nba   # solo NBA
python3 main.py --estudio --estudio-horas 24 --estudio-max-fixtures 4
```

Genera un informe en español (hora canaria) con el EV de **cada**
selección comparable, ordenado por calidad/precisión (ver abajo):
fútbol 1X2, más/menos 1,5/2,5/3,5 goles y ambos marcan; NBA
ganador, hándicap y
total, más las props activas de Winamax ES con línea, cuota,
proyección del modelo y frecuencia últimos 5/10/20, y las lesiones
NBA de ESPN (caché diaria, sin coste OddsPapi). Los partidos se
reparten entre competiciones para mezclar fútbol y NBA. Marcado:
🔔 **ALERTA** solo con EV ≥ +3 % **y doble confirmación** (ver
«Precisión de picks»), «cerca» si queda en observación (**solo
contexto, no recomendación**) y «sin valor» si es negativo. El informe se imprime y se guarda en
`estudios/AAAA-MM-DD-HHMM.md`. Respeta siempre el tope automático
de presupuesto y reutiliza la caché de fixtures; no envía
alertas ni Telegram y nunca apuesta, pero **sí registra las
selecciones evaluadas** (ver «Registro completo» abajo). Si Winamax no trae
props activas, lo dice y recuerda el estudio manual de frecuencia
(`--player-hit-rate`).

El estudio incluye además la sección **«Combinadas dobles
>1,50»** (pedido por el usuario el 2026-12-13: busca cuotas por
encima de 1,50 y no le importa combinar dos partidos si la
estadística es muy favorable). Son pares de selecciones de
**partidos distintos** (nunca del mismo: estarían correlacionadas
y el cálculo dejaría de ser válido), cada pata con probabilidad
justa ≥ 65 % y cuota total de Winamax por encima de 1,50,
ordenadas por EV combinado (probabilidad conjunta = producto de
probabilidades justas; EV = probabilidad conjunta × cuota total
− 1), con cada pata, cuota total, probabilidad conjunta y el
mismo marcado alerta / cerca / sin valor. Si ninguna llega a EV
positivo, lo dice y muestra la mejor aunque sea negativa. Aviso
que lleva el propio informe: combinar multiplica también el
margen de la casa, así que una combinada solo tiene valor si las
patas ya están bien pagadas por separado; cuota alta no significa
buena apuesta. Filtros configurables en `config.json`
(sección `combinadas`). En el escaneo de alertas (`--scan`) la
misma lógica se reutiliza sin gastar peticiones extra: la mejor
combinada, solo si es ALERTA con el criterio de precisión (patas
sólidas y con doble confirmación por sí solas y EV combinado sobre
el umbral), entra como una
alerta registrada más (identificada como «Combinada doble», una
por escaneo), sin cambiar el contrato de aviso de los escaneos
programados.

### Combinadas MyMatch mismo partido (`--mymatch`, 2026-12-16)

Estilo MyMatch de Winamax: 3-5 patas del **mismo partido NBA** con
líneas bajas de logro solo de puntos, rebotes o asistencias
simples, una pata por jugador, porcentajes muy altos aunque la cuota sea
baja y cuota total objetivo >1,50.

```bash
python3 main.py --mymatch   # ESPN gratis, sin gasto OddsPapi
```

Ventana hoy 00:00 a mañana 07:00 hora canaria, solo partidos sin
empezar. Una pata exige frecuencia ≥85 % en últimos 20 y ≥80 % en
últimos 10 (muestra ≥18, gamelog ESPN), minutos de rotación y sin
parte de lesión ESPN; si un partido no da patas a ese nivel, no se
fuerza. La probabilidad de cada pata va suavizada (prior Beta hacia
80 %, mezcla 20/10: 20/20 no es 100 %) y la conjunta descuenta la
correlación del mismo partido sobre el producto, con rango
conservador y pata débil señalada (`bot/mymatch.py`, umbrales en
`config.json` → `mymatch`). Exporta `data/mymatch.json` (foto que
caduca al empezar cada partido; también va en la pestaña MyMatch de
la página de GitHub Pages).

Compatibilidad conservadora (2026-12-16): Winamax solo garantiza
puntos/rebotes/asistencias en baloncesto y retira selecciones
contradictorias; una pata puntos+rebotes+asistencias no se deja montar
con puntos/rebotes de otros jugadores, así que PRA queda fuera de
MyMatch y también triples (no garantizado como familia combinable y
subconjunto de puntos). Si al montar desaparece una pata, no vale.

Escalones exactos Winamax: puntos 4,5/9,5/14,5/19,5/24,5... (de 5
en 5); rebotes y asistencias 2,5/4,5/6,5/9,5/12,5/14,5. Nunca
líneas intermedias inventadas.

La cuota MyMatch de Winamax **no viene en el feed y no se inventa**:
cada candidata lleva su cuota mínima justa
(1/probabilidad conjunta conservadora) y solo tendría sentido si
Winamax ofrece ≥ esa cuota y >1,50, comprobado a mano con las líneas
exactas o el logro inferior. Solo análisis: no coloca apuestas, no
registra apuestas de nadie y no es una alerta con doble confirmación.

## Precisión de picks (doble confirmación)

Pedido por el usuario el 2026-12-13 («las alertas no terminan de ser
precisas»). Antes bastaba EV ≥ +3 % para decir ALERTA, y el modelo
de props NBA —sin validar— producía EV de +20/+45 % que
encabezaban el ranking: en el estudio del 2026-12-13 15:12 hubo 6
props ALERTA y en 5 la frecuencia reciente contradecía el pick o
era una cuota larga (Queta +0,5 triples @ 4,20, EV modelo +44,7 %
con frecuencia 7/20). Ahora `bot/precision.py` clasifica cada pick
con nivel, confianza (alta/media/baja) y motivo en español llano;
el ranking ordena por calidad (nivel + EV capado al 12 %), no por
EV bruto. Reglas (configurables en `config.json` → `precision`):

- **Partido**: ALERTA exige EV sobre el umbral y referencias sharp
  de acuerdo (Pinnacle y Polymarket no pueden discrepar más de 5
  puntos de probabilidad; con una sola referencia nunca ALERTA, desde la sesión del departamento del 2026-12-14).
  Cuotas <1,25 o >3,20 y partidos que empiezan en <20 min bajan a
  «cerca» (observación).
- **Prop NBA**: ALERTA exige doble confirmación — EV del modelo
  ≥ +8 % **y** frecuencia últimos 20 que supere la probabilidad
  implícita de la cuota en +5 puntos, sin contradicción en los
  últimos 10, muestra ≥15 partidos, minutos medios ≥18 y cuota
  entre 1,40 y 2,20, EV conservador entre +5 % y +15 %, margen de frecuencia +8 puntos, muestra ≥18 y minutos ≥20 (endurecido el 2026-12-14). Sin datos de frecuencia, nunca ALERTA.
  Mejora 2 del departamento (2026-12-13): el modelo ya no infla —
  proyección temporada+forma reciente del gamelog ESPN, dispersión
  realista (CV por estadística, suelo Poisson √media, binomial
  negativa discreta en rebotes/asistencias/triples en vez de
  normal), minutos recientes encogidos hacia la temporada con
  descuento si el jugador está tocado (Out/Doubtful veta), y
  probabilidad encogida hacia la frecuencia suavizada y la
  probabilidad justa del propio mercado de la prop. El **EV
  conservador** (menor entre modelo encogido y frecuencia
  suavizada Beta) es el principal y debe superar +3 % para
  ALERTA. Reclasificando el estudio del 2026-12-13 con la tabla
  guardada: de 6 ALERTA antiguas queda 1 (Mikel Brown, menos de
  2,5 rebotes @ 1,62, EV conservador +8,5 % en vez de +20,6 %;
  Queta pasa de +44,7 % a ~+17 % y queda en observación por cuota
  larga). El panel ya mostraba el EV conservador como principal y
  la etiqueta de referencia ahora incluye los pesos, sin cambios
  de formato que rompan el panel.
- **Combinada doble**: ALERTA solo si cada pata tiene valor por sí
  sola (EV individual ≥ +1 %) y EV combinado ≥ +4 %, y además cada
  pata pasa la misma doble confirmación que en solitario (Pinnacle
  y Polymarket de acuerdo, partido no inminente, sin veto del
  modelo de goles; auditoría 2026-12-16). Una pata bloqueada en
  solitario no se rescata combinando: la combinada baja a «cerca»
  con el motivo por pata. La cuota corta por pata no bloquea,
  porque juntar dos patas probables hasta superar 1,50 es justo
  el sentido de la combinada.

En `--scan` solo entran como alertas registradas las que pasan la
doble confirmación; el resto no se avisa. Esto reduce el número
de alertas a propósito: menos ruido, picks más precisos. Sigue
sin colocar apuestas.

## Registro completo de selecciones evaluadas

Desde la primera fase de mejora de fútbol (2026-12-13), escaneo y
estudio guardan en SQLite (`data/alerts.sqlite`, tabla
`evaluations`) **todas** las selecciones evaluadas, alerten o no:
fixture, liga, deporte, mercado y familia, selección, cuota
Winamax, cuota de cada referencia por separado (Pinnacle y
Polymarket en JSON; en props NBA no hay referencia sharp y consta
«modelo + frecuencia»), probabilidad justa, EV, clasificación
(alerta/cerca/sin valor), confianza, motivo, calidad y minutos al
inicio. Sin este registro no se puede medir calibración ni CLV sin
sesgo de selección: mirar solo las alertas esconde los falsos
positivos y negativos. La tabla `alerts` sigue siendo solo lo
avisado, y ahora también persiste confianza/motivo/calidad (antes
se calculaban pero no se guardaban; migración automática sobre la
base existente, sin perder filas).

Dedupe: una fila por fixture + mercado + selección + **ventana**
(banda de minutos al inicio: >24 h, 12-24, 6-12, 3-6, 1-3, <1 h).
Re-escanear dentro de la misma banda no infla el registro; al
acercarse el partido se guarda una foto nueva, que es la que
permitirá seguir la cuota hacia el cierre. El estudio registra
igual que el escaneo, pero sigue sin enviar alertas.

## Modelo de goles en sombra y ESPN fútbol

El fútbol solo comparaba precios contra la referencia, sin
probabilidad propia (la NBA sí tiene modelo/frecuencia). Primera
fase, sin conectar nada a las alertas:

- `bot/football_model.py`: núcleo puro Poisson + corrección
  Dixon-Coles. Desde los goles esperados de cada equipo produce
  una matriz de marcadores coherente y las probabilidades de 1X2,
  totales con línea ,5, ambos marcan y hándicap asiático ,5. **En sombra**:
  no cambia clasificaciones ni umbrales hasta tener datos de
  resultados/forma y calibración que lo respalden. No promete
  valor.
- `bot/espn_football.py`: cliente ESPN fútbol **sin clave**,
  verificado en vivo el 2026-12-13 en las cinco ligas (marcador,
  resultados por fecha y clasificación con goles a favor/en
  contra, HTTP 200 en `esp.1`/`eng.1`/`ger.1`/`ita.1`/`fra.1`).
  API no oficial, con caché diaria, igual que ESPN NBA. La
  clasificación no trae cadena de forma; la forma saldrá de
  resultados por fecha y los goles por partido alimentarán los
  goles esperados cuando el modelo salga de sombra.
- football-data.org y API-Football requerirían crear una clave
  gratuita nueva: es decisión del usuario y **no se ha creado
  ninguna cuenta ni clave** en esta fase.

## Segunda fase de fútbol: backtest, veto del modelo y cierre (2026-12-13)

Picks de fútbol más ajustados, con evidencia antes de tocar alertas:

- `bot/football_backtest.py` + `python3 main.py --football-backtest`:
  backtest *walk-forward* del modelo de goles contra resultados
  reales ESPN (sin clave, sin gasto OddsPapi). Cada partido se
  predice solo con los anteriores de su liga/temporada (ataque/
  defensa con encogimiento hacia la media de la liga); parámetros
  elegidos por rejilla en 2025-26 (1.511 partidos predichos:
  k=20, rho=-0,10) y validados fuera de muestra en la 2026-27 en
  curso (456 partidos predichos de 697 jugados). Log-loss en
  validación (menor = mejor): 1X2 modelo 1,0211 vs media de liga
  1,0713; más de 2,5 goles 0,6660 vs 0,6831; ambos marcan 0,6873
  vs 0,6939. Acierto del favorito 1X2: 50,2 % vs 45,4 %.
  Calibración: totales bien (error ~2 puntos por decil), ambos
  marcan sobreestimado unos 3-5 puntos. Esto mide calibración
  contra resultados, **no valor contra cuotas**: sin cuotas
  históricas no hay EV demostrado.
- `bot/football_shadow.py`: con esa evidencia, el modelo entra
  solo como **segunda confirmación/veto suave** en totales y
  ambos marcan. Si su probabilidad queda muy por debajo de la que
  exige la cuota (margen `football_model_veto_margin`, 8 puntos),
  la alerta baja a observación con el motivo a la vista. Nunca
  crea ni promueve alertas: la señal sigue siendo el EV contra
  Pinnacle+Polymarket. Si ESPN falla o los equipos no casan entre
  OddsPapi y ESPN, no veta nada (fallo abierto). Se apaga con
  `football_model.enabled=false` en `config.json`.
- Cierre de evaluaciones: `python3 main.py
  --close-football-evaluations` casa las selecciones de fútbol
  registradas con el marcador real ESPN (por competición y
  equipos, tolerando nombres distintos), guarda resultado y
  marcador final, y muestra la calibración de lo cerrado
  (probabilidad media vs acierto, EV medio y ROI por unidad, por
  familia y estado). La cuota de cierre/CLV no se inventa: saldrá
  de la última foto prepartido del registro. A 2026-12-13 aún no
  había selecciones cerradas: hacen falta partidos jugados tras
  el registro, y del orden de 50-100 cerradas por segmento para
  concluir algo (criterio del departamento de investigación).
- ESPN por temporada: `season_matches` pide los dos años
  naturales que abarca una temporada europea y filtra por
  `season.year` (verificado en vivo el 2026-12-13 en las cinco
  ligas, caché diaria).

Pendiente de esta línea: reajustar parámetros al cerrar la
2026-27 y validar en la siguiente; revisar si el veto mejora la
calibración de las alertas cuando haya 50+ cerradas; corregir la
sobreestimación de ambos marcan si se confirma con más muestra.

## Conectar datos reales (clave gratuita)

Nadie se ha registrado en ningún sitio para construir esto. Cuando el
usuario quiera, el paso es suyo:

1. Crear cuenta gratuita en The Odds API y obtener la clave
   (verificar créditos y condiciones vigentes en ese momento).
2. Exportarla como variable de entorno (nunca pegarla en `config.json`
   ni en el código):

   ```bash
   export ODDS_API_KEY="tu-clave"
   python3 main.py        # una ronda prepartido + directo, con guarda de créditos
   ```

3. Sin clave, el programa cae automáticamente al modo demo.

Los *sport keys* de The Odds API están en `config.json`
(`soccer_spain_la_liga`, `soccer_epl`, `soccer_germany_bundesliga`,
`soccer_italy_serie_a`, `soccer_france_ligue_one`, `basketball_nba`);
conviene confirmarlos contra el endpoint de deportes al conectar la clave.

## Estructura

```
bot-analisis-deportivo/
├── main.py            # CLI: --demo, ronda real, --budget-check, --list-alerts, --close-alert
├── config.json        # competiciones, mercados, casas .es, umbral EV, directo, créditos
├── bot/
│   ├── core.py        # de-vig, probabilidad justa, EV, alertas, CLV
│   ├── budget.py      # guarda de créditos del polling en directo
│   ├── providers.py   # abstracción de proveedor (demo / The Odds API / odds-api.io TODO)
│   ├── telegram.py    # notificador Telegram (dry-run sin token/chat_id)
│   ├── odds_api.py    # cliente The Odds API + datos demo ficticios
│   ├── nba_official.py # NBA oficial sin clave: CDN, Stats (caché diaria), lesiones
│   ├── espn_nba.py     # ESPN respaldo NBA + fallback automático con fuente
│   ├── espn_football.py # ESPN fútbol sin clave: marcador/resultados/clasificación
│   ├── football_model.py # modelo de goles (Poisson + Dixon-Coles)
│   ├── football_backtest.py # backtest walk-forward vs resultados ESPN
│   ├── football_shadow.py # modelo como veto suave en goles/ambos marcan
│   ├── oddspapi.py    # cliente OddsPapi v4 + guarda 250/mes
│   ├── oddspapi_scan.py # escaneo real winamax.es vs Pinnacle+Polymarket
│   ├── hit_rate.py    # frecuencia últimos 5/10/20 (gamelog ESPN)
│   ├── mymatch.py     # combinadas MyMatch mismo partido NBA (--mymatch)
│   ├── player_props.py # mercados de jugador NBA: proyección + EV
│   ├── precision.py   # doble confirmación, confianza y ranking de picks
│   ├── estudio.py     # modo estudio: informe ordenado por calidad
│   ├── nba_close.py   # cierre automático de alertas/evaluaciones NBA
│   ├── panel_sync.py  # exportación de alertas al panel (JSON)
│   ├── performance.py # rendimiento: cobertura, calibración, CLV honesto
│   ├── health.py      # salud sin red ni gasto + semáforo de presupuesto
│   ├── storage.py     # alertas + registro completo de evaluaciones (SQLite)
│   └── config.py      # carga de config y clave desde entorno
├── tests/             # tests con unittest (sin red), incl. test_player_props.py
└── data/              # SQLite local (alertas y uso de créditos)
```

## Limitaciones y próximos pasos

- Referencia del escaneo real: Pinnacle 70 % + Polymarket 30 % con
  de-vig Shin (mejora 3). Polymarket solo como referencia
  informativa. Pesos y método configurables; validar con CLV de
  selecciones cerradas si el 70/30 y Shin baten al método antiguo.
- Minuto y marcador en directo solo si la fuente los da; el endpoint de
  cuotas no siempre los trae.
- Cliente de odds-api.io (de pago): no implementado; solo con decisión
  y OK de gasto del usuario.
- Telegram sin conectar (token rechazado repetidamente): las alertas van
  por el chat de Muse; no pedir repetir el pegado sin una vía nueva.
- OddsPapi conectado y escaneo real funcionando en prepartido; directo no
  incluido en gratis (403) y props de Winamax ES irregulares según el
  partido (puntos/asistencias/PRA pueden venir a cero en el feed).
- PDF de lesiones NBA localizado pero sin parsear.
- La programación (escaneos mañana/noche/domingo, hora canaria) vive en
  Muse, no en este repo: clonar el repo no programa nada.

## Juego responsable

Esto es una herramienta de análisis, no una garantía de beneficio: la
probabilidad «justa» es una estimación y puede estar equivocada. Si algún
día se apuesta, solo en operadores con licencia en España, con bankroll
separado, stakes pequeños según el plan en unidades y límites de pérdida
diarios y semanales (ver `docs/operaciones-calidad.md`). +18. El valor
de las señales aún **no está demostrado** (muestra pequeña, CLV n=0 a
2026-12-16): ninguna alerta es una recomendación de apostar y nada de
esto se usa para copiar apuestas a terceros.

## Sincronización de alertas con el panel (2026-12-14)

El panel importaba solo el estudio diario (refresco 11:15), así que las
alertas de los escaneos (10:56 / 21:15 / domingo 19:15) registradas en
SQLite no aparecían en el panel. Ahora `--scan`, `--estudio` y
`--close-alert` exportan automáticamente todas las alertas reales
(deduplicadas, sin demo) a `data/panel-alertas.json` con cuota,
confianza, motivo, frecuencia, hora de inicio, estado
(pendiente/ganada/perdida) y vigencia (vigente solo antes del inicio;
caducada si el partido ya empezó y no está cerrada; cerrada con
resultado). Manual: `python3 main.py --export-panel-alerts`.
El panel debe leer ese fichero en cada refresco y fusionarlo con los
picks del estudio por `dedupe_key`, mostrando las vigentes como
alertas apostables, las caducadas marcadas «caducada, no apostar» (o
fuera de picks vigentes) y las cerradas con ganada/perdida.

## Cierre automático de alertas NBA de jugador (2026-12-15)

Caso que lo motivó: Mikel Brown menos de 2,5 rebotes @1,74 ganó
(hizo 2 rebotes, Nets 108-106 Pistons) pero seguía pendiente/
caducada en el panel porque el único cierre era manual y exigía
`--closing-odds`, y no había cuota de cierre. Resultado y CLV son
independientes: ahora `bot/nba_close.py` cierra solo las alertas
NBA de jugador ya jugadas con el gamelog ESPN (sin clave, sin
gasto OddsPapi): casa el partido por hora de inicio y rival,
compara el valor real de la estadística con la línea
(ganada/perdida/nula si iguala línea entera) y guarda detalle
(«Hizo 2 rebotes en 31 min…») y marcador. `closing_odds`/`clv`
quedan NULL si no hay foto prepartido: no se inventan.

Corre automáticamente al empezar `--scan` y `--estudio` (el
escaneo de mañana cierra la madrugada NBA; el de noche, el día
anterior) y a mano con `python3 main.py --close-nba-alerts`, que
además exporta `data/panel-alertas.json`. Solo cierra si el inicio
fue hace ≥3,5 h; si el jugador no jugó o ESPN aún no publica el
partido, la alerta queda pendiente y se reintenta en el siguiente
escaneo. El cierre manual también acepta ya solo resultado:
`python3 main.py --close-alert ID --result won` (sin cuota).

## Precisión medible: cierre total y rendimiento (2026-12-16)

Fase 1 aprobada por el usuario. Al empezar `--scan` y `--estudio` (y a
mano con `python3 main.py --close-evaluations`) el bot cierra con ESPN
gratuito todas las evaluaciones pasadas cerrables, no solo las alertas:
props NBA por gamelog, partidos NBA (ganador/hándicap/total) y fútbol
de las cinco ligas por marcador. Idempotente; futuro, aplazado o sin
casar queda pendiente con motivo (`close_note`); cancelado e igualdad
de línea entera son `void`. Sin gasto OddsPapi y sin tocar umbrales,
stakes ni reglas de precisión.

CLV honesto: solo se anota cuota de cierre si existe una reevaluación
posterior de la misma selección en la misma casa registrada ≤60 min
antes del inicio (`closing_source=evaluations_snapshot`, con hora y
minutos al inicio). Una foto más lejana no se llama cierre y
`closing_odds`/`clv` quedan NULL.

Tras cada cierre/escaneo/estudio se exportan `data/panel-alertas.json`
y `data/panel-rendimiento.json` (contrato en `panel/README.md`):
cobertura bruta y deduplicada —una fila por fixture+mercado+selección,
la primera registrada— y agregados de alertas y evaluaciones por
deporte, mercado, confianza y estado con acierto, ROI plano hipotético
(sin bankroll), cuota/EV medios, probabilidad justa media frente a
acierto real, CLV medio con su n y aviso de muestra pequeña (n<50).

## Fase 2: más mercados y equilibrio entre competiciones (2026-12-16)

Aprobada por el usuario («Seguimos» tras la fase 1). Mismo filtro duro,
mismos umbrales/stakes/reglas de precisión y mismo presupuesto
OddsPapi: la fase se hizo con payloads simulados y datos guardados,
sin gastar peticiones.

**Reparto del escaneo.** `scan()` ya no toma los `max_fixtures`
partidos más cercanos sin más (eso tapaba ligas según la hora):
aplica el mismo reparto justo que el estudio, dentro del mismo tope
y presupuesto. Regla, en orden:

1. **Lo inminente manda**: partidos que empiezan en ≤6 h se miran
   primero, por hora, aunque sean varios de la misma competición
   (son los que pueden generar alerta útil antes de que empiecen).
2. El resto se elige **por rondas de un partido por competición**
   (NBA + cinco ligas), el más cercano de cada una; una competición
   ya servida por un inminente no repite hasta que las demás hayan
   tenido turno.
3. Dentro de cada ronda, prioridad a la competición cuyo próximo
   partido está en **≤14 h** («última oportunidad»: si no se mira
   ahora, el siguiente escaneo llega tarde), después **≤24 h** y
   después el resto.
4. Dentro del mismo tramo decide un **orden rotativo por día y tramo**
   (mañana/noche), así que con tope menor que 6 ninguna liga queda
   siempre fuera: en tres días todas han tenido el primer turno.

La salida del escaneo dice el reparto («NBA 1, LaLiga 1… de N
mirados, M en ventana»).

**Cobertura de props visible.** Escaneo y estudio cuentan y
reportan, por tipo de estadística, líneas **vistas / activas /
inactivas o incompletas / evaluadas** de Winamax ES: puntos,
rebotes, asistencias, triples y puntos+rebotes+asistencias siempre
presentes aunque estén a cero, y cualquier otro tipo que traiga el
feed (p. ej. tapones) se cuenta como «solo cobertura» sin evaluarse
ni alertar, porque no está en el alcance acordado. Un mercado
acordado a cero se dice tal cual —«sin línea activa en el feed»— en
vez de desaparecer en silencio; no significa que el mercado no
exista en Winamax, solo que en esa observación no vino línea activa
completa (más y menos). Si el feed trae puntos/asistencias/PRA
activos se evalúan, pueden alertar con la misma doble confirmación
y se cierran automáticamente igual que rebotes/triples (probado con
payloads simulados de los cinco mercados). Las props se estudian
aunque falten referencias sharp de partido. El catálogo cacheado
ahora guarda todos los tipos de prop (versión 2) para poder contar
los de fuera de alcance; una caché antigua se refresca en el
siguiente escaneo dentro del pacing habitual. Cada escaneo/estudio
que mira partidos NBA con libro de Winamax guarda la foto de
cobertura en SQLite (`prop_coverage_snapshots`); sin partidos NBA
mirados no se guarda nada, porque «no mirado» no es «sin líneas».

**Rendimiento por liga y por mercado.** `panel-rendimiento.json`
añade `by_competition` y `football_by_competition` (las cinco ligas
siempre, también a cero: a 2026-12-16 Bundesliga y Ligue 1 siguen
sin evaluaciones deduplicadas; Serie A 32, LaLiga 13, Premier 11) y
`market_coverage`: por tipo de prop, líneas/lados evaluados
históricos deduplicados, alertas, última observación real del feed
con su estado («con línea activa», «sin línea activa en el feed»,
«sin línea Winamax en el feed» o «sin observación registrada
todavía»). Histórico a esa fecha: rebotes 104 líneas evaluadas y
triples 89; puntos, asistencias y PRA a cero porque el feed
gratuito no ha traído líneas activas de esos mercados en los
partidos mirados. **Límite honesto**: si Winamax no trae esas
líneas activas seguirán a cero en cobertura y evaluación; no se
inventan líneas ni cuotas, y nunca se usan props de otra casa como
si fueran de Winamax.


## Departamentos

Estructura de empresa por agentes, 9 departamentos tras la auditoría 2026-12-18 (matemáticas, datos, calidad/erratas y UX, económico, riesgo, producto, operaciones y los nuevos detección/cobertura y calibración/CLV/registro): ver `docs/departamentos.md` y `docs/departamentos-auditoria-2026-12-18.md`. Fuentes gratuitas nuevas en sombra: `docs/fuentes-nuevas-2026-12-18.md`. La página de GitHub Pages incluye la sección Departamentos y el radar de los 5 mercados NBA (puntos, rebotes, asistencias, triples y puntos+rebotes+asistencias). Guardarraíles de coste/bankroll (en unidades, sin cantidades personales), KPIs y checklist semanal: ver `docs/operaciones-calidad.md`.

## Cobertura y picks (mejora 2026-12-16 noche)

- Rutas de caché corregidas (`data/cache/...`, antes `data/caché/...`
  inexistente) y catálogo antiguo reutilizado en modo degradado: el
  escaneo de noche ya no puede gastar el pacing redescubriendo el
  catálogo y mirar cero partidos. `--health` avisa de rutas
  inexistentes y del coste fijo previsto.
- Fixtures: TTL 11 h y rango fijo de 4 días, para que el escaneo de
  noche reutilice la lista de la mañana (antes TTL 6 h nunca acertaba
  entre escaneos y se pagaban 2 peticiones de fixtures por pasada).
  Con las mismas peticiones se miran más partidos; el tope de
  partidos por escaneo sube a 8 (manda el pacing de presupuesto).
- Última oportunidad primero y no recomprar odds de partidos
  evaluados en las últimas 8 h si hay partidos nuevos.
- Props: contexto ESPN con todos los jugadores (antes 300
  cualificados por puntos; se perdía ~14 % de líneas activas),
  iniciales P.J./PJ casadas, ambiguos descartados con motivo y
  líneas no evaluadas contadas por motivo. Proyección por minuto
  (sin doble conteo de minutos) y frecuencia como confirmación
  separada, sin encoger también el modelo hacia ella.
- Mercados del mismo payload sin peticiones extra: totales de
  fútbol 0,5/4,5 y líneas alternativas de hándicap/total (mejores
  por familia, una alerta por familia). Doble oportunidad, empate
  no válido y totales por equipo quedan mapeados para cuando el
  catálogo se refresque y Winamax los traiga con referencia.
- Estudio: se muestran todas las alertas y observaciones (máx. 30)
  con conteos y partidos mirados/total, no solo el top 10.
- Precisión intacta: doble confirmación y umbrales sin relajar.
  Puntos/asistencias/PRA siguen a cero evaluadas hasta que la foto
  de cobertura del feed demuestre si Winamax trae líneas activas.


## Reparto UEFA/NBA en noches europeas (2026-12-17)

La tanda UEFA principal empieza a las **20:00 hora canaria**
(21:00 CET) y el escaneo de noche es a las 21:15: ya empezados
y sin directo en el plan gratuito, los candidatos UEFA quedaban
en observación sin cuota Winamax confirmada. El tope de noche
del pacing se parte en dos fases **sin gastar más en total**:

- **Fase UEFA 19:15 canarias**:
  `python3 main.py --scan --scan-phase uefa --scan-hours 4 --scan-max-fixtures 2`
  reserva 1-2 huecos del tope de noche (2 si el tope es ≥4) solo
  para Champions/Europa/Conference de esa tanda, con PropLine
  preseleccionando dentro de la reserva. Sin UEFA esa noche no
  mira odds (fixtures sale de la caché de la mañana) y no se
  repite si ya corrió hoy.
- **Fase noche 21:15 canarias**:
  `python3 main.py --scan --scan-phase noche --scan-hours 36 --scan-max-fixtures 4`
  gasta el resto del mismo tope (NBA y demás) descontando lo ya
  gastado en la fase UEFA, registrado en
  `data/cache/oddspapi/night-split.json` por día canario. Si la
  fase UEFA no corrió, la noche usa su tope normal.

Ejemplo con 138 peticiones restantes (tope de noche 5): UEFA 2 +
noche 3 = 5, igual que un único escaneo de noche. La tanda
temprana UEFA (17:45 canarias) sigue dependiendo del escaneo de
mañana/estudio. Precisión y doble confirmación intactas: la
reserva solo decide dónde se mira, nunca baja el listón.

## Fuentes gratuitas de contexto (2026-12-16)

`bot/free_sources.py` integra a coste cero y sin cuenta nueva: ESPN
summary (sede, alineación cuando se publica, tiros/córners/faltas tras
el partido, lesiones NBA), Open-Meteo (clima fútbol, CC BY 4.0 no
comercial), Hoops Menu (fatiga/viaje NBA, CC BY 4.0), Hoops Nightly
(defensa por posición y minutos perdidos por bajas, CC BY 4.0),
OpenFootball (cinco ligas, CC0) y OpenLigaDB (Bundesliga, ODbL).
Exporta `data/contexto-fuentes.json`, se refresca con fallo blando al
empezar escaneo/estudio y sale en la pestaña Fuentes de GitHub Pages.
Es contexto en sombra: no crea alertas ni baja la doble confirmación.
PitchAPI quedó conectado el 2026-12-16 con clave gratuita vía segura
`custom.pitchapi` (15.000 peticiones/día verificadas): `bot/pitchapi_shadow.py`
y `python3 main.py --pitchapi` dejan `data/pitchapi-contexto.json` con
próximos partidos de fútbol (cinco ligas y UEFA), alineaciones previstas/confirmadas
y xG reciente por equipo tiro a tiro, fusionado en
`data/contexto-fuentes.json` para panel y GitHub Pages. Primera foto:
37 partidos, 3 alineaciones publicadas y xG de 96 equipos. Sombra
2-4 semanas contra ESPN: no crea alertas ni baja la doble confirmación.
**PulseScore conectado el 2026-12-18** (clave gratuita vía segura
`custom.pulsescore`, 500 peticiones/mes): `bot/pulsescore_shadow.py`
trae en 1 petición la cuota real Winamax ES de los **5 mercados**
de jugador NBA (puntos, rebotes, asistencias, triples y PRA) que
OddsPapi no ve (solo rebotes/triples). Escaneo y estudio lo fusionan
con OddsPapi, evalúan también los partidos NBA que el reparto
OddsPapi no eligió y aplican la **misma doble confirmación** y
umbrales (milestones solo en banda 1,35-2,35; una alerta por
jugador+estadística). Caché 3 h (~2 fotos/día). Fallo blando: si
PulseScore cae, se sigue con OddsPapi y se declara el mercado ciego.
Con el volumen de los 5 mercados (~1.200 líneas evaluadas), si el
consenso externo PropLine contradice la cuota (EV externo < -3 %)
la prop baja de alerta a observación: modelo+frecuencia no son
independientes y no se inunda el panel. Primera pasada completa
2026-12-18: 12 partidos NBA, evaluadas puntos 300, rebotes 234,
asistencias 188, triples 166, PRA 285; 1 alerta vigente tras veto.
**Betfair vía PulseScore** (`betfair-sb`, Sportsbook): solo
referencia/comparación, sin cuenta Betfair ni apostar allí sin
decisión del usuario. Foto 2026-12-18: 1.967 líneas idénticas
comparables, Winamax ES paga más en 435, Betfair en 1.402,
iguales 130, diferencia mediana -0,05 para Winamax. La cuota de
Betfair sale junto a la alerta/estudio como referencia.
The Odds API queda como candidata de referencia/CLV.

## QUILLO LAB en GitHub Pages: pantalla de decisión (2026-12-17)

`python3 -m bot.pagina_github` regenera `docs/index.html` (foto
estática; regenerar no refresca los datos). Inicio abre con una sola
pantalla de decisión: veredicto en llano («hay decisión», «sin alerta
que decidir» o «alerta en foto vieja: no decidir»), alerta top con
cuenta atrás, siguiente acción y semáforo de frescura por bloque
(alertas / MyMatch / señales-NBA: verde ≤6 h, ámbar ≤12 h «revisar
cuota», rojo >12 h «foto vieja»), que el navegador envejece en vivo.
Una alerta cuyo partido ya empezó no encabeza la decisión aunque siga
sin cerrar: cuenta como caducada, no apostar, y su botón de copiar se
desactiva al caducar.

Cada pick (alerta, observación, MyMatch y combinada entre partidos)
lleva la misma **explicación IA en cuatro pasos** dentro de «Ver
respaldo»: qué miro, por qué pasa o falla, qué puede tumbarlo y qué
comprobar en Winamax ES. Solo ordena lo que ya trae la foto (motivo,
frecuencia 5/10/20, cuota, pata débil); si falta un dato se dice que
falta. No cambia umbrales ni la doble confirmación: MyMatch sigue
siendo estilo (4-5 patas, escalones reales, cuota estimada >1,50 con
EV honesto; pasar de 1,50 no es valor si no alcanza la mínima justa),
las rachas 5/10/20 son contexto y las fuentes gratuitas siguen en
sombra sin crear alertas.

Accesibilidad y poco scroll: salto al contenido, foco visible y al
título al cambiar de pestaña, `aria-current`/`aria-pressed`/
`aria-live`, barras de racha con rol `progressbar`, movimiento
reducido y colores forzados; leyenda de estados, reglas MyMatch,
rachas (8 visibles) y contexto PitchAPI van plegados tras «Ver más».
