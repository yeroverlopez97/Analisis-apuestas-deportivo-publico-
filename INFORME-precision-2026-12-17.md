# Informe precisión / picks de altísimo valor — 2026-12-17

Trabajo en sombra, coste cero, **0 peticiones OddsPapi** (quedan
138/250, semáforo ámbar). Sin tocar `bot/pagina_github.py`, `docs/` ni
artefactos (UI en curso: `pagina_github.py` y la copia pública se
modificaron a las 14:21 durante este trabajo). Solo archivos nuevos:

- `bot/calibration_audit.py` + `tests/test_calibration_audit.py`
  (`python3 -m bot.calibration_audit --json data/auditoria-calibracion.json`)
- `bot/shadow_sources.py` + `tests/test_shadow_sources.py`
  (`python3 -m bot.shadow_sources` → `data/fuentes-sombra-extra.json`)
- Salidas: `data/auditoria-calibracion.json`,
  `data/fuentes-sombra-extra.json`

Suite completa: **235 tests OK** (1 skipped). Health: OK, CLV n=0,
114 evaluaciones pasadas sin cerrar (reintento al empezar escaneo).

**GitHub: no sincronizado a propósito.** La copia pública se estaba
actualizando por el trabajo UI; subir ahora arriesga pisarlo. Al
cerrar la UI, sincronizar estos 4 archivos nuevos (aditivos, sin
secretos ni datos personales, verificado por grep) a privado y
público limpio.

## Cobertura real medida (evaluaciones deduplicadas)

- 21 partidos, 272 líneas de prop únicas, 804 lados evaluados
  (984 filas brutas; el reescaneo no infla).
- NBA 14 partidos/709 lados; fútbol solo 7 partidos/95 lados
  (Serie A 4, LaLiga 1, Premier 1, Bundesliga 1; **Ligue 1 y UEFA
  aún 0 evaluados** pese a estar en alcance). El presupuesto
  OddsPapi (~4,3/hueco) y la preselección PropLine están dejando el
  fútbol casi sin mirar: ahí hay cobertura que ganar sin bajar el
  listón, repartiendo huecos por competición.
- Estados: 10 alerta, 64 cerca, 730 sin valor. Todas las alertas son
  props de rebotes/triples; puntos/asistencias/PRA siguen a cero en
  el feed Winamax ES (límite del feed, no del modelo).
- Referencias de partido: 200 lados Pinnacle+Polymarket, 72 solo
  Polymarket, 4 solo Pinnacle. Una sola referencia bloqueó 5.

## Descartes por motivo (794 lados no-alerta)

Principal: ni modelo ni frecuencia ven valor 398; cuota bajo la
probabilidad justa 252; EV del modelo bajo el mínimo de props 112;
muestra insuficiente 7; una sola referencia 5; cuota larga 3.
Menciones (varios bloqueos por selección): EV conservador bajo 103,
frecuencia no supera con margen 73, forma reciente contradice 48,
minutos/rol y lesión/duda en menciones menores, EV demasiado alto
(sospecha de error) 7. El listón está haciendo su trabajo: el
descarte dominante es «no hay valor», no un filtro burocrático.

## Calibración (un lado por línea, sin contar complementos)

Contar ambos lados infla n al doble y fuerza ~50 % de acierto; la
auditoría nueva lo corrige (props: lado over; partido a dos vías:
primer resultado; 1X2 aparte).

- Picks alerta cerrados en evaluaciones: n=7, 5-2, acierto 71,4 %
  frente a 64,3 % predicho, ROI plano +24,3 %. (El panel cuenta
  12 alertas, 6-3 cerradas: fuentes distintas, no mezclar.)
- Picks cerca cerrados: n=37, acierto 56,8 % frente a 59,0 %
  predicho, ROI plano +3,7 %. Muestra pequeña: no justifica bajar
  el listón ni subirlo.
