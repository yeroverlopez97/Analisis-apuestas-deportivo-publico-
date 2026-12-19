# Operaciones, calidad y economía: guardarraíles y KPIs

Documento de trabajo de los departamentos 3 (calidad/erratas/UX),
4 (económico/bankroll/costes) y 7 (operaciones/escaneos) de
`docs/departamentos.md`. No contiene cantidades personales: el
bankroll se expresa en unidades (U), así este fichero puede ir a la
copia pública sin filtrar datos privados. Ninguna regla de aquí
coloca apuestas, gasta dinero ni cambia umbrales o stakes: eso
sigue necesitando el OK expreso del usuario.

## Foto de presupuesto OddsPapi (2026-12-16, hora canaria)

Verificado sin red ni gasto con `python3 main.py --health`:
**96/250 peticiones usadas, quedan 154** (38 % consumido).

- Quedan 16 días de mes contando hoy: 32 huecos a 2 escaneos/día,
  más el escaneo extra de los domingos 20 y 27 (34 huecos en total,
  sin contar estudios extra, que tiran del mismo presupuesto).
- Sostenible: 154 / 34 ≈ **4,5 peticiones por hueco**. El tope
  automático (`pacing_cap`) ya recorta hoy a 4 por escaneo; el
  objetivo de 6 solo cabe cuando sobra presupuesto.
- Conclusión llana: el mes llega, pero sin margen para pruebas con
  red. Cada escaneo o estudio manual «para probar» se come un hueco
  de un escaneo programado.

## Guardarraíles de coste (coste cero)

1. **Antes de gastar, gratis**: `--health`, tests y `--demo` no
   gastan peticiones. `--scan`, `--estudio` y `--oddspapi-check`
   sí gastan: no se lanzan a mano para probar, solo si sustituyen a
   un hueco programado o el director lo decide sabiendo el coste.
2. **Nunca saltarse el pacing** (`--scan-max-requests`) sin anotar
   el motivo y qué hueco futuro se sacrifica.
3. **Semáforo de presupuesto** (lo calcula `--health` como aviso,
   sin tumbar el bot): ratio = peticiones restantes / huecos que
   quedan del mes (2/día + domingo extra).
   - Verde (≥6/hueco): ritmo normal.
   - Ámbar (4–5,9): sostenible con el recorte automático; nada de
     extras manuales. **Es el estado a 2026-12-16 (4,5).**
   - Rojo (2–3,9): degradar a lo inminente; avisar al usuario en el
     siguiente escaneo, no esperar a agotar.
   - Crítico (<2): parar escaneos no inminentes y decidir con el
     usuario; nunca pagar ni crear claves nuevas sin su OK.
4. **Cero gasto nuevo** sin OK: ni datos de pago, ni otra casa en
   modo sombra, ni subir el plan. Polymarket y Pinnacle son solo
   referencia; la única casa vigilada es Winamax ES.
5. El directo **no está cubierto** en el plan gratuito (403 en
   partidos empezados): no presentarlo como cubierto en ningún
   texto. El escaneo conectado es prepartido.

## Guardarraíles de bankroll (en unidades, sin cantidades)

Plan vigente expresado en unidades para poder publicarlo:

- 1 U = unidad base acordada en privado; pick simple con alerta:
  1 U; prop NBA: máximo 0,5 U; combinada doble: solo si cada pata
  tiene valor por sí sola.
- Máximo 3 apuestas al día. Parada del día: −3 U. Parada de la
  semana: −6 U. Al tocar una parada se para, sin «recuperar».
- Si el bankroll cae al nivel de bajada acordado en privado, la
  unidad baja al escalón siguiente; nunca sube tras una racha.
- Ninguna alerta cuenta como apuesta ni entra en el bankroll sin
  confirmación del usuario. El ROI del panel es plano e
  **hipotético** (1 U por cerrada) y se etiqueta siempre así.
- Cambios de stake o de unidad: solo en la sesión semanal, con
  muestra cerrada suficiente (ver KPIs) y OK expreso. La mejora de
  stake según valor conservador sigue pendiente de verla juntos.

## KPIs (qué se mira, dónde y qué es «bien»)

