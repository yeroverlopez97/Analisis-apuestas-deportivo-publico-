"""Guardarraíles de calidad/riesgo sobre los docs aptos para público."""
import re, unittest
from pathlib import Path
BASE = Path(__file__).resolve().parent.parent
PUBLICOS = ["docs/operaciones-calidad.md", "docs/departamentos.md"]

class DocsPublicosTests(unittest.TestCase):
    def test_sin_datos_personales_ni_cantidades(self):
        for rel in PUBLICOS:
            texto = (BASE / rel).read_text(encoding="utf-8")
            self.assertNotRegex(texto, r"[\w.+-]+@[\w-]+\.[\w.]+", rel)
            self.assertNotRegex(texto, r"[1-9][\d.,]*\s*€", rel)  # 0 € sí vale
            self.assertNotIn("nombre-personal", texto, rel)
            self.assertNotIn("usuario-personal", texto.lower(), rel)
    def test_guardarrailes_clave_presentes(self):
        ops = (BASE / "docs/operaciones-calidad.md").read_text(encoding="utf-8")
        for frase in ("única casa vigilada es Winamax ES", "no está cubierto", "hipotético",
                      "sin OK", "muestra pequeña"):
            self.assertIn(frase, ops, frase)
if __name__ == "__main__":
    unittest.main()
