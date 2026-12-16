"""Tests de combinadas dobles >1,50 (simulados, sin red ni clave)."""
import tempfile
import unittest
from pathlib import Path

from bot.estudio import format_estudio
from bot.oddspapi_scan import (
    OddsPapiScanner, StudyFixture, StudyResult, StudySelection,
    find_combinadas,
)
try:
    from test_estudio import NOW
    from test_oddspapi_scan import FakeClient, FakePropContext, book, simple_market
except ImportError:  # ejecución como paquete tests.*
    from tests.test_estudio import NOW
    from tests.test_oddspapi_scan import (
        FakeClient, FakePropContext, book, simple_market,
    )


def sel(event, odds, prob, fixture_id=None, outcome="Gana local",
        competition="LaLiga", market="1X2", reference_count=2,
        reference_spread=0.01, minutes_to_start=300.0,
        model_probability=None):
    return StudySelection(
        competition=competition, event=event, market=market,
        outcome=outcome, odds=odds, fair_probability=prob,
        ev=prob * odds - 1.0, reference="Pinnacle + Polymarket",
        fixture_id=fixture_id if fixture_id is not None else event,
        reference_count=reference_count,
        reference_spread=reference_spread,
        minutes_to_start=minutes_to_start,
        model_probability=model_probability)


class TestFindCombinadas(unittest.TestCase):
    def test_ev_combinado_calculo(self):
        a = sel("A vs B", 1.40, 0.75)
        b = sel("C vs D", 1.30, 0.80)
        found = find_combinadas([a, b])
        self.assertEqual(len(found), 1)
        combinada = found[0]
        self.assertAlmostEqual(combinada.combined_odds, 1.82)
        self.assertAlmostEqual(combinada.joint_probability, 0.60)
        # EV = 0,75·0,80 · 1,40·1,30 − 1 = +9,2 %
        self.assertAlmostEqual(combinada.ev, 0.092)
        self.assertEqual(combinada.status, "alerta")

    def test_mismo_partido_excluido(self):
        # Dos mercados del mismo partido: correlacionados, fuera
        # aunque el EV combinado pareciera bueno.
        a = sel("A vs B", 1.40, 0.75, fixture_id="fx1", market="1X2")
        b = sel("A vs B", 1.30, 0.80, fixture_id="fx1",
                market="Más/menos 2,5 goles", outcome="Menos de 2,5 goles")
        self.assertEqual(find_combinadas([a, b]), [])
        # Sin fixture_id, el mismo evento también se excluye.
        c = sel("A vs B", 1.40, 0.75)
        d = sel("A vs B", 1.30, 0.80, market="Ambos marcan", outcome="No")
        self.assertEqual(find_combinadas([c, d]), [])

    def test_filtro_cuota_total_mayor_que_150(self):
        # 1,25 × 1,20 = 1,50 exacto: no vale, tiene que superar 1,50.
        a = sel("A vs B", 1.25, 0.85)
        b = sel("C vs D", 1.20, 0.90)
        self.assertEqual(find_combinadas([a, b]), [])
        c = sel("E vs F", 1.21, 0.90)
        found = find_combinadas([a, c])  # 1,5125 > 1,50
        self.assertEqual(len(found), 1)
        self.assertGreater(found[0].combined_odds, 1.50)

    def test_filtro_probabilidad_por_pata(self):
        # Estadística muy favorable: cada pata ≥65 % de prob. justa.
        floja = sel("A vs B", 1.60, 0.64)
        fuerte = sel("C vs D", 1.30, 0.80)
        self.assertEqual(find_combinadas([floja, fuerte]), [])
        justa = sel("A vs B", 1.60, 0.65)
        self.assertEqual(len(find_combinadas([justa, fuerte])), 1)
        # El filtro es configurable.
        self.assertEqual(
            len(find_combinadas([floja, fuerte],
                                min_leg_probability=0.60)), 1)

    def test_ranking_top_y_marcado(self):
        legs = [
            sel("A vs B", 1.40, 0.75),   # EV +5,0 %
            sel("C vs D", 1.30, 0.80),   # EV +4,0 %
            sel("E vs F", 1.25, 0.80),   # EV 0,0 %
            sel("G vs H", 1.20, 0.80),   # EV −4,0 %
        ]
        found = find_combinadas(legs, top=3)
        self.assertEqual(len(found), 3)
        evs = [c.ev for c in found]
        self.assertEqual(evs, sorted(evs, reverse=True))
        self.assertEqual(found[0].status, "alerta")
        # La peor de todas sigue existiendo como «sin valor» si se
        # piden todas: el estudio muestra la mejor aunque sea negativa.
        todas = find_combinadas(legs, top=10)
        self.assertEqual(todas[-1].status, "sin valor")
        self.assertLess(todas[-1].ev, 0)


