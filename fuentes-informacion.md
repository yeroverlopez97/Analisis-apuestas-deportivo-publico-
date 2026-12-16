# Fuentes de información y datos — bot de análisis deportivo

Investigación realizada el **13 de diciembre de 2026** para el bot de el usuario:
solo alertas, arranque a coste cero, cinco grandes ligas de fútbol
(LaLiga, Premier League, Bundesliga, Serie A y Ligue 1) y NBA, prepartido
y directo, casas Winamax ES (principal), DAZN Bet ES y YoSports ES, alertas
por Telegram. No se ha creado ninguna cuenta ni se ha gastado dinero para
esta investigación.

**Leyenda:** **[V]** = verificado en la página oficial del proveedor.
**[T]** = afirmado por terceros, no confirmado directamente en la fuente
oficial. Los precios y límites gratuitos cambian: hay que reverificarlos en
el momento de registrarse.

## Resumen ejecutivo

1. **No existe una fuente gratuita, legal y fiable que lo dé todo.** En
   particular, ninguna gratuita verificada cubre a la vez Winamax ES +
   DAZN Bet ES + YoSports ES con cuotas en directo, y ninguna da xG en
   directo de las cinco ligas mediante API oficial.
2. **El stack gratuito viable es una combinación**: OddsPapi gratis para
   cuotas prepartido de Winamax ES y referencia de mercado; The Odds API
   gratis como referencia adicional; football-data.org + Understat para
   estructura y xG de fútbol; API-Football racionado para bajas, onces y
   directo seleccionado; y para NBA, los feeds oficiales de la propia NBA
   (CDN en directo + NBA Stats) con el informe oficial de lesiones.
3. **El directo a coste cero será selectivo** (consultas periódicas en
   partidos concretos), no continuo. El prepartido, en cambio, puede ser
   sólido desde el primer día.
4. **Si las señales validan** (CLV positivo sostenido), el gasto con más
   sentido, en orden: cuotas prepartido de las tres casas .es
   (odds-api.net, 30 $/mes), datos de fútbol más holgados (API-Football
   Pro, 16 $/mes) y solo después directo de las tres casas
   (odds-api.io Starter, 129 $/mes).

---

## 1. Fútbol

### 1.1 Tabla de fuentes

