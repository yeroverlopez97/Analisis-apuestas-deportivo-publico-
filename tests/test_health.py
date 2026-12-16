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
        (base/"data"/"panel-rendimiento.json").write_text(json.dumps({"coverage":{"alerts_total":len(alerts),"alerts_clv_n":0,"evaluations_deduped_total":0}}))
        return tmp,base
    def test_ok_future_alert(self):
        tmp,base=self._base([{"event":"A vs B","player":"X","market":"Rebotes","outcome":"Más de 5,5","vigencia":"vigente","start_time":"2999-01-01T00:00:00+00:00"}])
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
if __name__=="__main__": unittest.main()