- **Hallazgo a vigilar:** el modelo sobreestima el lado «over»,
  sobre todo triples: over triples n=81, predicho 48,9 %, real
  37,0 % (under espejo 63,0 % frente a 51,1 %); rebotes over
  43,8 % frente a 47,8 %. Explica que las alertas sean mayoría
  «menos de». Hipótesis: asimetría media/mediana en conteos bajos
  de triples y encogido insuficiente hacia mercado en overs.
  **No se cambia ninguna regla todavía** (n aún corto); se propone
  seguir midiendo over/under por familia en sombra y, con
  n≥150 líneas, probar encogido asimétrico para over de triples
  en backtest antes de tocar `precision.py`.
- EV por tramos (un lado): no monótono y con n pequeño en positivo;
  sin valor demostrado todavía. CLV sigue **n=0**: sin foto de
  cierre ≤60 min no hay CLV medible y no se inventa.

## Fuentes nuevas integradas en sombra (verificadas en vivo)

1. **Fantasy Premier League** (`bootstrap-static`, JSON público sin
   clave, no documentado oficialmente — misma clase que ESPN).
   683 jugadores, 61 señalados relevantes (≥90 min o probabilidad
   parcial de jugar) de 202 brutos; el filtro evita contar salidas
   de plantilla como bajas clave. Tapa el hueco de lesiones de
   fútbol **solo en Premier**; no extrapolar a otras ligas/UEFA.
   Uso: contexto y contraste contra ESPN/PitchAPI 2-4 semanas
   antes de que pueda vetar nada.
2. **Polymarket Gamma directo** (API pública documentada, lectura
   sin clave; solo referencia, nunca apostable desde España).
   Ventana 72 h por fecha: NBA 708 mercados líquidos de 1.541
   vistos en 20 eventos (los 3 partidos de esta noche incluidos,
   con props), fútbol 130 de 241. Descartes fail-closed por
   liquidez <1.000 $, fuera de ventana, precio inválido o no
   binario; casado con partido solo si es único e inequívoco.
   Valor: auditar la referencia y preparar foto de cierre sombra
   sin gastar OddsPapi. Ejemplo de cordura: Hawks-Nuggets Gamma
   38,5/61,5 frente a referencia del estudio 37,5/62,5.

## Fuentes evaluadas y descartadas (con motivo)

- **Kalshi**: datos públicos, pero sus términos prohíben agregar/
  almacenar para uso distinto al propio trading. Descartada legal.
- **Smarkets/Matchbook/Betfair**: API con aprobación/cuenta y
  prohibición de scraping/benchmarking; Smarkets cobra activación.
- **balldontlie gratis**: solo equipos/jugadores/partidos;
  lesiones y stats son de pago. No aporta sobre ESPN.
- **ClubElo**: CSV gratis pero HTTP, caídas/Cloudflare en 2026 y
  fixtures desactivado. **beyondELO** (CC BY 4.0, 100/día) y
  **football-data.org** (12 competiciones incl. Champions, 10/min,
  sin Europa/Conference) y **API-Football** (100/día) necesitan
  cuenta/clave gratuita del usuario por vía segura: recomendadas
  como siguiente paso, no integradas sin esa clave.
- **Sleeper**: API documentada para NFL; NBA no documentado.
  No integrar a ciegas.
- Scraping (Understat, WhoScored, FotMob/Sofascore, OddsPortal):
  sin API oficial/condiciones claras; contraste manual, no bot.

## Siguiente paso propuesto (coordinar con UI, no hecho aquí)

1. Cablear `shadow_sources` en el refresco de contexto gratuito y
   capturar foto Gamma ≤60 min antes del inicio como **cierre
   sombra etiquetado** (CLV sombra separado del CLV oficial).
2. Repartir huecos OddsPapi garantizando fútbol/UEFA cuando haya
   partidos en ventana, usando PropLine+Gamma para preseleccionar
   y gastar solo en confirmar Winamax ES.
3. Pedir claves gratuitas al usuario (vía segura) de beyondELO y/o
   football-data.org si quiere Elo/estructura con licencia clara.
4. Re-auditar calibración over/under tras cada semana de escaneos
   con `bot/calibration_audit.py`; ningún cambio de umbrales sin
   n suficiente y backtest.