| Prioridad / fuente | URL | Qué aporta a la señal | Acceso, coste y límites | Fiabilidad, rapidez y riesgos |
|---|---|---|---|---|
| **1. football-data.org** | https://www.football-data.org/pricing · https://www.football-data.org/coverage | Calendario, resultados, clasificaciones y forma de las cinco ligas. La base estructural: saber qué se juega, cuándo y cómo viene cada equipo. | API REST. Gratis: 12 competiciones y **10 llamadas/min**; marcadores con retraso [V límite; T retraso]. Deep Data (onces, cambios, tarjetas, goleadores, plantillas) **29 €/mes, 30/min**; add-on de estadísticas de partido **15 €/mes** [V]. | Estable para prepartido. Gratis no basta para alertas en directo por el retraso. Sin xG ni bajas. Proyecto pequeño: riesgo de continuidad/soporte. |
| **2. API-Football / API-Sports** | https://www.api-football.com/pricing | La pieza gratuita más completa: partidos, directo, eventos, estadísticas, **onces confirmados, lesiones/sanciones**, cuotas y predicciones en las cinco ligas. | API REST. **100 peticiones/día, 10/min**, todos los endpoints y competiciones; temporadas limitadas en el plan gratis [V]. Pago oficial revisado: Pro **16 $/mes, 7.500/día**; Ultra 26 $, Mega 36 $ [V]. | Onces normalmente **20–40 min antes** del partido [T]. Lesiones con estados (baja/duda) sin garantía de inmediatez. El límite diario obliga a racionar: no da para sondear cada minuto todos los partidos. |
| **3. Understat** | https://understat.com/match/30809 (ejemplo) | Mejor xG gratuito postpartido: xG/xGA, xPTS, PPDA, tiros, xA, xGChain/xGBuildup por equipo y jugador. Cubre exactamente las cinco ligas (+Rusia) [T]. | Web, sin API oficial. Gratis para consulta; tablas exportables según terceros [T]. | Ideal para forma subyacente y calibración prepartido; **no es fuente en directo**. Automatizarlo es scraping (riesgo de cambios/bloqueo, condiciones no verificadas). Modelo propio: no mezclar sus xG con los de Opta/FotMob sin normalizar. |
| **4. WhoScored** | https://www.whoscored.com/matches/1994005/preview/spain-laliga-2026-2027-deportivo-alaves-espanyol (ejemplo) | Previas con **alineación probable, bajas/dudas**, noticias de equipo, ratings y estilo. Cinco ligas [T]. | Solo web, sin API pública verificada. Consulta gratuita. | Buen contraste humano para probables y bajas. Sin hora sistemática de publicación; puede quedar desactualizado tras una rueda de prensa. Scraping frágil: no usar como única fuente. |
| **5. FotMob / Sofascore** | https://www.fotmob.com/api/data/leagues?id=47 (JSON citado por terceros) · https://www.sofascore.ro/news/ac-milan-vs-sunderland-preview-can-milan-make-it-six-wins-in-a-row | xG, momentum, tiros, ratings, onces probables/confirmados y bajas en las cinco ligas [T]. | Web/app gratuitas; **sin API pública oficial** (el JSON de FotMob es indocumentado). | Lo mejor para verificar manualmente el directo y el xG intradía, pero no una base automatizable segura: términos contra scraping automatizado según terceros, endpoints cambiantes, posible bloqueo. Contraste visual, no dependencia del bot. |
| **6. Transfermarkt** | https://www.transfermarkt.co.uk/juventus-fc/sperrenundverletzungen/verein/506 (ejemplo) | Lesiones, sanciones, fecha prevista de vuelta, partidos perdidos y valor de plantilla para **ponderar cuánto importa una baja**. | Solo web, sin API oficial verificada. Consulta gratuita. | Útil para bajas largas y contexto; débil en novedades de última hora (datos mantenidos por administradores, fechas estimadas). Scraping con riesgo alto. |
| **7. Opta Analyst** | https://theanalyst.com/articles/liverpool-vs-leeds-stats-premier-league-december-2026 (ejemplo) | xG Opta y *match centres* con estadísticas de equipo/jugador: referencia de calidad. | Web editorial gratuita; sin API ni descarga masiva verificadas. | Fiable para validar partidos concretos, pero es formato artículo, no un feed para el bot. |
| **8. football-data.co.uk** | https://football-data.co.uk/data.php | Histórico CSV: resultados, tiros, córners, tarjetas y cuotas de cierre. Cinco ligas, décadas de histórico [V]. | Descarga CSV gratuita [V]. | Muy bueno para *backtesting* y Elo propio, pero su página limita el uso a particulares y excluye productos con bots/scrapers/IA [V]: no usar como ingesta automática permanente sin revisar permiso. |
| **9. StatsBomb Open Data** | https://github.com/hudl/open-data | Eventos y xG de máxima calidad para entrenar/validar modelos. | Dataset JSON gratuito con acuerdo y atribución [T]. | Solo temporadas seleccionadas, mayoritariamente históricas: no cubre la temporada actual. Metodología, no alertas. |
| **10. Sportmonks** | https://www.sportmonks.com/blogs/free-vs-paid-football-apis-choosing-the-right-option-for-your-project/ | API profesional: directo, eventos, onces, lesiones/sanciones, estadísticas; xG/cuotas como add-ons [T]. | Gratis solo **Superliga danesa y Premiership escocesa** [V]. Starter **29 €/mes por 5 ligas**, 2.000 llamadas/entidad/hora [V]. Precio del add-on xG no verificado. | El salto de pago «profesional» lógico si el bot demuestra valor (las cinco ligas encajan en Starter). A coste cero no aporta datos de las ligas objetivo. |
| **11. TheSportsDB** | https://www.thesportsdb.com/docs_pricing.php?billing=annual | Metadatos, escudos, eventos y resultados básicos. | API gratuita **30/min**, consultas limitadas [V]. Premium con directo cada 2 min: 90 $/año [V]. | Datos de la comunidad: incompletos o tardíos, sin xG ni bajas fiables. Solo respaldo/metadata. |

**Descartado: FBref como fuente de xG.** Sports Reference anunció el
20-01-2026 que su proveedor de datos avanzados rescindió el acceso y
obligó a borrarlos; quedan datos básicos e históricos [V]:
https://www.sports-reference.com/blog/2026/01/fbref-stathead-data-update/

**Descartado: ClubElo.** Terceros reportan su API caída o tras
autenticación/Cloudflare desde otoño de 2026 [T]. Mejor calcular un Elo
propio desde resultados (football-data.org).

### 1.2 Alineaciones y bajas: cuándo se sabe qué

- **Alineación probable** (días antes): WhoScored y Sofascore/FotMob como
  contraste. Es una estimación editorial, no un dato oficial.
- **Convocatoria y parte médico** (1–2 días antes): clubes y prensa
  local; Transfermarkt ayuda con bajas largas y fechas de vuelta.
- **Once confirmado** (~1 h antes, lo publica el club; en API-Football
  suele aparecer 20–40 min antes [T]): es el momento de re-evaluar la
  señal. Una baja sorpresa de un jugador clave es justo donde el mercado
  puede tardar en ajustar… y donde una alerta prepartido puede quedar
  invalidada. El bot debería marcar las alertas como «pendientes de once
  confirmado» y re-comprobarlas en esa ventana.
- **Ninguna fuente gratuita de lesiones es suficientemente rápida por sí
  sola**: la combinación API-Football + contraste WhoScored/Transfermarkt
  + fuente oficial para jugadores clave es lo razonable a coste cero.

### 1.3 Qué señal de fútbol se puede construir gratis

