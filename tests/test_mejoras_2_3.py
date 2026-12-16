"""Mejoras 2 y 3 del departamento (2026-12-13).

2) Modelo de props sin EV inflado: binomial negativa, dispersión
   realista, encogimiento hacia frecuencia/mercado, EV conservador
   principal, lesiones vetan.
3) Referencia endurecida: de-vig Shin y Pinnacle 70 % / Polymarket
   30 %, con el desacuerdo entre referencias intacto.
"""
import unittest

from bot.core import combine_references, devig, devig_proportional
from bot.player_props import (
    line_probabilities, project_player_stat, shrink_probability)
from bot.precision import classify_game_pick, classify_prop_pick


class TestShin(unittest.TestCase):
    def test_shin_favorite_up_longshot_down(self):
        odds = {"1": 2.0, "X": 3.4, "2": 3.8}
        shin, prop = devig(odds), devig_proportional(odds)
        self.assertAlmostEqual(sum(shin.values()), 1.0)
        self.assertGreater(shin["1"], prop["1"])   # favorito gana
        self.assertLess(shin["2"], prop["2"])      # longshot pierde

    def test_shin_equal_odds_and_no_margin(self):
        self.assertAlmostEqual(devig({"A": 1.91, "B": 1.91})["A"], 0.5)
        fair = devig({"A": 2.0, "B": 2.0})  # sin margen
        self.assertAlmostEqual(fair["A"], 0.5)

    def test_weighted_reference_pinnacle_manda(self):
        combined = combine_references(
            {"pinnacle": {"A": 0.60, "B": 0.40},
             "polymarket": {"A": 0.50, "B": 0.50}})
        self.assertAlmostEqual(combined["A"], 0.57)  # no 0,55 (mediana)
        solo = combine_references({"polymarket": {"A": 0.5, "B": 0.5}})
        self.assertAlmostEqual(solo["A"], 0.5)  # renormaliza

    def test_disagreement_still_blocks(self):
        a = classify_game_pick(ev=0.08, odds=2.0, fair_probability=0.54,
                               reference_count=2, reference_spread=0.09)
        self.assertEqual(a.status, "cerca")


class TestPropsCorregidas(unittest.TestCase):
    def test_queta_no_longer_inflated(self):
        # Caso real 2026-12-13: media 0,3 triples, línea 0,5, cuota 4,20.
        # Antes: normal sd suelo 0,5 -> P 34,5 %, EV +44,7 %.
        proj = project_player_stat(stat="player_threes", recent_per_game=0.3,
                                   recent_minutes=25.0, expected_minutes=25.0)
        p_over, _, _ = line_probabilities(proj.mean, proj.sd, 0.5,
                                          stat="player_threes")
        self.assertLess(p_over, 0.28)
        shrunk = shrink_probability(p_over, frequency_p=9 / 24,
                                    market_p=0.22)
        self.assertLess(shrunk * 4.20 - 1.0, 0.20)  # de +44,7 % a ~+17 %
        # Y sigue sin ser ALERTA: cuota larga, queda en observación.
        a = classify_prop_pick(model_ev=shrunk * 4.20 - 1.0, odds=4.20,
                               model_probability=shrunk,
                               frequency_20=7 / 20, frequency_10=0.4,
                               sample_20=20, minutes=25.0)
        self.assertNotEqual(a.status, "alerta")

    def test_count_distribution_discrete_push(self):
        p_over, p_under, p_push = line_probabilities(
            5.3, 2.6, 5.0, stat="player_rebounds")
        self.assertAlmostEqual(p_over + p_under + p_push, 1.0)
        self.assertGreater(p_push, 0.05)

    def test_shrinkage_pulls_extremes(self):
        self.assertLess(shrink_probability(0.90, frequency_p=0.55,
                                           market_p=0.52), 0.75)
        self.assertGreater(shrink_probability(0.10, frequency_p=0.45,
                                              market_p=0.48), 0.25)

    def test_conservative_ev_is_the_gate(self):
        # Modelo encogido ve +10 % pero la frecuencia suavizada no
        # sostiene ni el +3 % conservador: no es ALERTA.
        a = classify_prop_pick(model_ev=0.10, odds=1.80,
                               model_probability=0.61,
                               frequency_20=11 / 20, frequency_10=0.6,
                               sample_20=20, minutes=30.0)
        self.assertNotEqual(a.status, "alerta")
        self.assertLess(a.conservative_ev, 0.03)

    def test_injury_out_blocks(self):
        a = classify_prop_pick(model_ev=0.15, odds=1.62,
                               model_probability=0.71,
                               frequency_20=15 / 19, frequency_10=0.8,
                               sample_20=19, minutes=28.0,
                               injury_status="Out")
        self.assertNotEqual(a.status, "alerta")

    def test_double_confirmation_still_alerts(self):
        # Tipo Mikel Brown: frecuencia fuerte y modelo de acuerdo.
        a = classify_prop_pick(model_ev=0.12, odds=1.62,
                               model_probability=0.69,
                               frequency_20=15 / 19, frequency_10=0.8,
                               sample_20=19, minutes=28.0)
        self.assertEqual(a.status, "alerta")
        self.assertGreaterEqual(a.conservative_ev, 0.03)


if __name__ == "__main__":
    unittest.main()
