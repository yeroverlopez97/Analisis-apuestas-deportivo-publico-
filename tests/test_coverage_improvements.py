import json, tempfile, unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from bot.oddspapi_scan import (EspnPropContext, OddsPapiScanner,
    _balanced_fixtures, _market_wanted, normalize_player_name)
from tests.test_oddspapi_scan import FakeClient, NOW

class CoverageImprovementsTest(unittest.TestCase):
    def test_config_cache_paths_exist_and_ttl_reuses_night(self):
        cfg=json.loads(Path('config.json').read_text())
        scan=cfg['data_sources']['oddspapi']['scan']
        self.assertTrue(Path(scan['catalog_cache']).exists())
        self.assertTrue(Path(scan['fixtures_cache']).exists())
        self.assertGreaterEqual(scan['fixtures_cache_ttl_hours'],11)
        self.assertGreaterEqual(scan['max_fixtures_per_scan'],8)
    def test_v1_catalog_reused_without_requests(self):
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)/'catalog.json'
            path.write_text(json.dumps({'fetched_at':NOW.isoformat(),
              'tournaments':{'nba':{'sport_id':11,'tournament_id':132}},
              'markets':{'1':{'marketType':'moneyline'}}}))
            client=FakeClient(); scanner=OddsPapiScanner(client,cache_path=path,now=NOW)
            self.assertEqual(scanner.catalog()['markets'].keys(),{'1'})
            self.assertEqual(client.calls,[])
            self.assertTrue(any('degradado' in n for n in scanner._notes))
    def test_initials_and_all_espn_players(self):
        self.assertEqual(normalize_player_name('P.J. Washington'),
                         normalize_player_name('PJ Washington'))
        class Espn:
            def player_per_game_stats(self,limit,qualified=True):
                assert limit==1000 and qualified is False
                return [{'player':'PJ Washington','player_id':'1','minutes':30}]
        ctx=EspnPropContext(Espn())
        self.assertEqual(ctx.player_stats('P.J. Washington')['player_id'],'1')
    def test_last_chance_and_recent_fixtures(self):
        def fx(i,comp,hours): return {'fixtureId':i,'_competition_id':comp,
            '_start':NOW+timedelta(hours=hours)}
        fixtures=[fx('fb','laliga',30),fx('nba1','nba',12),fx('nba2','nba',13)]
        chosen=_balanced_fixtures(fixtures,2,NOW)
        self.assertEqual([f['fixtureId'] for f in chosen],['nba1','nba2'])
        fixtures=[fx('old','nba',20),fx('new','nba',21)]
        chosen=_balanced_fixtures(fixtures,1,NOW,recent_ids={'old'})
        self.assertEqual(chosen[0]['fixtureId'],'new')
    def test_alternative_and_future_markets_wanted(self):
        self.assertTrue(_market_wanted('basketball',
            {'marketType':'totals','handicap':220.5},{}))
        self.assertTrue(_market_wanted('football',
            {'marketType':'doublechance','handicap':0},{}))
        self.assertTrue(_market_wanted('football',
            {'marketType':'teamtotals-team1','handicap':1.5},{}))
if __name__=='__main__': unittest.main()