| KPI | Fuente | Bien | Cuándo / dueño |
|---|---|---|---|
| Salud sin red | `--health` | OK, 0 fallos | Cada escaneo / operaciones |
| Frescura de exportaciones | `--health` (edad en horas) | ≤18 h; aviso si falta hora o es vieja, no darla por al día | Cada escaneo / calidad |
| Decisión de Inicio (Pages) | `docs/index.html` regenerada | Veredicto + semáforo por bloque (verde ≤6 h, ámbar ≤12 h, rojo >12 h) + cuenta atrás; ninguna caducada encabezando ni copiable | Tras cada escaneo / calidad |
| Explicación por pick | Tarjetas Pages (Ver respaldo) | 4 pasos (qué miro / por qué / qué lo tumba / qué comprobar) solo con datos de la foto; dato que falta se dice | Tras cambios / calidad |
| Duplicados y caducadas vigentes | `--health`, panel | 0 y 0 | Cada escaneo / calidad |
| Alerta visible en panel antes del partido | Panel «Alertas vigentes» | 100 %, una sola vez | Cada escaneo / operaciones |
| Resultados contados sin reclamar | Cierre automático + aviso | 100 % en el escaneo siguiente | Cada escaneo / operaciones |
| Peticiones por escaneo vs pacing | Salida del escaneo | ≤ tope automático | Cada escaneo / económico |
| Ratio presupuesto/huecos | `--health` (aviso) | ≥4; rojo si <4 | Semanal / económico |
| Coste en dinero | — | 0 € siempre sin OK | Semanal / económico |
| Cobertura declarada | Salida escaneo/estudio | 6 competiciones y 5 props NBA, también a cero con motivo | Cada escaneo / datos |
| Último partido incluido en el respaldo | Tarjetas del panel | Siempre visible | Tras cambios / calidad |
| Muestra cerrada (alertas y evaluaciones deduplicadas) | `panel-rendimiento.json` | Creciendo; no concluir con n<50 por segmento | Semanal / matemáticas |
| Calibración: acierto vs probabilidad justa media | Rendimiento | Diferencia pequeña y explicada | Semanal / matemáticas |
| ROI plano hipotético con su n | Rendimiento | Solo con n y etiqueta «hipotético» | Semanal / económico |
| CLV medio con su n | Rendimiento | n creciendo; hoy n=0, no inventar cierre | Semanal / matemáticas |
| Tests | `python3 -m unittest discover -s tests` | Todos OK (1 omitido conocido) | Tras cada cambio / calidad |
| Privacidad pre-publicación | Revisión manual | Sin correo, secretos, cantidades de bankroll ni nombre en la copia pública (ojo: README, `panel/README.md`, `fuentes-informacion.md` y notas de `config.json` citan el nombre en la copia privada: excluir o limpiar antes de publicar) | Antes de publicar / riesgo |
| Textos sin promesa | Revisión manual | Ningún texto dice «valor demostrado», «seguro» ni beneficio; ROI siempre «hipotético» con su n y muestra pequeña si n<50 | Antes de publicar / riesgo+calidad |

## Checklist semanal (lunes, sesión ya existente)

No se crea otra sesión: esto se repasa dentro de la sesión de
investigación de los lunes, en este orden y en llano.

- [ ] `--health`: OK o fallos explicados; ratio de presupuesto y
      semáforo; peticiones gastadas la semana anterior vs huecos.
- [ ] Escaneos de la semana: ejecutados los programados (mañana,
      noche y domingo, hora canaria); resultados contados todos.
- [ ] Alertas: visibles antes del partido, sin duplicados ni
      caducadas como apostables; pendientes de cierre con motivo.
- [ ] Rendimiento: n cerradas, calibración, ROI hipotético con n,
      CLV con n; decir «muestra pequeña» cuando n<50, sin vender
      valor no demostrado.
- [ ] Cobertura: competiciones y props a cero con motivo («sin
      línea activa en el feed»), nunca líneas inventadas.
- [ ] Bankroll en unidades: paradas respetadas, ninguna alerta
      contada como apuesta sin confirmación, sin cambios de stake
      sin OK.
- [ ] Calidad: erratas y textos revisados en lo cambiado esa
      semana; panel verificado en móvil si hubo cambios.
- [ ] Coherencia: README, `docs/` y notas de `config.json` dicen lo
      mismo que hace el sistema (casa vigilada, directo, canal de
      alertas, horarios). Si algo cambió, se corrige el texto en la
      misma semana.
- [ ] Privacidad: nada personal en lo compartido/público; revisar
      los ficheros que citan el nombre antes de copiar a público.
- [ ] Cierre en llano para el usuario: qué va bien, qué no, y una
      sola decisión pendiente como máximo.

## Checklist por escaneo (resumen)

1. Cierre automático de resultados y aviso de entradas/falladas.
2. Presupuesto antes/después y tope aplicado, en la salida.
3. Alertas nuevas solo con doble confirmación y respaldo visible;
   verificarlas en el panel antes de darlas por entregadas.