class TestCombinadaExigeConfirmacionPorPata(unittest.TestCase):
    """Auditoría 2026-12-16: la combinada no blanquea bloqueos.

    La pata A (EV +5 %) combinada con la B (EV +4 %) da EV +9,2 %;
    si A está bloqueada en solitario, la combinada baja a «cerca»
    aunque siga listándose en el estudio.
    """

    def _combinada(self, leg_a):
        leg_b = sel("C vs D", 1.30, 0.80)
        found = find_combinadas([leg_a, leg_b])
        self.assertEqual(len(found), 1)
        return found[0]

    def test_pata_una_sola_referencia_no_alerta(self):
        leg_a = sel("A vs B", 1.40, 0.75, reference_count=1,
                    reference_spread=None)
        self.assertEqual(leg_a.status, "cerca")
        combinada = self._combinada(leg_a)
        self.assertEqual(combinada.status, "cerca")
        self.assertIn("solo una referencia", combinada.reason_es)

    def test_pata_referencias_discrepan_no_alerta(self):
        leg_a = sel("A vs B", 1.40, 0.75, reference_spread=0.20)
        self.assertEqual(leg_a.status, "cerca")
        self.assertEqual(self._combinada(leg_a).status, "cerca")

    def test_pata_inminente_no_alerta(self):
        leg_a = sel("A vs B", 1.40, 0.75, minutes_to_start=5.0)
        self.assertEqual(leg_a.status, "cerca")
        self.assertEqual(self._combinada(leg_a).status, "cerca")

    def test_pata_vetada_por_modelo_no_alerta(self):
        leg_a = sel("A vs B", 1.40, 0.75, model_probability=0.40)
        self.assertEqual(leg_a.status, "cerca")
        combinada = self._combinada(leg_a)
        self.assertEqual(combinada.status, "cerca")
        self.assertIn("modelo de goles", combinada.reason_es)

    def test_pata_cuota_corta_confirmada_si_alerta(self):
        # Cuota corta por pata es el sentido de la combinada
        # (>1,50 entre las dos): con doble referencia de acuerdo
        # sigue alertando aunque en solitario la cuota corta frene.
        leg_a = sel("A vs B", 1.20, 0.90)   # EV +8 %
        leg_b = sel("C vs D", 1.30, 0.80)   # EV +4 %
        self.assertEqual(leg_a.status, "cerca")
        combinada = find_combinadas([leg_a, leg_b])[0]
        self.assertGreater(combinada.combined_odds, 1.50)
        self.assertEqual(combinada.status, "alerta")


