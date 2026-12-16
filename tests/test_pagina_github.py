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
                      "min-height:64px", "min-height:52px", "font-size:17px"):
            self.assertIn(texto, html)
        # Sin datos sensibles en la foto pública
        self.assertNotIn("bankroll", html.lower())
        self.assertNotIn("@hotmail", html.lower())
        self.assertNotIn("@gmail", html.lower())
if __name__ == "__main__":
    unittest.main()
