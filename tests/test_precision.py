"""Tests de precisión: doble confirmación antes de ALERTA.

Incluye la reclasificación de las props reales del estudio del
2026-12-13 15:12 (sin red ni peticiones): de 6 ALERTA antiguas
solo debe quedar 1.
"""
import unittest

from bot.oddspapi_scan import StudyProp, StudySelection
from bot.precision import (
    classify_combinada, classify_game_pick, classify_prop_pick,
    quality_sort_key,
)


class TestGamePick(unittest.TestCase):
    def test_doble_referencia_de_acuerdo_alerta(self):
        a = classify_game_pick(ev=0.04, odds=1.90, fair_probability=0.547,
                               reference_count=2, reference_spread=0.01)
        self.assertEqual(a.status, "alerta")
        self.assertIn(a.confidence, ("alta", "media"))

    def test_referencias_discrepan_baja_a_cerca(self):
        a = classify_game_pick(ev=0.08, odds=1.90, fair_probability=0.568,
                               reference_count=2, reference_spread=0.09)
        self.assertEqual(a.status, "cerca")
        self.assertIn("discrepan", a.reason_es)

    def test_una_referencia_nunca_alerta(self):
        # Sesión departamento 2026-12-14: ni con EV amplio.
        justo = classify_game_pick(ev=0.04, odds=1.90,
                                   fair_probability=0.547,
                                   reference_count=1)
        amplio = classify_game_pick(ev=0.08, odds=1.90,
                                    fair_probability=0.568,
                                    reference_count=1)
        self.assertEqual(justo.status, "cerca")
        self.assertEqual(amplio.status, "cerca")
        self.assertIn("solo una referencia", amplio.reason_es)

    def test_cuota_larga_y_partido_inminente_no_alertan(self):
        larga = classify_game_pick(ev=0.10, odds=3.60,
                                   fair_probability=0.306,
                                   reference_count=2,
                                   reference_spread=0.01)
        inminente = classify_game_pick(ev=0.10, odds=1.90,
                                       fair_probability=0.579,
                                       reference_count=2,
                                       reference_spread=0.01,
                                       minutes_to_start=5)
        self.assertEqual(larga.status, "cerca")
        self.assertEqual(inminente.status, "cerca")


class TestPropPick(unittest.TestCase):
    def test_doble_confirmacion_alerta(self):
        # Mikel Brown menos 2,5 rebotes @1,62 del estudio real:
        # frecuencia 15/19 y últimos 10 8/10 confirman.
        a = classify_prop_pick(model_ev=0.206, odds=1.62,
                               model_probability=0.744,
                               frequency_20=15 / 19, frequency_10=0.8,
                               sample_20=19, minutes=24)
        self.assertEqual(a.status, "alerta")

    def test_longshot_del_modelo_no_alerta(self):
        # Queta más 0,5 triples @4,20, EV modelo +44,7 %.
        a = classify_prop_pick(model_ev=0.447, odds=4.20,
                               model_probability=0.345,
                               frequency_20=7 / 20, frequency_10=0.4,
                               sample_20=20, minutes=24)
        self.assertNotEqual(a.status, "alerta")
        self.assertIn("cuota larga", a.reason_es)

    def test_frecuencia_contradice_no_alerta(self):
        # Pritchard más 2,5 rebotes @1,76: frecuencia 10/20 < implícita.
        a = classify_prop_pick(model_ev=0.129, odds=1.76,
                               model_probability=0.641,
                               frequency_20=0.5, frequency_10=0.4,
                               sample_20=20, minutes=30)
        self.assertNotEqual(a.status, "alerta")

    def test_sin_frecuencia_nunca_alerta(self):
        a = classify_prop_pick(model_ev=0.30, odds=1.90,
                               model_probability=0.684)
        self.assertNotEqual(a.status, "alerta")

    def test_reclasificacion_estudio_1512(self):
        # (jugador, cuota, EV modelo, prob. modelo, frec20, frec10, n)
        props = [
            ("Queta triples", 4.20, 0.447, 0.345, 7 / 20, 0.4, 20),
            ("Wolf triples", 1.72, 0.267, 0.737, 10 / 18, 0.5, 18),
            ("George rebotes", 1.86, 0.217, 0.654, 13 / 20, 0.5, 20),
            ("Brown rebotes", 1.62, 0.206, 0.744, 15 / 19, 0.8, 19),
            ("Pritchard rebotes", 1.76, 0.129, 0.641, 0.5, 0.4, 20),
            ("Queta rebotes", 1.76, 0.080, 0.614, 0.4, 0.3, 20),
        ]
        alertas = [name for name, odds, ev, prob, f20, f10, n in props
                   if classify_prop_pick(
                       model_ev=ev, odds=odds, model_probability=prob,
                       frequency_20=f20, frequency_10=f10, sample_20=n,
                       minutes=24).status == "alerta"]
        self.assertEqual(alertas, ["Brown rebotes"])


