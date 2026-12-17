import sqlite3
import unittest

from bot.calibration_audit import build_audit


def _db():
    conn = sqlite3.connect(":memory:")
    conn.execute(
        "CREATE TABLE evaluations (id INTEGER, created_at TEXT,"
        " fixture_id TEXT, market TEXT, outcome TEXT, competition TEXT,"
        " market_family TEXT, status TEXT, reason TEXT, player TEXT,"
        " line REAL, side TEXT, result TEXT, fair_probability REAL,"
        " candidate_odds REAL, ev REAL, reference_label TEXT,"
        " clv REAL, closing_odds REAL)")
    conn.execute(
        "CREATE TABLE oddspapi_usage (month TEXT, requests INTEGER)")
    conn.execute("INSERT INTO oddspapi_usage VALUES ('2026-12', 112)")
    rows = [
        # Par más/menos de la misma línea: un solo lado calibra.
        (1, "2026-12-16", "f1", "Rebotes", "Jugador Más de 5,5",
         "NBA", "prop:player_rebounds", "sin valor",
         "ni el modelo ni la frecuencia ven valor", "Jugador", 5.5,
         "over", "lost", 0.40, 1.90, -0.24, "modelo", None, None),
        (2, "2026-12-16", "f1", "Rebotes", "Jugador Menos de 5,5",
         "NBA", "prop:player_rebounds", "alerta",
         "frecuencia 75% frente a 55%", "Jugador", 5.5,
         "under", "won", 0.60, 1.82, 0.09, "modelo", None, None),
        # Reescaneo duplicado de la misma selección: no infla n.
        (3, "2026-12-16", "f1", "Rebotes", "Jugador Menos de 5,5",
         "NBA", "prop:player_rebounds", "alerta",
         "frecuencia 75%", "Jugador", 5.5,
         "under", "won", 0.60, 1.80, 0.08, "modelo", None, None),
        (4, "2026-12-16", "f2", "1X2", "Local", "LaLiga", "1x2",
         "sin valor", "la cuota paga por debajo de la probabilidad justa",
         None, None, None, "lost", 0.50, 1.90, -0.05,
         "Pinnacle 70% + Polymarket 30% (solo referencia)", None, None),
    ]
    conn.executemany(
        "INSERT INTO evaluations VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,"
        "?,?,?,?,?,?)", rows)
    return conn


class CalibrationAuditTests(unittest.TestCase):
    def test_coverage_dedupe_and_one_side(self):
        audit = build_audit(_db())
        cov = audit["coverage"]
        self.assertEqual(cov["evaluations_raw"], 4)
        self.assertEqual(cov["sides_evaluated_deduped"], 3)
        self.assertEqual(cov["fixtures"], 2)
        self.assertEqual(cov["prop_lines_unique"], 1)
        cal = audit["calibration_one_side"]
        # Solo el lado over de la línea (perdido); 1X2 aparte.
        self.assertEqual(cal["overall"]["n_closed"], 1)
        self.assertEqual(cal["overall"]["hit_rate"], 0.0)
        self.assertEqual(cal["one_x_two_sides_closed"], 1)
        # El pick alerta (under) se mide como pick, no como línea.
        self.assertEqual(
            cal["pick_rows_by_status"]["alerta"]["n_closed"], 1)
        self.assertEqual(
            cal["pick_rows_by_status"]["alerta"]["hit_rate"], 1.0)

    def test_discards_and_clv_honest(self):
        audit = build_audit(_db())
        self.assertEqual(audit["clv"]["clv_n"], 0)
        primary = audit["discards"]["primary_reason"]
        self.assertEqual(
            primary["ni modelo ni frecuencia ven valor"], 1)
        self.assertEqual(
            primary["cuota paga bajo la prob. justa"], 1)
        self.assertEqual(audit["oddspapi_usage"][0]["requests"], 112)


if __name__ == "__main__":
    unittest.main()
