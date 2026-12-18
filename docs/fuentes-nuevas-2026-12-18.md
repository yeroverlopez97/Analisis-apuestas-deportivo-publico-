# Fuentes gratuitas nuevas — fútbol y NBA (2026-12-18)

Búsqueda web de páginas y fuentes **gratis** con valor estadístico,
por separado para fútbol y NBA, verificando términos y límites en
las páginas de cada proveedor. **No se creó ninguna cuenta, no se
gastó nada y no se tocó PulseScore** (va aparte). Reglas intactas:
coste cero, Winamax ES única cuota apostable, doble confirmación
para alertar y toda fuente nueva entra **en sombra** (contexto y
auditoría; nunca crea ni promueve alertas).

Ya integradas antes y no repetidas aquí: ESPN, Open-Meteo, Hoops
Menu/Nightly, OpenFootball/OpenLigaDB, PitchAPI, DunkAPI, FPL,
Polymarket Gamma y PropLine.

## Veredicto en corto

| Deporte | Fuente | Veredicto |
|---|---|---|
| NBA | **LUMA Basketball Research (ARC/LOKI)** | **Integrada en sombra sin clave** (`bot/extra_sources_shadow.py`). Verificada en vivo una vez; después el servidor cortó conexiones (ver fiabilidad). |
| Fútbol | **beyondELO** | **Código preparado y probado, sin clave**: exige cuenta gratuita. Es la primera cuenta que merece la pena crear. |
| Fútbol | ClubElo | No integrada: su API CSV no respondió hoy y lleva meses inestable; licencia sin verificar. |
| Fútbol | StrikerAPI, FootyStats, PlayerElo, FootballAPI.org | Candidatas con clave gratuita; orden y límites abajo. No integradas. |
| Fútbol | 11footy, openplay | Datasets de backtest valiosos; no son feed vivo. No integrados. |
| NBA | Informe oficial de lesiones y árbitros NBA | Valor alto, **consulta manual**: términos de NBA.com no amparan base automatizada. |
| NBA | Keel Stats, DARKO, EPM, PBPStats, BALLDONTLIE | Manual o clave; no integrados (motivos abajo). |

Exportación nueva: `data/fuentes-nuevas-sombra.json` con
`python3 -m bot.extra_sources_shadow` (caché 24 h, fallo blando por
fuente, 0 peticiones OddsPapi). Health avisa si la foto falta, pasa
de 36 h o LUMA viene sin datos; beyondELO sin clave es estado
esperado, no aviso. **No se tocó el panel ni GitHub**: la foto es
local hasta que se decida mostrarla, con sus atribuciones.

---

## 1. Fútbol

Huecos que se buscaban tapar: fuerza comparable entre ligas para
UEFA, lesiones/alineaciones fuera de Premier (FPL solo cubre
Premier), árbitro y tarjetas/córners por equipo, y xG de contraste
(PitchAPI ya da xG en sombra).

### 1.1 beyondELO — preparada, falta clave gratuita ⭐

- Qué aporta: Elo de clubes de 55 países UEFA comparable entre
  ligas, con desviación (RD) y ventaja local (HFA) por club, Elo de
  jugador, historiales y CSV completos. Es justo el prior de fuerza
  que falta en cruces Champions/Europa/Conference, donde el modelo
  doméstico no se valida entre ligas.
