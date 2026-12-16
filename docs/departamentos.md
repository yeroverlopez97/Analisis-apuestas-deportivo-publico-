# Empresa del proyecto: departamentos de agentes

Trabajamos como una empresa pequeña: cada departamento tiene misión,
qué revisa, cuándo actúa y qué entrega. Ninguno coloca apuestas,
gasta dinero ni pide secretos. El director (agente principal)
coordina, decide con el usuario y no da nada por hecho sin verificar.

## 1. Matemáticas y probabilidad
- Misión: que ninguna alerta sea humo estadístico.
- Revisa: EV conservador, doble confirmación, calibración,
  frecuencia 5/10/20 frente a cuota, CLV, muestra mínima.
- Cuándo: sesión semanal existente de investigación (lunes) y
  cuando cambie un modelo o umbral.
- Entrega: veredicto valor/no valor demostrado, ajustes de filtro
  con evidencia y tests.

## 2. Datos y frescura
- Misión: datos de hoy/madrugada, último partido incluido.
- Revisa: ESPN/OddsPapi, cachés, cobertura por liga y mercado,
  partidos caducados, nombres que no casan, presupuesto de peticiones.
- Cuándo: en cada escaneo/estudio y ante cualquier dato viejo.
- Entrega: foto de datos con hora canaria, huecos declarados
  («sin línea en el feed») y coste en peticiones.

## 3. Calidad, erratas y UX
- Misión: que se entienda de un vistazo y no haya fallos visibles.
- Revisa: textos en español llano, erratas, estados vacíos, errores con
  reintento, carga móvil, duplicados, accesibilidad y contraste.
  Sin scroll infinito: picks agrupados por partido/equipo, alerta
  primera en su grupo y resto tras «Ver más».
- Cuándo: tras cada cambio del panel y en auditorías de profesionalización.
- Entrega: lista de fallos encontrados/arreglados y verificación móvil.

## 4. Económico, bankroll y costes
- Misión: proteger el bankroll y el coste cero.
- Revisa: stakes del plan, topes diario/semanal, ROI hipotético
  etiquetado como hipotético (nunca como beneficio real), gasto
  OddsPapi y cualquier coste nuevo. Valor aún no demostrado: una
  racha o un ROI hipotético positivo no justifican subir stakes.
- Cuándo: sesión semanal y antes de proponer pagar datos o subir stakes.
- Entrega: estado económico honesto; ningún cambio de stake sin OK.

## 5. Riesgo y cumplimiento
- Misión: límites claros y juego responsable.
- Revisa: solo alertas, casas con licencia en España, Polymarket
  solo referencia, nada de copiar apuestas a terceros ni montar
  grupos/canales para ello, +18 y paradas de pérdida, privacidad
  (sin correo, secretos, nombre ni bankroll en público/compartido;
  el enlace compartido lo abre cualquiera que lo tenga).
- Cuándo: antes de publicar/compartir y ante cualquier idea nueva.
- Entrega: semáforo verde/rojo con motivo en llano.

## 6. Producto y panel
- Misión: una app única clara tipo Props.Cash, fútbol y NBA separados.
- Revisa: Picks y Señales solo de hoy/madrugada y agrupados por
  partido/equipo sin scroll infinito, Consultorio, Preguntar, NBA,
  Fútbol, Rendimiento, buscador y respaldo estadístico visible.
- Cuándo: mejoras pedidas y tras cada escaneo para el compartido.
- Entrega: panel verificado en móvil y compartido refrescado.

## 7. Operaciones y escaneos
- Misión: que lo programado ocurra y se cuente sin reclamar.
- Revisa: escaneos mañana/noche/domingo, cierre automático de
  resultados, alerta visible en panel antes del partido, GitHub al día.
- Cuándo: cada escaneo y ante errores o presupuesto agotado.
- Entrega: resultado entrado/fallado con dato real, alertas nuevas
  con respaldo y estado de sincronización.

## Ritmo sin duplicar
- Diario: operaciones + datos en los escaneos ya programados.
- Semanal (lunes, ya existente): matemáticas + económico +
  investigación. No se crea otra sesión paralela.
- Por cambio: calidad/UX + producto verifican; riesgo revisa si
  se publica o comparte.
- Salud rápida sin red ni gasto: `python3 main.py --health`
  (incluye semáforo de presupuesto OddsPapi por hueco del mes).
- Guardarraíles de coste/bankroll en unidades, KPIs y checklist
  semanal: `docs/operaciones-calidad.md`.

## Reutilizable
La misma estructura sirve para otros proyectos cambiando el objeto:
matemáticas pasa a ser el núcleo técnico, económico vigila costes,
riesgo vigila legal/privacidad y operaciones vigila entregas.
