import json
import unittest
from datetime import datetime, timezone

from bot.shadow_sources import (
    fpl_team_context,
    match_polymarket_fixture,
    parse_fpl_bootstrap,
    parse_polymarket_events,
)

NOW = datetime(2026, 12, 17, 12, 0, tzinfo=timezone.utc)


class FplTests(unittest.TestCase):
    def payload(self):
        return {
            "teams": [{"id": 1, "name": "Arsenal"},
                      {"id": 2, "name": "Spurs"}],
            "elements": [
                {"first_name": "Sano", "second_name": "Uno", "team": 1,
                 "status": "a", "chance_of_playing_next_round": None,
                 "minutes": 900},
                {"first_name": "Dudoso", "second_name": "Dos", "team": 1,
                 "status": "d", "chance_of_playing_next_round": 50,
                 "news": "Knock - 50% chance", "minutes": 800,
                 "expected_goals_per_90": "0.40"},
                {"first_name": "Ido", "second_name": "Tres", "team": 2,
                 "status": "u", "chance_of_playing_next_round": 0,
                 "news": "Has joined elsewhere", "minutes": 0},
            ],
        }

    def test_flagged_relevant_excludes_departed(self):
        parsed = parse_fpl_bootstrap(self.payload())
        self.assertEqual(parsed["players_seen"], 3)
        self.assertEqual(parsed["players_flagged"], 2)
        self.assertEqual(parsed["players_flagged_relevant"], 1)
        row = parsed["flagged_relevant_by_team"]["Arsenal"][0]
        self.assertEqual(row["status"], "duda")
        self.assertEqual(row["expected_goals_per_90"], 0.40)

    def test_team_context_alias_and_ambiguous_none(self):
        parsed = parse_fpl_bootstrap(self.payload())
        self.assertIsNotNone(fpl_team_context(parsed, "Arsenal"))
        # Spurs solo tiene un ido (no relevante): sin contexto útil.
        self.assertIsNone(fpl_team_context(parsed, "Tottenham Hotspur"))
        self.assertIsNone(fpl_team_context(parsed, "Equipo Inexistente"))


class PolymarketTests(unittest.TestCase):
    def payload(self):
        def market(question, outcomes, prices, liquidity, end):
            return {"question": question,
                    "outcomes": json.dumps(outcomes),
                    "outcomePrices": json.dumps(prices),
                    "liquidityNum": liquidity, "volume24hr": 10,
                    "endDate": end, "active": True, "closed": False,
                    "slug": "x"}
        return [{"title": "Hawks vs. Nuggets", "markets": [
            market("Hawks vs. Nuggets", ["Hawks", "Nuggets"],
                   ["0.385", "0.615"], 50000, "2026-12-18T02:00:00Z"),
            market("Iliquido", ["Yes", "No"], ["0.5", "0.5"],
                   10, "2026-12-18T02:00:00Z"),
            market("Futuro campeon", ["Yes", "No"], ["0.1", "0.9"],
                   99999, "2027-07-01T00:00:00Z"),
            market("Precio roto", ["Yes", "No"], ["1.5", "0.5"],
                   99999, "2026-12-18T02:00:00Z"),
        ]}]

    def test_fail_closed_discards(self):
        parsed = parse_polymarket_events(self.payload(), now=NOW)
        self.assertEqual(parsed["markets_seen"], 4)
        self.assertEqual(parsed["markets_kept"], 1)
        self.assertEqual(parsed["discards"]["liquidez insuficiente"], 1)
        self.assertEqual(
            parsed["discards"]["fuera de ventana 72h (futuros/lejano)"], 1)
        self.assertEqual(parsed["discards"]["precio inválido"], 1)
        kept = parsed["markets"][0]
        self.assertEqual(kept["reference_probabilities"], [0.385, 0.615])

    def test_match_fixture_unique_only(self):
        parsed = parse_polymarket_events(self.payload(), now=NOW)
        hit = match_polymarket_fixture(
            parsed["markets"], "Atlanta Hawks", "Denver Nuggets")
        self.assertIsNotNone(hit)
        self.assertIsNone(match_polymarket_fixture(
            parsed["markets"], "Boston Celtics", "Denver Nuggets"))
        doubled = parsed["markets"] * 2
        self.assertIsNone(match_polymarket_fixture(
            doubled, "Atlanta Hawks", "Denver Nuggets"))


if __name__ == "__main__":
    unittest.main()