- Términos/límites verificados en su documentación: datos
  **CC BY 4.0** (uso comercial permitido con atribución
  «beyondELO (https://beyondelo.com)»), API REST de solo lectura,
  clave gratuita de cuenta con **10 peticiones/min y 100/día**
  (compartidas por IP entre cuentas gratuitas), hasta 3 claves.
  Sus resultados/alineaciones de origen son de FotMob según su
  página «About»: el Elo es suyo, el dato crudo no.
  Docs: https://beyondelo.com/developers ·
  Términos: https://beyondelo.com/terms ·
  FAQ: https://beyondelo.com/faq
- Integración: `fetch_beyondelo` en `bot/extra_sources_shadow.py`
  está probado con fixtures (parser de las cinco ligas, cabecera
  `X-API-Key`, caché 24 h sin guardar la clave en disco). Sin
  `BEYONDELO_API_KEY` en el entorno **no hace ninguna petición** y
  la exportación lo declara `preparada_sin_clave`. Con clave haría
  1 petición/día (`GET /v1/clubs?ranked=true&per_page=1000`),
  filtrando ENG/ESP/GER/ITA/FRA en local.
- Pendiente del usuario: crear la cuenta gratuita, generar la clave
  y guardarla por la vía segura (nunca por el chat). Sin verificar
  en vivo hasta entonces: no dar sus Elo por buenos sin contrastar
  2-4 semanas contra resultados y el modelo propio.

### 1.2 ClubElo — no integrada (API caída hoy)

- Qué aportaría: Elo histórico de clubes en CSV sin clave
  (`api.clubelo.com/{fecha}`), el clásico prior entre ligas.
- Verificación de hoy: una petición de prueba a la foto del día
  terminó con la conexión cerrada sin respuesta. Encaja con lo
  publicado: 502 desde septiembre de 2026, retos Cloudflare,
  endpoint de fixtures desactivado y proyectos añadiendo
  sustitutos locales. Además no consta licencia de uso
  comercial/apuestas verificada y el acceso es HTTP.
  Ficha: https://sportdex.net/providers/clubelo-api/ ·
  Caída documentada: https://github.com/machina-sports/sports-skills/pull/134
- Veredicto: no construir sobre una API que no responde. La página
  web sigue sirviendo como consulta manual de Elo. Si revive con
  licencia clara, beyondELO ya cubre el mismo hueco mejor.

### 1.3 Candidatas con clave gratuita (no creadas)

En orden de interés para los huecos reales:

1. **StrikerAPI** — 500 créditos/mes gratis sin tarjeta; cada
   llamada cuesta 1-25 créditos. Trae disponibilidad/lesiones,
   alineaciones, oficiales (árbitro), xG propio por tiro,
   proyecciones y props de goleador en cinco ligas + UEFA. Es la
   que mejor taparía lesiones fuera de Premier. Cautelas: servicio
   nuevo, datos de origen ESPN/The Odds API según directorios, y
   500 créditos dan para decenas de llamadas al mes, no para
   escaneo diario completo: sería consulta selectiva en sombra.
   Docs: https://strikerapi.com/docs
2. **FootyStats API** — gratis solo Premier League, 180
   peticiones/hora, endpoints limitados: córners, tarjetas, BTTS,
   over/under por equipo. Útil para mercados de córners/tarjetas
   en Premier; no cubre las otras cuatro ligas en gratis.
   https://footystats.org/api
3. **PlayerElo** — 500 peticiones/mes gratis sin tarjeta; Elo por
   jugador y entrenador en 176 competiciones. Interesante para
   pesar bajas por jugador; uso comercial solo en planes de pago
   según su página. https://playerelo.football/football-data-api
4. **FootballAPI.org** — clave gratuita de 50 llamadas/día pero
   solo Premier League esta temporada. Redundante con FPL/ESPN.
   https://footballapi.org/documentation/plans-and-limits

Ninguna se integró: sin clave no hay verificación en vivo posible
y el código preparado sin probar contra el servicio real sería
humo. beyondELO es la excepción porque su contrato está
documentado al detalle y el parser quedó probado con su formato
publicado.

### 1.4 Datasets de backtest (no feed vivo)

- **11footy dataset**: ~115.000 partidos de cinco ligas, segundas
  y UEFA desde 2001, con eventos, tiros con xG propio,
  alineaciones, ausencias, árbitros y sedes; se reconstruye tras
  cada jornada. Licencia **CC BY-NC 4.0** (no comercial): encaja
  en investigación privada, no en redistribuir ni monetizar.
  Formato SQLite/CSV por competición: trabajo offline de modelo,
  no escaneo. https://sportsdatastack.com/tools/11footy-dataset/
- **openplay**: eventos con coordenadas y xG propio 2014/15 a
  2025/26, CC BY 4.0 declarado, pero los eventos proceden de
  páginas de WhoScored y esos derechos no están aclarados; foto
  histórica (~941 MB Parquet), sin temporada actual.
  https://sportsdatastack.com/tools/openplay/
- **OpenFootball UEFA** (champions-league, CC0): calendario y
  resultados Champions/Europa/Conference en texto. Hoy la carpeta
  2026-27 devuelve 404 (repo actualizado por última vez en julio
  de 2026): no sirve de contraste vivo esta temporada.
  https://github.com/openfootball/champions-league

### 1.5 Páginas gratis de consulta manual (sin API integrable)

Sin licencia de automatización clara: se consultan a mano, no se
scrapean.

- **xG**: FotMob y SofaScore (xG/xGOT y mapa de tiros por partido),
  Opta Analyst (tablas y artículos), FootyStats (tendencias
  BTTS/over, córners y tarjetas), xG Lab / FUTLO como sustitutos
  de Understat. Ojo: FBref perdió el xG de Opta en enero de 2026 y
  hay informes de Understat caído desde noviembre de 2026; no
  fiar el sistema a ninguno. Resumen:
  https://sportsdatastack.com/fbref-alternatives/
- **Lesiones y once probable**: Squadmind (18 ligas, probabilidad
  de titular), Starting 11 (once probable con % por jugador),
  Scout Specialist (radar de bajas), InjuryWire y Daily IL por
  liga, RotoWire (alineaciones previstas). Útiles para contrastar
  una baja concreta antes de apostar; ninguno publica API gratis
  con términos de reutilización.
  https://squadmind.ai/news/ · https://starting11.com/bundesliga ·
  https://scoutspecialist.com/en/
- **Árbitro y tarjetas**: RefStats/RefOdds (tarjetas por liga y
  árbitro desde football-data.co.uk), Bawler (¿se diferencia el
  árbitro del azar?), StatsBet (tarjetas/partido por árbitro).
  Lección de fondo: con muestras cortas casi ningún árbitro se
  separa del ruido; contexto débil, nunca señal sola.
  https://refstats.app/guides/ ·
  https://bawler.ai/stats/strictest-referees
- **Oficiales de liga/UEFA**: los JSON de `match.uefa.com`
  (partidos, alineaciones, estadísticas) responden sin clave pero
  son ingeniería inversa del sitio; los términos de UEFA limitan
  el uso a acceso privado no comercial. No se automatiza.
  https://uefa.com/termsconditions
- **LaLiga Fantasy**: la app oficial muestra lesionados,
  sancionados y onces probables, pero su API no es pública
  (OAuth para casi todo; lecturas públicas solo por ingeniería
  inversa). No se integra; FPL sigue siendo el único fantasy
  automatizado y solo cubre Premier.
- **TheSportsDB**: clave pública gratuita (30/min) verificada hoy
  con la tabla Premier, pero resultados recortados en gratis y
  términos de «desarrollo y pruebas» (publicar app exige pago).
  Valor bajo frente a ESPN: no integrada.
  https://www.thesportsdb.com/documentation

---

## 2. NBA

Huecos que se buscaban tapar: impacto real de jugador para pesar
bajas (más allá del box score), proyecciones de minutos, árbitro
antes del partido y parte oficial de lesiones con hora.

### 2.1 LUMA Basketball Research — integrada en sombra ⭐

- Qué aporta: **ARC** (impacto regularizado pts/100 posesiones,
  con desglose ataque/defensa) y **LOKI** (rating predictivo con
  rangos 80/90 % y evidencia), además de on/off, WOWY, quintetos
  y box scores históricos. Para el bot sirve para pesar cuánto
  pierde un equipo sin su estrella y contrastar fuerza de
  plantilla; no da lesiones ni minutos previstos.
- Términos/límites verificados en su página de desarrolladores:
  **sin clave, 25 consultas/día por IP**; clave gratuita por
  correo (sin cuenta) sube a 1.500 consultas y 250.000 filas/día.
  Uso en otros proyectos permitido con crédito
  «LUMA Basketball Research, <modelo>»; salidas congeladas en
  GitHub bajo CC BY 4.0. Modelos propietarios: prohibido intentar
  reconstruirlos, solo consumir números publicados.
  https://lumahoops.org/developers?try=games ·
  Guía de datos: https://lumahoops.org/llms-full.txt
- Integración: 2 consultas SQL fijas y acotadas (máx. 200 filas,
  límite de LUMA) por exportación con caché de 24 h — tablero
  LOKI completo y ARC ventana 2 temporadas de jugadores con
  ≥300 posesiones — en `bot/extra_sources_shadow.py`. Medias por
  equipo solo sobre jugadores listados y etiquetadas como foto
  parcial, no rating oficial. Fallo de una consulta no tumba la
  otra; 429 o corte = aviso controlado sin reintentos en bucle.
- **Fiabilidad observada hoy, con honestidad**: la primera
  consulta de prueba respondió bien (top-5 LOKI coherente). Las
  siguientes, ya en la exportación, terminaron con conexión
  cortada (`RemoteDisconnected`/`IncompleteRead`), también con
  límites menores. Puede ser límite por IP compartida o
  inestabilidad del servicio nuevo. Por eso va con caché diaria,
  fallo blando y **respaldo automático**: si la API no responde,
  descarga el tablero LOKI R1 congelado de GitHub
  (https://github.com/lumahoops/NBA, CC BY 4.0, caché 7 días),
  etiquetado como foto de pretemporada sin equipo ni ARC. Si los
  cortes se repiten, pedir la clave gratuita por correo
  (decisión del usuario) es el siguiente paso natural antes de
  darle peso en cualquier análisis.

### 2.2 Oficial NBA: lesiones y árbitros — manual, valor alto

- **Informe oficial de lesiones**: la liga publica PDF con hora
  en `official.nba.com` (actualizado varias veces al día de
  partido; estados Out/Doubtful/Questionable/Probable/Available
  con motivo). Es la fuente que manda sobre cualquier feed.
- **Árbitros**: designaciones publicadas la mañana del partido
  (~9:00 ET) en la página oficial de asignaciones; ESPN solo los
  trae tras el partido, así que es el hueco prepartido real.
- Por qué no se automatiza: los términos de NBA.com limitan las
  estadísticas a uso privado no comercial con atribución y vedan
  bases completas actualizadas regularmente sin consentimiento;
  robots.txt bloquea varios agentes automáticos. Se deja como
  **consulta manual** en partidos con alerta candidata, y
  contraste de faltas/totales por árbitro en NBAstuffer,
  RefMetrics, DonaghyEffect o Basketball-Reference (este último
  con límites de robots: 3 s entre peticiones y zonas vedadas).
  https://www.nbastuffer.com/2025-2026-nba-referee-stats/ ·
  https://www.refmetrics.com/nba/ ·
  https://www.donaghyeffect.com/nba/referees

### 2.3 Otras candidatas NBA (no integradas)

- **Keel Stats**: ratings RAPM/Impact, proyecciones de partido y
  minutos, consecuencias de lesiones; MCP gratis sin cuenta para
  temporada actual y anterior. Pero sus términos prohíben copiar
  en bloque/scrapear y lo mejor (props por casa, splits) es Pro
  de pago. Útil como consulta asistida, no como feed del bot.
  https://keelstats.com/mcp · https://keelstats.com/terms
- **DARKO (DPM)**: leaderboard gratis con descarga CSV manual y
  proyecciones diarias; sin API ni licencia de automatización
  localizada. Contraste manual de impacto frente a LUMA.
  https://www.darko.app/about
- **EPM (Dunks & Threes) / LEBRON (BBall Index) / Cleaning the
  Glass / PBPStats**: impacto y quintetos de calidad, pero
  histórico o API tras pago y términos que no permiten scraping.
  Manual.
- **BALLDONTLIE**: gratis 5/min solo equipos/jugadores/partidos;
  lesiones y stats ya son de pago. No aporta sobre ESPN.
  https://nba.balldontlie.io/
- **Proyecciones de props gratis en web** (MatchWiz, Ask Kelly):
  minutos y puntos/rebotes/asistencias previstos por jugador,
  actualizados a diario. Buen contraste manual de una línea
  concreta; sin API ni términos de reutilización, y sus líneas de
  referencia no son Winamax ES.
  https://askkelly.ai/fantasy/nba/tonight
- Listas de referencia para seguir vigilando:
  https://github.com/JovaniPink/awesome-nba-data ·
  https://nbaanalytic.com/articles/free-basketball-data-sources-ranked.html

---

## 3. Qué se hizo en código

- `bot/extra_sources_shadow.py` (nuevo): cliente JSON con caché
  TTL y transport inyectable, LUMA (2 consultas/día máx.), beyondELO
  preparado sin clave (0 peticiones sin clave; 1/día con clave),
  exportación `data/fuentes-nuevas-sombra.json`, formato en español
  y CLI `python3 -m bot.extra_sources_shadow`.
- `tests/test_extra_sources_shadow.py` (nuevo): parsers, límites de
  consulta, medias por equipo, sin-clave-sin-petición, cabecera y
  caché sin guardar la clave, fallos blandos y exportación.
- `bot/health.py`: frescura y contenido de la foto nueva como
  aviso (nunca fallo), con estado de beyondELO.
- `main.py`: el refresco de contexto de cada escaneo/estudio
  regenera la foto solo si pasa de 20 h (máx. ~1/día, fallo
  blando) y hay flag manual `--fuentes-nuevas`.
- No se tocó: panel, GitHub, `docs/departamentos.md` ni umbrales
  de alerta.

## 4. Siguiente paso recomendado (decisión del usuario)

1. Crear cuenta gratuita en **beyondELO** y guardar la clave por la
   vía segura: activa el Elo entre ligas ya preparado.
2. Si LUMA sigue cortando, pedir su **clave gratuita por correo**
   (1.500/día) y guardarla igual; el código la usaría como
   cabecera sin cambiar consultas.
3. Solo después valorar StrikerAPI (lesiones fuera de Premier)
   con su presupuesto de créditos contado antes de integrarla.
4. Medir 2-4 semanas en sombra: ¿el Elo beyondELO y el impacto
   LUMA anticipan algo que el modelo y ESPN no vean? Sin esa
   medición, ninguna de las dos debe vetar ni crear alertas.
