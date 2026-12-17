"""Sincronización de alertas bot -> panel (data/panel-alertas.json)."""
import sqlite3
import unittest

from bot.panel_sync import collect_panel_alerts
from bot.storage import connect


class PanelSyncTest(unittest.TestCase):
    def setUp(self):
        self.conn = connect(":memory:")

    def _alert(self, **kw):
        cols = dict(created_at="2026-12-13T21:16:09+00:00",
                    competition="NBA", event="A vs B",
                    market="Triples del jugador",
                    outcome="Menos de 0,5 triples",
                    bookmaker="Winamax ES", candidate_odds=1.64,
                    fair_probability=0.67, fair_odds=1.49, ev=0.10,
                    threshold=0.03,
                    source="oddspapi", is_demo=0, player="Tre Jones",
                    line=0.5, side="under", confidence="media",
                    reason="frecuencia 70%", hit_rate="14 de 20")
        cols.update(kw)
        names = ",".join(cols)
        marks = ",".join("?" * len(cols))
        self.conn.execute(f"INSERT INTO alerts ({names}) VALUES ({marks})",
                          list(cols.values()))
        self.conn.commit()

    def test_scan_alert_exported_with_estado(self):
        self._alert(result="won")
        alerts = [a for a in collect_panel_alerts(self.conn)
                  if a["player"] == "Tre Jones"]
        self.assertEqual(len(alerts), 1)
        self.assertEqual(alerts[0]["estado"], "ganada")
        self.assertEqual(alerts[0]["vigencia"], "cerrada")
        self.assertEqual(alerts[0]["hit_rate"], "14 de 20")

    def test_same_selection_new_odds_collapses_to_latest(self):
        # Estudio a 1,78 y escaneo a 1,74 de la misma selección:
        # el panel debe enseñar una sola alerta, la más reciente.
        for created, odds, source in (
                ("2026-12-14T11:18:05+00:00", 1.78, "study"),
                ("2026-12-14T21:15:45+00:00", 1.74, "scan")):
            self.conn.execute(
                "INSERT INTO evaluations (created_at, source, fixture_id,"
                " competition, event, start_time, market, outcome,"
                " bookmaker, candidate_odds, fair_probability, ev, status,"
                " confidence, window_bucket, dedupe_key, player, line, side)"
                " VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (created, source, "f1", "NBA",
                 "Detroit Pistons vs Brooklyn Nets",
                 "2999-12-15T00:00:00+00:00", "Rebotes del jugador",
                 "Mikel Brown · Menos de 2,5 rebotes", "Winamax ES",
                 odds, 0.62, 0.09, "alerta", "alta", "1-3h",
                 f"f1|{created}", "Mikel Brown", 2.5, "under"))
        self.conn.commit()
        alerts = [a for a in collect_panel_alerts(self.conn)
                  if a["event"] == "Detroit Pistons vs Brooklyn Nets"]
        self.assertEqual(len(alerts), 1)
        self.assertEqual(alerts[0]["odds"], 1.74)
        self.assertEqual(alerts[0]["vigencia"], "vigente")

    def test_study_alert_keeps_hit_rate(self):
        # Caso 2026-12-17: alerta nacida del estudio (evaluación,
        # sin fila en alerts) llegaba al panel sin frecuencia.
        self.conn.execute(
            "INSERT INTO evaluations (created_at, source, fixture_id,"
            " competition, event, start_time, market, outcome,"
            " bookmaker, candidate_odds, fair_probability, ev, status,"
            " confidence, window_bucket, dedupe_key, player, line, side,"
            " hit_rate)"
            " VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            ("2026-12-17T11:17:37+00:00", "study", "f2", "NBA",
             "Denver Nuggets vs Atlanta Hawks",
             "2999-12-18T02:00:00+00:00", "Triples del jugador",
             "Dyson Daniels · Menos de 0,5 triples", "Winamax ES",
             1.68, 0.67, 0.12, "alerta", "media", "12-24h",
             "f2|daniels", "Dyson Daniels", 0.5, "under",
             "No superó 0,5 triples en 15 de 20"))
        self.conn.commit()
        alerts = [a for a in collect_panel_alerts(self.conn)
                  if a["player"] == "Dyson Daniels"]
        self.assertEqual(len(alerts), 1)
        self.assertEqual(alerts[0]["hit_rate"],
                         "No superó 0,5 triples en 15 de 20")

    def test_demo_alerts_excluded_and_historical_mikel_lost(self):
        self._alert(is_demo=1, player="Demo")
        alerts = collect_panel_alerts(self.conn)
        self.assertFalse(any(a["player"] == "Demo" for a in alerts))
        mikel = [a for a in alerts if a["player"] == "Mikel Brown"]
        self.assertEqual(len(mikel), 1)
        self.assertEqual(mikel[0]["estado"], "perdida")
        self.assertIn("5 rebotes", mikel[0]["result_detail"])


if __name__ == "__main__":
    unittest.main()
