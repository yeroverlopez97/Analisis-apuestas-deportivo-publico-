import tempfile, unittest
from pathlib import Path
from bot.pagina_github import generar


class PaginaGithubTest(unittest.TestCase):
    def test_caducidad_viva_y_scroll_corto(self):
        with tempfile.TemporaryDirectory() as d:
            html = Path(generar(d)).read_text(encoding="utf-8")
        self.assertIn("Caducada, no apostar", html)
        self.assertIn('data-vigente="1"', html)
        self.assertLessEqual(html.count("<details"), 60)
        self.assertLessEqual(html.count(" open>"), 1)  # solo 1 grupo abierto
        self.assertIn("Alertas:", html)
        # Pantallas cortas: pestañas y cabecera fijas, resto tras «Ver más»
        self.assertIn("position:fixed", html)
        self.assertGreaterEqual(html.count("Ver más"), 4)
        for seccion in ("inicio", "picks", "mymatch", "senales", "nba",
                        "partidos", "consultorio", "historial", "rendimiento"):
            self.assertIn(f'id="{seccion}"', html)
        # Accesibilidad: botones grandes y acciones de un toque
        for texto in ("🔔 Alertas", "🎯 MyMatch", "⭐ Picks", "📈 Señales",
                      "Ver respaldo", "Copiar combinada", "data-copy=",
                      "min-height:56px", "font-size:17px"):
            self.assertIn(texto, html)

    def test_claridad_estados_frescura_y_mymatch(self):
        with tempfile.TemporaryDirectory() as d:
            html = Path(generar(d)).read_text(encoding="utf-8")
        # Alerta vs observación vs sin valor, en lenguaje llano
        for texto in ("🔔 ALERTA", "dos comprobaciones",
                      "👀 OBSERVACIÓN", "no apostar como si fuera alerta",
                      "⚪ SIN VALOR", "no compensa",
                      "no es ganancia"):
            self.assertIn(texto, html)
        # Frescura en hora canaria con edad viva y aviso de foto vieja
        for texto in ("Canarias ·", "data-ts=", "refrescarEdad",
                      "foto vieja", "generar la página no refresca"):
            self.assertIn(texto, html)
        # MyMatch recalibrado: cuota estimada >1,50 tras recorte
        # observado, con aviso de que pasar de 1,50 no es valor.
        self.assertIn("estimada", html)
        self.assertIn("no es valor", html)
        for texto in ("cuota mínima justa", "Lo hizo en"):
            self.assertIn(texto, html)
        # Winamax solo en la página pública
        for casa in ("bet365", "DAZN Bet", "YoSports", "DraftKings"):
            self.assertNotIn(casa.lower(), html.lower())

    def test_inicio_decision_ia_y_accesibilidad(self):
        with tempfile.TemporaryDirectory() as d:
            html = Path(generar(d)).read_text(encoding="utf-8")
        # Inicio = pantalla de decisión: veredicto + siguiente acción +
        # semáforo de frescura por bloque + cuenta atrás/caducidad.
        for texto in ("class='decision'", "Siguiente acción:",
                      "Frescura de los datos por bloque", "chip ",
                      "refrescarSemaforo", "refrescarCuentas",
                      "sin empezar", "Solo Winamax ES"):
            self.assertIn(texto, html)
        self.assertTrue(any(t in html for t in (
            "Hay decisión: revisa la alerta top",
            "Sin alerta que decidir ahora",
            "Alerta en foto vieja: no decidir todavía")))
        # Explicación IA clara por pick, misma estructura siempre.
        self.assertGreaterEqual(html.count("Explicación IA, en llano"), 3)
        for texto in ("Qué miro:", "Por qué pasa o falla:",
                      "Qué puede tumbarlo:", "Qué comprobar:",
                      "no es ganancia segura"):
            self.assertIn(texto, html)
        # Accesibilidad: salto, foco, estados aria, movimiento reducido.
        for texto in ("Saltar al contenido", 'id="contenido"',
                      "aria-current", "aria-live",
                      "prefers-reduced-motion", "forced-colors"):
            self.assertIn(texto, html)
        # Poco scroll: rachas y leyenda plegadas tras «Ver más»/details.
        if "card racha" in html:  # explorador presente en la foto
            for texto in ("aria-pressed", "progressbar", "for='racha-mercado'"):
                self.assertIn(texto, html)
        # Con más de 8 rachas se pliegan; con pocas no hace falta botón.
        self.assertTrue("Ver más rachas" in html or html.count("card racha") <= 8)
        self.assertIn("Qué significa alerta / observación / sin valor", html)

    def test_sin_datos_sensibles_en_publico(self):
        with tempfile.TemporaryDirectory() as d:
            html = Path(generar(d)).read_text(encoding="utf-8")
        for texto in ("bankroll", "@hotmail", "@gmail", "nombre-personal",
                      "usuario-personal", "api_key", "apikey", "token="):
            self.assertNotIn(texto, html.lower())


if __name__ == "__main__":
    unittest.main()