class TestCombinadaYRanking(unittest.TestCase):
    def test_combinada_exige_patas_solidas(self):
        floja = classify_combinada(ev=0.05, leg_evs=[0.08, -0.02],
                           leg_blockers=[[], []])
        solida = classify_combinada(ev=0.05, leg_evs=[0.03, 0.02],
                           leg_blockers=[[], []])
        self.assertEqual(floja.status, "cerca")
        self.assertEqual(solida.status, "alerta")

    def test_ranking_calidad_no_ev_bruto(self):
        # Un +44 % de modelo en observación no tapa un +4 % sharp.
        sharp = StudySelection(
            competition="LaLiga", event="A vs B", market="1X2",
            outcome="A", odds=1.90, fair_probability=0.547, ev=0.04,
            reference="Pinnacle + Polymarket", reference_count=2,
            reference_spread=0.01)
        prop = StudyProp(
            player="Queta", stat="player_threes", stat_label="Triples",
            line=0.5, side="over", outcome="Más de 0,5 triples",
            odds=4.20, projection_mean=0.3, probability=0.345, ev=0.447,
            frequency_20=0.35, frequency_10=0.4, sample_20=20,
            minutes=24)
        orden = sorted([prop, sharp],
                       key=lambda p: quality_sort_key(p.assessment),
                       reverse=True)
        self.assertIs(orden[0], sharp)
        self.assertEqual(sharp.status, "alerta")
        self.assertNotEqual(prop.status, "alerta")
        self.assertTrue(sharp.reason_es)
        self.assertTrue(prop.reason_es)


class TestEndurecimiento20261214(unittest.TestCase):
    """Umbrales de bajo riesgo de la sesión semanal 2026-12-14."""

    def test_prop_ev_conservador_entre_3_y_5_no_alerta(self):
        # Frecuencia 14/20 @1,62: suavizada Beta(5,5)=19/30=63,3 %,
        # EV conservador +2,6 %: ya no basta.
        a = classify_prop_pick(model_ev=0.12, odds=1.62,
                               model_probability=0.69,
                               frequency_20=14 / 20, frequency_10=0.8,
                               sample_20=20, minutes=28.0)
        self.assertNotEqual(a.status, "alerta")

    def test_prop_day_to_day_nunca_alerta(self):
        a = classify_prop_pick(model_ev=0.12, odds=1.62,
                               model_probability=0.69,
                               frequency_20=15 / 19, frequency_10=0.8,
                               sample_20=19, minutes=28.0,
                               injury_status="Day-To-Day")
        self.assertNotEqual(a.status, "alerta")
        self.assertIn("parte de lesiones", a.reason_es)

    def test_prop_ev_conservador_desorbitado_no_alerta(self):
        a = classify_prop_pick(model_ev=0.40, odds=1.90,
                               model_probability=0.737,
                               frequency_20=19 / 20, frequency_10=1.0,
                               sample_20=20, minutes=30.0)
        self.assertNotEqual(a.status, "alerta")
        self.assertIn("error del modelo", a.reason_es)

    def test_combinada_exige_pata_1_y_total_4(self):
        floja = classify_combinada(ev=0.05, leg_evs=[0.03, 0.005],
                           leg_blockers=[[], []])
        justa = classify_combinada(ev=0.035, leg_evs=[0.03, 0.02],
                           leg_blockers=[[], []])
        solida = classify_combinada(ev=0.05, leg_evs=[0.03, 0.02],
                           leg_blockers=[[], []])
        self.assertEqual(floja.status, "cerca")
        self.assertEqual(justa.status, "cerca")
        self.assertEqual(solida.status, "alerta")