Elo propio (resultados de football-data.org) + diferencial de xG/xGA
reciente (Understat, actualizado tras cada jornada) + forma y calendario
(descanso, viajes europeos) + ajuste por bajas y once confirmado
(API-Football). Eso da una probabilidad propia para contrastar con la
referencia de mercado, además del detector de valor por cuotas que ya
tiene el prototipo. En directo, con 100 llamadas/día de API-Football, el
directo gratuito es para partidos seleccionados y sondeos espaciados
(marcador, eventos, tiros), no para vigilar todo a la vez.

---

## 2. NBA

### 2.1 Tabla de fuentes

| Prioridad / fuente | URL | Qué aporta a ganador / hándicap / total | Acceso y coste | Fiabilidad, rapidez y riesgos |
|---|---|---|---|---|
| **1. NBA CDN en directo + calendario** | https://cdn.nba.com/static/json/liveData/scoreboard/todaysScoreboard_00.json · https://cdn.nba.com/static/json/staticData/scheduleLeagueV2_1.json | Directo: marcador, reloj, *box score* y *play-by-play* para recalcular posesiones restantes, ritmo real, faltas y rotación. Calendario completo: descanso, *back-to-back*, 3 partidos en 4 noches, viajes. | JSON sin clave según la documentación de `nba_api` [V en su repo]. Gratis. | Es el feed que alimenta NBA.com: la opción gratuita más rápida en directo. No es API pública soportada: sin SLA, puede cambiar sin aviso, rigen los términos de NBA.com. Cachear el calendario, no descargarlo en cada ciclo. |
| **2. NBA Stats vía `nba_api`** | https://www.nba.com/stats/ · https://github.com/swar/nba_api | Núcleo prepartido: *pace*, ORtg, DRtg, *net rating*, *four factors*, splits local/visitante y últimos partidos, quintetos, *tracking*, tiros. Con ritmo esperado × eficiencia del cruce se construyen total y margen esperado. | Gratis, sin clave; 130+ endpoints de `stats.nba.com` + feeds live del CDN [V]. | Datos oficiales de la liga. Ideal en descarga diaria cacheada, no en *polling* intensivo: el propio repo advierte de límites a peticiones rápidas y de que muchas IP de cloud no reciben respuesta [V]. Reintentos, pausas y *fallback* obligatorios. |
| **3. Informe oficial de lesiones NBA** | URL oficial no recuperada en búsqueda; plazos resumidos en https://courtsidepreview.pro/guides/nba-injury-report-explained/ [T] | **La señal prepartido más importante**: Out / Doubtful / Questionable / Probable con motivo. La baja de una estrella mueve hándicap y total varios puntos. | Web/PDF oficial, gratis. Sin API oficial conocida. | Plazos [T, citando la página oficial 2025-26]: antes de las **17:00 hora local del día anterior**; actualización el día del partido **11:00–13:00** local (8:00–10:00 si el salto es ≤17:00); segundo partido de un *back-to-back*: **13:00 del día del partido**; después, actualizaciones hasta el salto. Confirmar el marco 2026-27 en la página oficial. «Questionable» puede resolverse en la última hora: re-evaluar en cada edición. Parsear PDF es frágil. |
| **4. RotoWire — quintetos diarios** | https://www.rotowire.com/basketball/nba-lineups.php | Quinteto esperado, probabilidad estimada de jugar y contexto de bajas: anticipa rotación y minutos antes de la confirmación oficial. | Página visible gratis; herramientas premium de pago. API/scraping permitido: no verificado. | Fijan quintetos esperados 24–30 h antes, los ajustan durante el día y solo marcan «confirmado» con fuente oficial NBA [V, texto propio]. La NBA no obliga a anunciar titulares antes del salto: hay *late scratches*. Tratar todo quinteto como proyección y cruzarlo con el informe oficial. |
| **5. ESPN (API no documentada)** | Documentación de terceros: https://github.com/neversight/learn-skills.dev/blob/HEAD/data/skills-md/sejaldua/espn-api-skill/espn-api/SKILL.md [T] | Respaldo de directo, calendario, plantillas y lesiones cuando el CDN de NBA falla. | JSON sin autenticación según terceros [T]; gratis. | Rápida, pero estados de lesión más gruesos («Day-To-Day» frente a Questionable/Probable oficiales) [T]. Endpoint no oficial: puede cambiar o bloquearse; solo *fallback*, nunca fuente única. |
| **6. PBP Stats** | https://www.pbpstats.com/ | On/off y WOWY por jugador y quinteto, posesiones desde *play-by-play*, ritmo por quinteto: clave para valorar cuánto cae un equipo sin su estrella. | Web consultable; API para suscriptores [T]. Precio no verificado. | Muy buena prepartido. Muestras pequeñas de quintetos = ruido: exigir minutos mínimos y regresión a la media. Sin precio/API verificados, no contar con automatizarla gratis. |
| **7. Basketball-Reference** | https://www.basketball-reference.com/leagues/NBA_2027_advanced.html | Histórico y *backtesting*: *pace*, ORtg/DRtg, BPM, VORP, *game logs*, splits por descanso. | Web gratis, sin API oficial. | Fiable y completa, pero se actualiza tras los partidos: no sirve en directo. Su política restringe el scraping automatizado que afecte al sitio [V vía buscador]; descargas puntuales, cacheadas y respetando robots.txt. |
| **8. BALLDONTLIE** | https://nba.balldontlie.io/ | Respaldo limpio de calendario/resultados. En pago: lesiones, *box scores*, quintetos proyectados, avanzadas y cuotas. | **Free [V]: 5 req/min, solo Teams/Players/Games.** ALL-STAR **9,99 $/mes por liga**, 60/min (añade stats por partido y lesiones). GOAT **39,99 $/mes por liga**, 600/min (box scores, lineups, proyectados, avanzadas, odds) [V]. | API REST documentada y estable: buen plan B pagado barato. El free no incluye lesiones ni box score: insuficiente como fuente principal. |
| **9. API-Sports / API-Basketball** | https://api-sports.io/sports/basketball | Partidos en vivo por cuartos, box scores, estadísticas y cuotas prepartido en una API. | **Free [V]: 100 req/día.** Planes de pago 7.500/75.000/150.000 req/día; precio exacto no verificado (la página oficial muestra 13/23/33 sin moneda extraída; terceros citan 19/29/39 $ [T], en conflicto). | **Crítico [T]:** varias fuentes dicen que el free solo accede a temporadas 2022–2024, no a la actual. Si es cierto, no sirve para alertas; comprobarlo tras registrarse antes de contar con él. |
| **10. Cleaning the Glass** | https://cleaningtheglass.com/stats/ | Ratings y *four factors* sin *garbage time* ni *heaves*, posesiones desde play-by-play, on/off y quintetos: probablemente la mejor mejora de calidad del rating prepartido. | 1 semana gratis, luego **5 $/mes o 50 $/año** [V]. Web; API no verificada. | Alta fiabilidad analítica. No es gratis ni automatizable de forma verificada: validación manual o primera mejora de pago. |
| **11. Stathead (Sports Reference)** | https://faq.sports-reference.com/portal/en/kb/articles/subscription-plans | Consultas históricas con filtros (descanso, back-to-back, rachas) para calibrar ajustes. | **9 $/mes u 80 $/año** baloncesto, primer mes gratis en plan mensual [V]. Solo web. | Excelente para investigación puntual; sin valor en directo ni API. Prioridad baja. |
| **12. SportsDataIO** | https://sportsdata.io/developers | En comercial: directo, lesiones, quintetos, cuotas y proyecciones. | Prueba gratis 30 días **con datos alterados, no utilizables para análisis** [V]; Discovery Lab con datos reales con **un día de retraso** [V]; directo comercial por presupuesto. | Producto profesional, pero nada útil gratis para alertas. Excluir del stack gratuito. |

