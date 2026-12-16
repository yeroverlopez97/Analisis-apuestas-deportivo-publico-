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
                      "min-height:72px", "min-height:56px", "font-size:17px"):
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
        # MyMatch: cuota mínima/objetivo, nunca cuota real inventada.
        # La instrucción exacta depende de la foto (objetivo >1,50 o
        # cuota mínima justa mayor); ambas formas dicen lo mismo.
        self.assertIn("Solo vale si Winamax paga", html)
        self.assertTrue("más de 1,50" in html or "o más" in html)
        for texto in ("no es la cuota real", "no se inventa", "Lo hizo en"):
            self.assertIn(texto, html)
        # Winamax solo en la página pública
        for casa in ("bet365", "DAZN Bet", "YoSports", "DraftKings"):
            self.assertNotIn(casa.lower(), html.lower())

    def test_sin_datos_sensibles_en_publico(self):
        with tempfile.TemporaryDirectory() as d:
            html = Path(generar(d)).read_text(encoding="utf-8")
        for texto in ("bankroll", "@hotmail", "@gmail", "yeróver",
                      "yerover", "api_key", "apikey", "token="):
            self.assertNotIn(texto, html.lower())


if __name__ == "__main__":
    unittest.main()