class TestCombinadaNoBlanqueaConfirmacion(unittest.TestCase):
    """Auditoría 2026-12-16: combinar no sustituye la confirmación.

    Antes, una pata bloqueada en solitario (una sola referencia,
    referencias que discrepan, partido inminente, veto del modelo)
    salía ALERTA dentro de una combinada solo por el EV combinado,
    e incluso una combinada sin patas clasificaba ALERTA.
    """

    def test_pata_bloqueada_baja_combinada_a_cerca(self):
        a = classify_combinada(
            ev=0.092, leg_evs=[0.05, 0.04],
            leg_blockers=[["solo una referencia sharp: falta la "
                           "segunda confirmación"], []])
        self.assertEqual(a.status, "cerca")
        self.assertIn("pata 1 sin confirmar", a.reason_es)
        self.assertIn("solo una referencia", a.reason_es)

    def test_sin_confirmacion_de_patas_nunca_alerta(self):
        sin_datos = classify_combinada(ev=0.10, leg_evs=[0.05, 0.04])
        self.assertEqual(sin_datos.status, "cerca")
        self.assertIn("doble confirmación de cada pata",
                      sin_datos.reason_es)

    def test_sin_patas_o_con_una_sola_nunca_alerta(self):
        for leg_evs in ([], [0.10], [0.05, 0.04, 0.03]):
            a = classify_combinada(
                ev=0.10, leg_evs=leg_evs,
                leg_blockers=[[] for _ in leg_evs])
            self.assertEqual(a.status, "cerca", leg_evs)

    def test_patas_confirmadas_siguen_alertando(self):
        a = classify_combinada(ev=0.092, leg_evs=[0.05, 0.04],
                               leg_blockers=[[], []])
        self.assertEqual(a.status, "alerta")
        self.assertIn("doble confirmación", a.reason_es)


class TestPropFailClosed20261216(unittest.TestCase):
    """Auditoría matemáticas 2026-12-16: la prop alertaba a 5 min
    del salto, sin minutos comprobados y con estados de lesión
    que el veto no reconocía por formato («Game Time Decision»).
    Los partidos ya bloqueaban lo inminente; las props no."""

    BASE = dict(model_ev=0.206, odds=1.62, model_probability=0.744,
                frequency_20=15 / 19, frequency_10=0.8,
                sample_20=19, minutes=24)

    def test_base_sigue_alertando(self):
        self.assertEqual(
            classify_prop_pick(**self.BASE).status, "alerta")

    def test_prop_inminente_no_alerta(self):
        a = classify_prop_pick(**self.BASE, minutes_to_start=5)
        self.assertEqual(a.status, "cerca")
        self.assertIn("empieza ya", a.reason_es)
        # Con margen suficiente sí alerta.
        self.assertEqual(classify_prop_pick(
            **self.BASE, minutes_to_start=60).status, "alerta")

    def test_sin_minutos_comprobados_no_alerta(self):
        a = classify_prop_pick(**{**self.BASE, "minutes": None})
        self.assertEqual(a.status, "cerca")
        self.assertIn("sin minutos", a.reason_es)

    def test_veto_lesion_variantes_de_formato(self):
        for status in ("Game Time Decision", "GTD", "Inactive",
                       "Out For Season", "day to day",
                       "QUESTIONABLE ", "day_to_day"):
            a = classify_prop_pick(**self.BASE, injury_status=status)
            self.assertEqual(a.status, "cerca", status)
            self.assertIn("parte de lesiones", a.reason_es)

    def test_probable_no_veta(self):
        # «Probable» oficial = casi seguro que juega; no es duda.
        a = classify_prop_pick(**self.BASE, injury_status="Probable")
        self.assertEqual(a.status, "alerta")

    def test_studyprop_pasa_minutos_para_el_salto(self):
        prop = StudyProp(
            player="X", stat="player_rebounds", stat_label="Rebotes",
            line=2.5, side="under", outcome="Menos de 2,5 rebotes",
            odds=1.62, projection_mean=1.5, probability=0.744,
            ev=0.206, frequency_20=15 / 19, frequency_10=0.8,
            sample_20=19, minutes=24, minutes_to_start=5)
        self.assertEqual(prop.status, "cerca")


if __name__ == "__main__":
    unittest.main()