### 2.2 Qué señal de NBA se puede construir gratis

Prepartido: ritmo y eficiencia de ambos equipos (NBA Stats, descarga
diaria cacheada) → posesiones esperadas y puntos esperados por equipo →
margen y total propios; ajuste por descanso/back-to-back (calendario del
CDN), por bajas (informe oficial en cada plazo + on/off de PBP Stats para
valorar a la estrella ausente) y por quinteto esperado (RotoWire).
Directo: CDN oficial para recalcular posesiones restantes con el ritmo
real del partido, faltas y rotación, en lugar del ritmo de temporada.
La NBA es, de las seis competiciones, la que mejor se puede modelar a
coste cero, porque la propia liga publica los datos.

---

## 3. Cuotas: The Odds API, odds-api.io y alternativas

Conclusión de la verificación: **ningún proveedor gratuito cubre a la vez
Winamax ES + DAZN Bet ES + YoSports ES con directo**. El único verificado
con las tres .es y directo es odds-api.io, de pago.

| Proveedor | URL | Gratis / precios publicados | Cobertura .es y mercados | Directo y riesgos |
|---|---|---|---|---|
| **odds-api.io** | https://odds-api.io/pricing · https://odds-api.io/sportsbooks/spain · https://docs.odds-api.io/guides/fetching-odds | Sin plan gratuito publicado. Solo **65 $/mes** (2 casas), Starter **129 $/mes** (5), Growth 239 $ (10), Pro 299 $ (15); anual = 10× mensual. REST, 5.000 peticiones/hora, 37 deportes. **Para las 3 casas objetivo hace falta Starter: 129 $/mes.** WebSocket duplica el plan (Starter+WS = **258 $/mes**) [precios de su página de pricing]. | 25 casas .es, incluidas `Winamax ES`, `DAZN Bet ES` y `YoSports ES`; todas menos una con in-play. En casas españolas: 1X2 y totales en todas, ambos marcan en casi todas, hándicap (incluye líneas asiáticas) en la mayoría. Baloncesto en la mayoría de casas .es; NBA casa por casa no verificada. | Declaran refresco in-play ~1 s por REST y latencia WS <150 ms (afirmación del proveedor). Ojo: su página de España aún dice «Solo desde £49/mes» frente a 65 $ en pricing; manda pricing/checkout. |
| **odds-api.net** | https://odds-api.net/ · https://odds-api.net/guides/build-sports-betting-model-from-odds-api | Starter **30 $/mes** (50.000 peticiones/mes), Growth 50 $, Builder 90 $, Live 250 $, Pro 500 $. Su guía dice que el Sandbox da clave gratis con **1.000 peticiones/mes** [verificado por ellos en sep 2026]; la home no lo anuncia y **no se pudo verificar si el Sandbox incluye las casas .es**. | Su lista incluye `Winamax ES`, `Dazn ES` y `Yosports`, todos los mercados en todos los planes. | Es producto **prepartido**: el streaming es de cuotas prepartido y el in-play solo es Betfair Exchange desde Builder. Alternativa de pago más barata para las tres .es en prepartido. |
| **OddsPapi** | https://oddspapi.io/blog/free-odds-api-350-bookmakers/ · https://docs.oddspapi.io/coverage/bookmakers · https://oddspapi.io/docs/markets | **Gratis: 250 peticiones/mes, sin tarjeta**, todos los deportes y casas del catálogo; una petición = un partido con todas las casas/mercados. Pago por calculadora: cada casa 10/20/30 $/mes según la casa (dato sep 2026), el directo duplica el precio de la casa [T en parte]. | El catálogo lista `winamax.es`, pero **no DAZN Bet ni YoSports**. Mercados 1X2, ambos marcan, totales, hándicap asiático; NBA cubierto. | El plan gratuito es prepartido; live/WebSocket van en plan custom/B2B. Aun así, es la mejor pieza gratuita: Winamax ES prepartido + referencia (Pinnacle) en la misma petición. |
| **PulseScore** | https://pulsescore.net/sportsbook-api | BASIC gratis: **500 peticiones/mes**, sin tarjeta. STARTER 20 €/mes, PRO 79 €/mes (ilimitado + WebSocket), MAX 149 €, ULTRA 249 €. | Lista `Winamax (ES)`; DAZN Bet solo (DE); **no lista DAZN Bet ES ni YoSports**. | WebSocket ~1 s solo desde PRO; no verificado si el gratuito incluye directo por REST. Respaldo gratuito secundario. |
| **The Odds API** | https://the-odds-api.com/sports/la-liga-odds.html · https://the-odds-api.com/sports-odds-data/update-intervals.html | **Gratis: 500 créditos/mes.** Coste: 1 crédito por mercado y región (1X2+hándicap+totales en EU = 3 créditos por liga y barrido). Pago desde 30 $/mes (20.000 créditos) según terceros que comprobaron su web en nov–dic 2026; su página oficial de precios no se pudo abrir directamente. | Sin Winamax ES/DAZN Bet/YoSports (lista EU con Winamax DE/FR, ya comprobado para el prototipo). Mercados destacados 1X2/ganador, hándicap, totales; ambos marcan como mercado adicional por partido. | Actualización declarada 60 s prepartido / 40 s en directo, sin streaming. Útil como **referencia de mercado** (incluye Pinnacle EU), no para alertar sobre las casas objetivo. Con 500 créditos, barrer 5 ligas + NBA con 3 mercados cuesta 18 créditos: ~27 barridos/mes. Insuficiente para directo. |

