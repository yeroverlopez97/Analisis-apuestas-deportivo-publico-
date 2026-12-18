import unittest
from bot.pulsescore_shadow import summarize

class PulseScoreTest(unittest.TestCase):
    def test_five_markets(self):
        events=[{"home":"A","away":"B","startTime":"2026-12-19T00:00:00Z","markets":[
            {"canonicalMarket":c,"rawName":"X - Jugador","isActive":True,
             "selections":[{"canonicalOutcome":"OVER","line":2.5,"odds":1.5,"isActive":True}]}
            for c in ["PLAYER_POINTS","PLAYER_REBOUNDS","PLAYER_ASSISTS","PLAYER_THREES_MADE","PLAYER_POINTS_REBOUNDS_ASSISTS"]]}]
        cov,lines=summarize(events)
        self.assertEqual(cov,{"points":1,"rebounds":1,"assists":1,"threes":1,"pra":1})
        self.assertEqual(len(lines),5)
if __name__=="__main__":
    unittest.main()
