import json,tempfile,unittest
from datetime import datetime,timezone
from pathlib import Path
from bot.pitchapi_shadow import build_context,merge_into_free_context,parse_lineups,refresh_pitchapi,xg_by_team_id

NOW=datetime(2026,12,16,22,0,tzinfo=timezone.utc)
def fake(path,params=None):
    if path=="/date/2026-12-19":
        return {"data":{"matches":[{"id":"m_1","league":{"id":"l_0ErfuF","name":"LaLiga"},"home_team":{"id":"t_h","name":"Local"},"away_team":{"id":"t_a","name":"Visitante"},"time_utc":"2026-12-19T20:00:00Z","status":"not_started"},
        {"id":"m_x","league":{"id":"l_otra","name":"Premier League"},"home_team":{"id":"t_1","name":"X"},"away_team":{"id":"t_2","name":"Y"},"time_utc":"2026-12-19T20:00:00Z"}]}},{"remaining":14990,"limit":15000}
    if path.startswith("/date/2026-12-1") and not params:
        return {"data":{"matches":[{"id":"m_old","league":{"id":"l_0ErfuF"},"home_team":{"id":"t_h","name":"Local"},"away_team":{"id":"t_a","name":"Visitante"},"time_utc":"2026-12-14T20:00:00Z","status":"finished"}]}},{}
    if path=="/matches/m_1/lineups":
        return {"data":{"home":{"formation":"4-3-3","confirmed":False,"starters":[{"name":"Uno"}]},"away":{"formation":"","confirmed":False,"starters":None}}},{}
    if path=="/matches/m_old/shots":
        return {"data":{"periods":[{"shots":[{"team_id":"t_h","expected_goals":0.5,"expected_goals_on_target":0.4},{"team_id":"t_a","expected_goals":0.2,"expected_goals_on_target":0.1}]}]}},{}
    return {"data":{"matches":[]}},{}

class PitchApiTests(unittest.TestCase):
    def test_xg_and_lineups_parse(self):
        agg=xg_by_team_id(fake("/matches/m_old/shots")[0]);self.assertEqual(agg["t_h"]["xg"],0.5)
        lin=parse_lineups(fake("/matches/m_1/lineups")[0]);self.assertTrue(lin["any_published"]);self.assertFalse(lin["any_confirmed"])
    def test_build_filters_league_id_and_attaches_xg(self):
        ctx=build_context(now=NOW,fetcher=fake)
        self.assertEqual(ctx["coverage"]["upcoming_matches"],1)
        self.assertEqual(ctx["matches"][0]["recent_xg"]["home"]["xg_for_per_match"],0.5)
        self.assertIn("No crea alertas",ctx["purpose"])
    def test_refresh_cache_and_merge(self):
        with tempfile.TemporaryDirectory() as td:
            base=Path(td);(base/"data").mkdir()
            (base/"data"/"contexto-fuentes.json").write_text(json.dumps({"coverage":{}}))
            path,ctx,calls=refresh_pitchapi(base,now=NOW,fetcher=fake);self.assertGreater(calls,0)
            _,_,calls2=refresh_pitchapi(base,now=NOW,fetcher=fake);self.assertEqual(calls2,0)
            merge_into_free_context(base,ctx)
            merged=json.loads((base/"data"/"contexto-fuentes.json").read_text())
            self.assertEqual(merged["coverage"]["pitchapi_matches"],1)
if __name__=="__main__": unittest.main()
