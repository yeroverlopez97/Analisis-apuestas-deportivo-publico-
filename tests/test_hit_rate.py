"""Tests de hit-rate con gamelog ESPN simulado (sin red)."""
import unittest

from bot.hit_rate import hit_rate, parse_gamelog

NAMES = ["minutes", "threePointFieldGoalsMade-threePointFieldGoalsAttempted",
         "totalRebounds", "assists", "points"]


def gamelog_payload(games, preseason=()):
    """games: [(fecha, minutos, triples, rebotes, asistencias, puntos)].

    Las categorías por mes se devuelven desordenadas a propósito: el
    orden cronológico debe salir de gameDate, no del orden del JSON.
    """
    events = {}
    categories = {}
    for i, (fecha, minutos, triples, rebotes, asistencias, puntos) in enumerate(games):
        event_id = str(1000 + i)
        events[event_id] = {"id": event_id, "gameDate": fecha}
        month = fecha[5:7]
        categories.setdefault(month, []).append({
            "eventId": event_id,
            "stats": [str(minutos), f"{triples}-7", str(rebotes),
                      str(asistencias), str(puntos)],
        })
    season_types = [{
        "displayName": "2026-27 Regular Season",
        "categories": [{"displayName": m, "events": evs}
                       for m, evs in sorted(categories.items(), reverse=True)],
    }]
    if preseason:
        pre_events = []
        for i, puntos in enumerate(preseason):
            event_id = str(2000 + i)
            events[event_id] = {"id": event_id,
                                "gameDate": "2026-10-05T00:00:00Z"}
            pre_events.append({"eventId": event_id,
                               "stats": ["20", "1-3", "2", "2", str(puntos)]})
        season_types.append({"displayName": "2026-27 Preseason",
                             "categories": [{"displayName": "Preseason",
                                             "events": pre_events}]})
    return {"names": NAMES, "events": events, "seasonTypes": season_types}


class TestHitRate(unittest.TestCase):
    def test_chronological_order_and_preseason_excluded(self):
        games = [(f"2026-11-{d:02d}T00:00:00Z", 30, 2, 5, 5, d)
                 for d in (3, 1, 2)]
        parsed = parse_gamelog(gamelog_payload(games, preseason=[99]))
        self.assertEqual([g["player_points"] for g in parsed], [1, 2, 3])

    def test_windows_with_real_sample_below_20(self):
        # 12 partidos: supera 24,5 en los 7 últimos.
        puntos = [10, 10, 10, 10, 10, 30, 30, 30, 30, 30, 30, 30]
        games = [(f"2026-11-{d:02d}T00:00:00Z", 30, 2, 5, 5, p)
                 for d, p in enumerate(puntos, start=1)]
        rate = hit_rate(parse_gamelog(gamelog_payload(games)),
                        "player_points", 24.5)
        self.assertEqual(rate.windows[5], (5, 0, 0, 5))
        self.assertEqual(rate.windows[10], (7, 3, 0, 10))
        self.assertEqual(rate.windows[20], (7, 5, 0, 12))  # muestra real
        self.assertIn("7 de 12", rate.describe_es("over"))
        self.assertIn("últimos 20", rate.describe_es("over"))

    def test_integer_line_push_is_neither_over_nor_under(self):
        puntos = [25, 26, 24, 25, 30]
        games = [(f"2026-11-{d:02d}T00:00:00Z", 30, 2, 5, 5, p)
                 for d, p in enumerate(puntos, start=1)]
        rate = hit_rate(parse_gamelog(gamelog_payload(games)),
                        "player_points", 25)
        self.assertEqual(rate.windows[5], (2, 1, 2, 5))
        self.assertIn("empates", rate.describe_es("over"))

    def test_threes_and_pra_parsing(self):
        games = [("2026-11-01T00:00:00Z", 30, 4, 10, 8, 30)]
        parsed = parse_gamelog(gamelog_payload(games))
        self.assertEqual(parsed[0]["player_threes"], 4)
        self.assertEqual(parsed[0]["player_points_rebounds_assists"], 48)
        rate = hit_rate(parsed, "player_points_rebounds_assists", 40.5)
        self.assertEqual(rate.windows[20], (1, 0, 0, 1))


if __name__ == "__main__":
    unittest.main()