### Cómo encaja con el prototipo actual

El prototipo usa The Odds API como proveedor seleccionado y deja
odds-api.io como TODO. La investigación sugiere un ajuste: **OddsPapi
gratis debería ser la primera fuente de cuotas**, porque es la única
gratuita verificada con Winamax ES (la casa principal) en prepartido, y
trae la referencia sharp en la misma petición. The Odds API queda como
referencia/respaldo y para NBA. El sandbox de odds-api.net merece una
comprobación al registrarse: si incluye las tres .es, daría prepartido
completo de las casas objetivo a coste cero (1.000 peticiones/mes).

---

## 4. Recomendación priorizada

### 4.1 Stack gratuito de arranque, en orden de conexión

1. **OddsPapi (gratis, 250 peticiones/mes)** — cuotas prepartido de
   Winamax ES + referencia de mercado en la misma llamada. Es el corazón
   de la señal de valor. Racionar: partidos de las seis competiciones en
   ventanas concretas (p. ej. barridos a horas fijas antes de la jornada
   y re-comprobación tras el once confirmado), no sondeo continuo.
2. **NBA oficial (gratis)** — descarga diaria cacheada de NBA Stats
   (ritmo, eficiencia, minutos) + calendario del CDN (descanso) +
   informe oficial de lesiones en cada plazo + CDN en directo para los
   partidos vigilados. RotoWire como contraste de quintetos.
3. **football-data.org (gratis)** — calendario, resultados, forma y
   clasificación de las cinco ligas; base del Elo propio.
4. **Understat (gratis, tras cada jornada)** — xG/xGA/xPTS recientes para
   la forma subyacente. Consulta/exportación periódica, sin scraping
   agresivo.
