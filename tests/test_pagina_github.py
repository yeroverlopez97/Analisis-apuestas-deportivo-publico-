import tempfile, unittest
from pathlib import Path
from bot.pagina_github import generar
class PaginaGithubTest(unittest.TestCase):
    def test_caducidad_viva_y_scroll_corto(self):
        with tempfile.TemporaryDirectory() as d:
            html = Path(generar(d)).read_text(encoding="utf-8")
        self.assertIn("Caducada, no apostar", html)
        self.assertIn('data-vigente="1"', html)
        self.assertLessEqual(html.count("<details open"), 1)
        self.assertIn("Alertas:", html)
if __name__ == "__main__":
    unittest.main()
