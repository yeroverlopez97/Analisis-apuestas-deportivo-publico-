import unittest
from bot.espn_football import DOMESTIC_LEAGUES, LEAGUES
from bot.oddspapi_scan import COMPETITIONS
from bot.pitchapi_shadow import LEAGUES as PITCH
from bot.propline import SPORT_KEYS
class UefaTest(unittest.TestCase):
 def test_mappings(self):
  self.assertEqual(COMPETITIONS['champions_league']['tournament_id'],7)
  self.assertEqual(COMPETITIONS['europa_league']['tournament_id'],679)
  self.assertEqual(COMPETITIONS['conference_league']['tournament_id'],34480)
  self.assertEqual(SPORT_KEYS['conference_league'],'soccer_uefa_conference_league')
  self.assertEqual(LEAGUES['conference_league'],'uefa.europa.conf')
  self.assertEqual(PITCH['champions_league'][0],'l_0bfbkO')
  self.assertNotIn('champions_league',DOMESTIC_LEAGUES)
if __name__=='__main__':unittest.main()