class TestFormatoCombinadas(unittest.TestCase):
    def _result(self, selections):
        fixture = StudyFixture(
            competition="LaLiga", competition_id="laliga",
            sport="football", event="A vs B", team1="A", team2="B",
            start=NOW, selections=selections)
        result = StudyResult(fixtures=[fixture], fixtures_seen=2)
        result.combinadas = find_combinadas(selections)
        return result

    def test_seccion_con_mejor_negativa_y_aviso(self):
        selections = [sel("A vs B", 1.30, 0.70),
                      sel("C vs D", 1.25, 0.72)]  # EV combinado < 0
        text = format_estudio(self._result(selections),
                              generated_at=NOW)
        self.assertIn("## Combinadas dobles >1,50", text)
        self.assertIn("multiplica también el margen de la casa", text)
        self.assertIn("Ninguna combinada llega a EV positivo", text)
        self.assertIn("Cuota total 1,62", text)  # 1,30 × 1,25 = 1,625
        self.assertIn("probabilidad conjunta estimada", text)
        self.assertIn("EV individual", text)
        self.assertIn("sin valor", text)

    def test_seccion_sin_combinadas(self):
        text = format_estudio(self._result([sel("A vs B", 1.40, 0.75)]),
                              generated_at=NOW)
        self.assertIn("## Combinadas dobles >1,50", text)
        self.assertIn("Sin combinadas que cumplan los filtros", text)


def laliga_fuerte_odds():
    """Sevilla favorito claro: prob. justa ~68 %, Winamax paga 1,55.

    Con Pinnacle Y Polymarket de acuerdo: desde la auditoría
    2026-12-16 una pata de una sola referencia ya no puede salir
    ALERTA dentro de la combinada (antes este fixture, solo con
    Pinnacle, alertaba combinando y blanqueaba la confirmación).
    """
    return {"fixtureId": "fx-laliga", "bookmakerOdds": {
        "winamax.es": book({"101": simple_market(
            {101: 1.55, 102: 4.20, 103: 6.50})}),
        "pinnacle": book({"101": simple_market(
            {101: 1.40, 102: 4.50, 103: 7.00})}),
        "polymarket": book({"101": simple_market(
            {101: 1.42, 102: 4.40, 103: 6.80})}),
    }}


def nba_fuerte_odds():
    """Denver favorito: prob. justa ~65 %, Winamax paga 1,60."""
    return {"fixtureId": "fx1", "bookmakerOdds": {
        "winamax.es": book({"111": simple_market({111: 2.60, 112: 1.60})}),
        "pinnacle": book({"111": simple_market({111: 2.81, 112: 1.502})}),
        "polymarket": book({"111": simple_market({111: 2.941, 112: 1.493})}),
    }}


class RoutingClient(FakeClient):
    def odds(self, fixture_id, **params):
        self._count("odds")
        if fixture_id == "fx-laliga":
            return laliga_fuerte_odds()
        return nba_fuerte_odds()


class TestCombinadaEnScan(unittest.TestCase):
    def test_scan_alerta_combinada_sin_peticiones_extra(self):
        with tempfile.TemporaryDirectory() as tmp:
            client = RoutingClient()
            scanner = OddsPapiScanner(
                client, cache_path=Path(tmp) / "catalog.json",
                prop_context=FakePropContext(), now=NOW)
            # Sembrar catálogo y cachés de fixtures.
            scanner.scan(apply_pacing=False, max_requests=20)
            client.calls.clear()
            result = scanner.scan(apply_pacing=False, max_requests=20)
        # Solo odds de los 2 partidos: la combinada no gasta peticiones.
        self.assertEqual(client.calls, ["odds", "odds"])
        self.assertTrue(result.combinadas)
        best = result.combinadas[0]
        self.assertGreater(best.combined_odds, 1.50)
        self.assertGreaterEqual(best.ev, 0.03)
        combinadas = [a for a in result.alerts
                      if a.competition == "Combinada doble"]
        self.assertEqual(len(combinadas), 1)  # una por escaneo
        alert = combinadas[0]
        self.assertIn("Sevilla vs Betis", alert.event)
        self.assertIn("Utah Jazz vs Denver Nuggets", alert.event)
        self.assertAlmostEqual(alert.candidate_odds, best.combined_odds)
        self.assertAlmostEqual(alert.fair_probability,
                               best.joint_probability)
        self.assertFalse(alert.is_demo)


if __name__ == "__main__":
    unittest.main()
