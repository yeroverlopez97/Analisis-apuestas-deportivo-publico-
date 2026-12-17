import json, tempfile, unittest
from datetime import datetime, timezone
from pathlib import Path
from bot.health import health_report
from bot.storage import connect

class HealthTests(unittest.TestCase):
    def _base(self, alerts):
        tmp=tempfile.TemporaryDirectory(); base=Path(tmp.name)
        (base/"data").mkdir()
        (base/"data"/"panel-alertas.json").write_text(json.dumps({"alerts":alerts}))
        perf={"coverage":{"alerts_total":len(alerts),"alerts_clv_n":0,"evaluations_deduped_total":0,"pending_reasons":{}},
              "football_by_competition":{lg:{} for lg in ("LaLiga","Premier League","Bundesliga","Serie A","Ligue 1","Champions League","Europa League","Conference League")},
              "market_coverage":{"latest_feed_observation":{"observed_at":"2026-12-16T10:56:00+00:00","source":"scan","basketball_fixtures_observed":1},
                                 "prop_markets":{m:{} for m in ("player_points","player_rebounds","player_assists","player_threes","player_points_rebounds_assists")}}}
        (base/"data"/"panel-rendimiento.json").write_text(json.dumps(perf))
        return tmp,base
    def test_ok_future_alert(self):
        tmp,base=self._base([{"event":"A vs B","player":"X","market":"Rebotes","outcome":"Más de 5,5","vigencia":"vigente","start_time":"2999-01-01T00:00:00+00:00","reason":"frecuencia 80% frente a 61%","hit_rate":"16 de 20"}])
        with tmp:
            r=health_report(base,connect(":memory:"),now=datetime(2026,1,1,tzinfo=timezone.utc))
            self.assertTrue(r["ok"],r)
    def test_expired_vigente_fails(self):
        tmp,base=self._base([{"event":"A vs B","player":"X","market":"Rebotes","outcome":"Más de 5,5","vigencia":"vigente","start_time":"2020-01-01T00:00:00+00:00"}])
        with tmp:
            r=health_report(base,connect(":memory:"),now=datetime(2026,1,1,tzinfo=timezone.utc))
            self.assertFalse(r["ok"])
    def test_budget_amber_warns_without_failing(self):
        # 2026-12-16 con 96/250: quedan 154 para 34 huecos (4,5/hueco).
        tmp,base=self._base([])
        with tmp:
            conn=connect(":memory:")
            conn.execute("CREATE TABLE oddspapi_usage (month TEXT PRIMARY KEY, requests INTEGER NOT NULL DEFAULT 0)")
            conn.execute("INSERT INTO oddspapi_usage VALUES ('2026-12', 96)")
            conn.commit()
            r=health_report(base,conn,now=datetime(2026,12,16,19,0,tzinfo=timezone.utc))
            self.assertTrue(r["ok"],r)
            self.assertEqual(r["checks"]["oddspapi_restantes"],154)
            self.assertEqual(r["checks"]["oddspapi_huecos_mes"],34)
            self.assertEqual(r["checks"]["oddspapi_semaforo"],"ámbar")
            self.assertTrue(any("ámbar" in w for w in r["warnings"]))
    def test_stale_export_warns_without_failing(self):
        tmp,base=self._base([])
        with tmp:
            for name in ("panel-alertas.json","panel-rendimiento.json"):
                data=json.loads((base/"data"/name).read_text())
                data["generated_at"]="2026-12-14T00:00:00+00:00"
                (base/"data"/name).write_text(json.dumps(data))
            r=health_report(base,connect(":memory:"),now=datetime(2026,12,16,19,0,tzinfo=timezone.utc))
            self.assertTrue(r["ok"],r)
            self.assertTrue(any("vieja" in w for w in r["warnings"]),r)
            self.assertGreater(r["checks"]["alertas_edad_horas"],18)
    def test_missing_generated_at_warns(self):
        tmp,base=self._base([])
        with tmp:
            r=health_report(base,connect(":memory:"),now=datetime(2026,12,16,19,0,tzinfo=timezone.utc))
            self.assertTrue(any("sin hora de generación" in w for w in r["warnings"]),r)

    def test_missing_league_coverage_fails(self):
        tmp,base=self._base([])
        with tmp:
            perf=json.loads((base/"data"/"panel-rendimiento.json").read_text())
            del perf["football_by_competition"]["Bundesliga"]
            (base/"data"/"panel-rendimiento.json").write_text(json.dumps(perf))
            r=health_report(base,connect(":memory:"),now=datetime(2026,12,16,19,0,tzinfo=timezone.utc))
            self.assertFalse(r["ok"],r)
            self.assertTrue(any("Bundesliga" in p for p in r["problems"]),r)
    def test_vigente_without_reason_fails(self):
        tmp,base=self._base([{"event":"A vs B","player":"X","market":"Rebotes","outcome":"Más de 5,5","vigencia":"vigente","start_time":"2999-01-01T00:00:00+00:00"}])
        with tmp:
            r=health_report(base,connect(":memory:"),now=datetime(2026,12,16,19,0,tzinfo=timezone.utc))
            self.assertFalse(r["ok"],r)
            self.assertTrue(any("sin respaldo" in p for p in r["problems"]),r)
            self.assertTrue(any("sin frecuencia" in w for w in r["warnings"]),r)
    def test_feed_unobserved_and_past_pending_warn(self):
        tmp,base=self._base([])
        with tmp:
            perf=json.loads((base/"data"/"panel-rendimiento.json").read_text())
            perf["market_coverage"]["latest_feed_observation"]=None
            perf["coverage"]["pending_reasons"]={"partido aún no jugado":10,"sin gamelog":3}
            (base/"data"/"panel-rendimiento.json").write_text(json.dumps(perf))
            r=health_report(base,connect(":memory:"),now=datetime(2026,12,16,19,0,tzinfo=timezone.utc))
            self.assertTrue(r["ok"],r)
            self.assertEqual(r["checks"]["evaluaciones_pasadas_sin_cerrar"],3)
            self.assertTrue(any("sin observación" in w for w in r["warnings"]),r)
if __name__=="__main__": unittest.main()