4. Si no hay alertas, decirlo: es un resultado válido, no un fallo.
5. Errores o presupuesto en rojo: contarlos en ese mismo aviso.

## Deuda de coherencia conocida (no tocar sin director)

- `config.json` conserva campos del camino histórico (directo por
  polling, The Odds API, DAZN Bet/YoSports, canal Telegram) que ya
  no describen la operación conectada (OddsPapi prepartido, solo
  Winamax ES, alertas por el chat porque Telegram sigue sin
  conectar). Las notas del fichero lo aclaran; cambiar los valores
  exige tocar código y tests, y no se hace en una pasada documental.
- El pacing reparte entre 2 huecos/día y no reserva para el
  escaneo extra del domingo ni para estudios: el semáforo de
  `--health` sí los cuenta como huecos, para avisar antes.

## Auditoría datos/frescura+operaciones (2026-12-16, 20:16 Canarias)

Foto sin red ni gasto (`--health` + exportaciones + SQLite):

- Salud OK; 9 alertas exportadas (1 vigente con respaldo y
  frecuencia, 8 cerradas), 0 duplicadas, 0 caducadas como vigentes.
  Exportaciones de hace ~4 h (foto de las 16:21; el siguiente hueco
  es el escaneo de las 21:15). Estudio del día: 11:17.
- Presupuesto: 96/250, quedan 154 para 34 huecos (4,5/hueco,
  semáforo ámbar). El pacing recorta a 4/escaneo; sin extras
  manuales con red. CLV n=0 (sin cuota de cierre todavía, honesto).
- Cobertura declarada 5/5 ligas y 5/5 props, pero el histórico
  evaluado es desigual: Bundesliga y Ligue 1 a 0 evaluaciones y
  puntos/asistencias/PRA a 0 líneas evaluadas (solo rebotes y
  triples). La foto del feed (`prop_coverage_snapshots`) sigue sin
  registrar: la primera prueba real es el escaneo de esta noche;
  hasta entonces no decir «sin líneas en el feed».
- Cierre: 456/648 evaluaciones cerradas (352/538 deduplicadas);
  18 pasadas sin cerrar, todas props NBA sin partido del jugador
  en el gamelog ESPN (3 partidos, el más viejo del 2026-12-14).
  Se reintentan al empezar cada escaneo/estudio; si un jugador no
  jugó, ESPN no lo distingue de un nombre que no casa.
- Caché ESPN: 133 MB en 4 días y creciendo; los ficheros diarios
  viejos nunca se releen. Desde esta auditoría, al escribir caché
  se borran los de hace más de 2 días (`bot/daily_cache.py`, solo
  patrón `AAAA-MM-DD-*.json`); la limpieza real ocurre en el
  próximo escaneo/estudio que descargue algo.

Mejoras aplicadas en esta pasada (con tests, cero gasto):

1. `--health` verifica cobertura declarada (5 ligas + 5 props;
   faltar una es fallo), respaldo de la vigente (`reason` fallo si
   falta, frecuencia aviso), observación del feed (sin registrar o
   >48 h = aviso) y evaluaciones pasadas sin cerrar (aviso con n).
2. Limpieza de caché diaria ESPN (hoy+ayer) en ambos clientes.
3. Esta foto y los KPI de arriba quedan como referencia semanal.

Pendiente de decisión del director (no tocado): el pacing no
reserva para el domingo extra ni estudios (deuda ya anotada);
incluir los domingos bajaría el tope de principio de mes de 4 a 3
peticiones/escaneo a cambio de repartir exacto. Hoy no cambia
(4 en ambos cálculos).

## Mejora diferenciadora Pages (2026-12-17)

Inicio pasa a pantalla de decisión (veredicto, siguiente acción,
semáforo de frescura por bloque envejecido en el navegador y cuenta
atrás/caducidad en servidor y en vivo), cada pick lleva explicación
IA en cuatro pasos sin inventar datos, y se pliega lo secundario
(leyenda, reglas MyMatch, rachas tras 8 visibles, PitchAPI tras 3)
para recortar scroll. Accesibilidad: salto al contenido, foco al
título por pestaña, estados aria y movimiento reducido. Sin cambios
de umbrales, casa (solo Winamax ES), doble confirmación, MyMatch
4-5 patas con EV honesto ni fuentes en sombra. Verificación: tests
completos + `--health` + regenerar Pages y leer la URL en vivo; si
Pages sirve la foto anterior, decir caché/retraso, no darla por
actualizada.