5. **API-Football (gratis, 100/día, racionado)** — bajas y onces
   confirmados en la ventana previa al partido y directo de partidos
   seleccionados. Es el presupuesto más escaso: gastarlo solo donde
   cambia una alerta.
6. **The Odds API (gratis, 500 créditos/mes)** — referencia adicional y
   respaldo, sobre todo NBA y consenso de mercado; ya integrado en el
   prototipo.
7. **Comprobación puntual: sandbox de odds-api.net** — si al crear la
   clave gratuita aparecen Winamax ES, DAZN Bet ES y YoSports ES, pasa a
   ser la fuente prepartido principal de las tres casas.
8. **Contraste manual, sin automatizar**: WhoScored (probables/bajas),
   FotMob/Sofascore (directo y xG intradía), Transfermarkt (bajas
   largas), PBP Stats (valor de una estrella NBA), Opta Analyst
   (validación). Nada de scraping sistemático de estos sitios: términos,
   bloqueos y fragilidad.

### 4.2 Qué merecería pagar después, si las señales validan

Criterio: pagar solo cuando el registro de alertas muestre CLV positivo
sostenido y el cuello de botella sea el dato, no el modelo.

1. **odds-api.net Starter, 30 $/mes** — prepartido de las tres casas .es
   con holgura de peticiones. Primer gasto si el prepartido funciona y
   faltan DAZN Bet/YoSports o peticiones.
2. **API-Football Pro, 16 $/mes** (7.500/día) — onces, bajas y directo
   de fútbol sin racionar. Alternativa más profesional: Sportmonks
   Starter 29 €/mes (5 ligas) si se quiere mejor directo/eventos,
   revisando el precio del add-on xG.
3. **BALLDONTLIE ALL-STAR, 9,99 $/mes** o **Cleaning the Glass,
   5 $/mes** — solo si el modelo NBA pide lesiones estructuradas o
   ratings sin garbage time; la base oficial gratuita ya es fuerte.
4. **odds-api.io Starter, 129 $/mes** — las tres casas .es **con
   directo** por REST. Es el salto grande; solo con CLV demostrado en
   prepartido y evidencia de que el directo aporta. El WebSocket
   (258 $/mes) solo si la latencia de REST se demuestra insuficiente
   midiendo, no por promesa comercial.

### 4.3 Riesgos a tener presentes

- **Términos y scraping**: FotMob, Sofascore, WhoScored, Transfermarkt y
  Basketball-Reference no ofrecen API pública para esto; automatizar su
  extracción puede violar términos y acabar en bloqueo. Úsalos como
  contraste humano.
- **Endpoints no oficiales** (CDN/Stats de NBA, ESPN, JSON de FotMob):
  funcionan hoy y pueden cambiar o bloquear IP de cloud sin aviso.
  Caché, pausas, reintentos y fuente de respaldo desde el diseño.
- **Datos que llegan tarde**: lesiones «Questionable» en NBA y onces
  confirmados en fútbol se resuelven en la última hora. Una alerta sin
  re-comprobación en esa ventana puede ser una alerta sobre un partido
  que ya cambió.
- **Precios y límites volátiles**: varios proveedores muestran precios
  distintos según página o canal (odds-api.io £49 vs 65 $; API-Football
  16 $ oficial vs 19 $ en guías; API-Basketball sin moneda clara).
  Reverificar en checkout antes de pagar nada.
- **La referencia importa más que la casa**: sin una referencia sharp
  (Pinnacle o consenso amplio) el «valor» detectado puede ser solo ruido
  de una casa lenta. OddsPapi y The Odds API cubren ese papel gratis.

## Huecos que quedan sin verificar

- Si el sandbox gratuito de odds-api.net incluye las casas .es.
- Si el plan gratuito de API-Basketball excluye la temporada actual y su
  precio exacto con moneda.
- URL oficial exacta del informe de lesiones NBA 2026-27 y si sus plazos
  coinciden con los de 2025-26.
- Precio de la API de PBP Stats y tramo de precio de Winamax ES en
  OddsPapi; si PulseScore gratuito incluye directo por REST.
- NBA y «ambos marcan» específicamente en DAZN Bet ES/YoSports ES dentro
  de odds-api.io, y la frescura real por casa/mercado (exige clave).
- Página oficial de precios de The Odds API de primera mano (precios
  vía terceros fechados en nov–dic 2026).

## Mercados de jugador NBA (player props) — verificado 2026-12-13

Petición del usuario: puntos, rebotes, asistencias, etc. Winamax ES sí
ofrece esos mercados en su web (puntos/rebotes/asistencias/triples y
puntos+rebotes+asistencias del jugador, vistos en páginas públicas de
winamax.es). La pregunta es qué proveedor los entrega por API:

- **OddsPapi (gratis, 250 peticiones/mes)**: su modelo de datos admite
  mercados de jugador (`playerProp` + `playerId` en cada cuota) y su
  página de Winamax ES lista «Player Props» entre los mercados «donde
  estén disponibles». Su documentación advierte de que la cobertura de
  player props es por casa y por clave: hay que comprobarlo con
  `GET /bookmakers` y el catálogo vivo `GET /markets` una vez haya
  clave. **No verificado en vivo** que el plan gratuito entregue líneas
  NBA concretas de Winamax ES (ni DAZN Bet/YoSports, que no cubre).
  Fuentes: https://docs.oddspapi.io/coverage/markets ·
  https://oddspapi.io/sportsbooks/winamax-es
- **The Odds API (gratis, 500 créditos/mes)**: mercados oficiales
  `player_points`, `player_rebounds`, `player_assists`, `player_threes`
  y `player_points_rebounds_assists` (entre otros), pero son mercados
  adicionales por evento (`/events/{id}/odds`), limitados a deportes de
  EE. UU. y casas seleccionadas; su lista EU no incluye Winamax ES ni
  DAZN Bet/YoSports. Sirve como referencia de líneas de jugador, no
  como cuota .es. Fuente:
  https://the-odds-api.com/sports-odds-data/betting-markets.html
- **odds-api.io (de pago)**: su referencia de mercados de baloncesto
  incluye un mercado genérico **Player Props** (prepartido y directo),
  con jugador + estadística en la etiqueta, línea `hdp` y precios
  over/under. **No verificado** que Winamax ES/DAZN Bet ES/YoSports ES
  publiquen props NBA concretas dentro de este proveedor.
  Fuente: https://odds-api.io/markets/basketball

Estadísticas para proyectar (ya investigadas arriba): NBA Stats
oficial (medias recientes, minutos, ritmo, defensa rival), informe
oficial de lesiones y RotoWire (quintetos/minutos esperados). El
modelo plantilla está en `bot/player_props.py`, sin validar.

---

## Actualización 2026-12-16: fuentes gratuitas integradas y candidatas

Investigación a petición de el usuario. Regla aplicada: coste cero, sin
scraping contra términos, sin bajar la doble confirmación y Winamax ES
como única cuota apostable. Lo integrado va **en sombra/contexto**
(`bot/free_sources.py`, `python3 main.py --fuentes-gratis`, exportación
`data/contexto-fuentes.json`, refresco blando al empezar escaneo/estudio
y pestaña Fuentes en GitHub Pages). Ninguna fuente nueva crea alertas.

### Integradas ya, sin cuenta ni clave

| Fuente | Qué aporta en llano | Límite/licencia | Fiabilidad/uso |
|---|---|---|---|
| ESPN summary | Sede/ciudad; alineación/formación de fútbol cuando ESPN la publica cerca del inicio; tiros, tiros a puerta, córners, faltas y posesión tras el partido; medias de equipo y lesiones NBA antes; árbitros NBA cuando aparecen (verificado sobre todo tras el partido, no como designación previa fiable). | API pública no oficial, sin SLA; términos ESPN. | Media-alta para contexto; nunca única confirmación. |
| Open-Meteo | Clima a la hora del partido de fútbol: temperatura, probabilidad/cantidad de lluvia, viento y rachas. | Gratis no comercial con límites publicados; datos CC BY 4.0 y atribución obligatoria. Si algún día se monetiza, plan de pago. | Alta como previsión; contexto, no señal. |
| Hoops Menu Travel API | NBA: millas, back-to-backs, 3-en-4, 4-en-6, 5-en-7, husos, desventaja de descanso e índice de dificultad por equipo. | Sin clave; CC BY 4.0 con atribución. | Media-alta para fatiga/calendario. |
| Hoops Nightly Open Data | NBA: defensa contra G/F/C temporada y últimos 5; minutos de rotación perdidos por bajas. | Sin clave; analítica derivada CC BY 4.0 con atribución; no licencia datos subyacentes ni es oficial. | Media; estimaciones en sombra. |
| OpenFootball / football.json | Contraste de calendario/resultados de las cinco ligas. | Sin clave; CC0; comunitario y puede retrasarse. | Media; respaldo/contraste. |
| OpenLigaDB | Contraste Bundesliga: tabla, goleadores, calendario/resultados. | Sin clave para leer; datos ODbL con atribución/share-alike; comunitario sin SLA. | Media; solo Bundesliga. |

Verificación en vivo 2026-12-16: foto de 96 h con 24 partidos de
fútbol y 24 NBA, clima en 23 de fútbol, fatiga/defensa NBA en 22,
OpenFootball OK en las cinco ligas y OpenLigaDB OK. En ventana de 36 h
esa noche no había fútbol y sí 16 NBA. Las alineaciones de fútbol aún
no estaban publicadas a 2-3 días: ESPN las publica cerca del inicio,
así que el valor real se medirá en escaneos próximos al partido.

### Candidatas gratuitas que necesitan cuenta/clave de el usuario

No se creó ninguna cuenta. Si el usuario quiere, se crean una a una y la
clave va por la vía segura, nunca por el chat. Orden recomendado:

1. **PitchAPI** — la mayor mejora potencial de fútbol: xG/xGOT por
   tiro, coordenadas, PPDA, ritmo/tempo, field tilt, alineaciones
   previstas (~48 h) y confirmadas, árbitro y stats jugador/equipo.
   Gratis: 15.000 peticiones/día, 600/min, temporada actual y anterior,
   77 ligas, sin tarjeta según su página. Cautela: servicio nuevo, sin
   SLA y declara que no es feed licenciado para apuestas/broadcast.
   Uso: 2-4 semanas en sombra contra ESPN antes de que afecte a nada.
2. **PulseScore** — referencia de cuotas: BASIC gratis 500/mes, lista
   Winamax (ES), PS3838 (familia Pinnacle), Betfair y Polymarket.
   Términos permiten bots/alertas y mostrar datos en producto propio;
   prohibido revender el feed. Fiabilidad no probada: confirmación,
   nunca única fuente. Presupuesto ejemplo: PS3838 en 6 competiciones
   × 2 escaneos/día × 30 días = 360/500.
3. **DunkAPI** — NBA: pace/ORtg/DRtg/Four Factors, quintetos
   Expected/Confirmed, lesiones con timestamp, on/off, descanso/viaje
   y árbitros históricos. Gratis: 500 créditos/mes sin tarjeta;
   lesiones/quintetos 2, team stats/descanso 5, props/cuotas 10.
   Permite guardar/modelar/mostrar derivados; no redistribuir feed
   crudo. Box scores diarios, no sustituye frescura ESPN.
4. **PinnFeed Free** — referencia sharp NBA/fútbol mercados principales:
   1.000/día, 30 s de retraso, sin props en free. Tercero no afiliado a
   Pinnacle; riesgo de continuidad.
5. **The Odds API** — 500 créditos/mes sin tarjeta; Pinnacle/Betfair EU
   como referencia y fotos de cierre/CLV. Crédito = mercados × regiones.
   Sin Winamax ES; Pinnacle puede venir con retraso según su lista.
6. **football-data.org** — respaldo calendario/resultados/clasificación
   cinco ligas; 10 llamadas/min, resultados con retraso, atribución
   obligatoria. Sin xG/bajas/alineaciones en free.
7. **KickoffAPI / Highlightly** — afirman bajas/alineaciones/árbitro con
   100/día. Cobertura por liga sin validar; solo probar en sombra y
   tratar “sin bajas” como dato ausente si no cubre.
8. **BALLDONTLIE** — free 5/min solo equipos/jugadores/partidos NBA;
   útil para descanso, insuficiente para stats/lesiones/lineups.

### Backtesting/modelo, no feed actual

- **football-data.co.uk**: CSV históricos con tiros, córners, tarjetas,
  árbitro y cuotas de cierre. Solo uso privado/personal o académico,
  descarga manual o ligera máximo dos veces/semana; no comercial ni
  productos de entrenamiento con bots/IA según su política. Sus cuotas
  Pinnacle recientes se avisan poco fiables desde julio de 2025.
- **Wyscout 2017/18**: eventos cinco ligas, CC BY 4.0 citando paper;
  base legal para entrenar xG propio, pero antigua.
- **StatsBomb Open Data**: xG/eventos excelentes en competiciones
  seleccionadas; investigación/no comercial, atribución/logo, no
  redistribuir; no es temporada actual completa.

### Descartadas o solo manuales

- **API-Football/API-Sports free**: 100/día y todos los endpoints, pero
  el free no incluye la temporada actual (en 2026, temporadas
  2022-2024 según su guía). No sirve para escaneo vivo a coste cero.
- **Understat**: xG histórico valioso, pero sin API oficial ni licencia
  abierta, robots restrictivo y caída reportada en noviembre de 2026.
  No scraping.
- **FBref**: perdió xG/avanzadas de Opta en enero de 2026.
- **FotMob/Sofascore/WhoScored/Flashscore/Transfermarkt/
  Basketball-Reference**: consulta manual; sin API gratuita con licencia
  clara para automatizar.
- **Polymarket/Kalshi directos desde España**: no apostar ni rodear
  bloqueos; DGOJ abrió expediente y ordenó bloqueo cautelar en 2026.
  Polymarket solo como referencia secundaria vía agregadores ya usados.
- **SportsGameOdds**: props NBA free pero pide tarjeta al registrarse.
- **Betfair Exchange ES delayed key**: referencia legal DGOJ, pero exige
  cuenta verificada, sesión corta y login con certificado; integración
  pesada y nunca colocar apuestas por API.

### Siguiente paso recomendado

**PitchAPI** quedó creado y conectado el 2026-12-16 (clave gratuita
vía segura, 15.000/día verificadas, IDs de las cinco ligas fijados
y xG/alineaciones en sombra en `bot/pitchapi_shadow.py`). Después
**PulseScore** o
**The Odds API** como segunda referencia/CLV. Medir cobertura y
frescura 2-4 semanas antes de que ninguna pueda crear o vetar alertas.
