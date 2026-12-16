"""Abstracción del proveedor de datos de cuotas.

La lógica (de-vig, EV, alertas, CLV) no sabe de dónde vienen las cuotas:
cada proveedor devuelve list[Alert]. Así se puede cambiar de proveedor
sin tocar el núcleo.

Proveedores:
- demo: datos ficticios etiquetados, sin clave. Valida la tubería.
- the_odds_api: gratuito (plan de referencia 500 créditos/mes). Su lista
  EU muestra Winamax DE/FR, sin Winamax ES ni DAZN Bet/YoSports a la
  vista (diciembre 2026): valida lógica y referencia de mercado a coste
  cero, pero NO garantiza las cuotas exactas .es de las casas elegidas.
- odds_api_io: de pago; lista Winamax ES, DAZN Bet ES y YoSports ES con
  prepartido y en vivo. Cliente aún NO implementado (TODO): requiere
  clave de pago y decisión expresa del usuario.
"""
from __future__ import annotations

from .budget import estimate_credits
from .core import Alert
from .odds_api import demo_alerts, fetch_odds, parse_events


def bookmaker_aliases(config: dict) -> list[str]:
    """Aliases exactos de las casas vigiladas (versiones .es)."""
    aliases: list[str] = []
    for bookmaker in config.get("bookmakers", []):
        if isinstance(bookmaker, dict):
            aliases.extend(bookmaker.get("aliases") or [bookmaker.get("name", "")])
        else:
            aliases.append(str(bookmaker))
    return [a for a in aliases if a]


class DemoProvider:
    name = "demo"
    credits_per_round = 0

    def fetch_alerts(self, config: dict) -> list[Alert]:
        return demo_alerts(config["ev_threshold"])


class TheOddsApiProvider:
    name = "the_odds_api"

    def __init__(self, api_key: str) -> None:
        self.api_key = api_key

    def credits_per_round(self, config: dict) -> int:
        # Primera versión real: solo h2h (1X2/ganador), prepartido y directo.
        return estimate_credits(len(config["competitions"]), 1)

    def fetch_alerts(self, config: dict) -> list[Alert]:
        aliases = bookmaker_aliases(config)
        alerts: list[Alert] = []
        for comp in config["competitions"]:
            payload = fetch_odds(
                api_key=self.api_key,
                sport_key=comp["odds_api_sport_key"],
                markets=["h2h"],
                regions=config["odds_api"].get("regions", "eu"),
                base_url=config["odds_api"].get(
                    "base_url", "https://api.the-odds-api.com/v4"
                ),
            )
            label = "1X2" if comp["sport"] == "football" else "Ganador"
            alerts.extend(
                parse_events(
                    payload,
                    competition=comp["name"],
                    market_key="h2h",
                    market_label=label,
                    ev_threshold=config["ev_threshold"],
                    # Referencia = consenso de todas; candidatas = solo .es.
                    allowed_bookmakers=aliases or None,
                    phase="auto",
                )
            )
        return alerts


class OddsApiIoProvider:
    """TODO: proveedor de pago con las casas .es; no implementado a propósito.

    Implementarlo exige clave de pago y decisión del usuario de gastar.
    No se ha creado ninguna cuenta ni se ha gastado nada.
    """

    name = "odds_api_io"

    def fetch_alerts(self, config: dict) -> list[Alert]:
        raise NotImplementedError(
            "odds-api.io es de pago y su cliente no está implementado: "
            "requiere clave y decisión expresa del usuario."
        )


def get_provider(config: dict, api_key: str | None):
    selected = config.get("data_provider", {}).get("selected", "the_odds_api")
    if selected == "demo" or not api_key:
        return DemoProvider()
    if selected == "the_odds_api":
        return TheOddsApiProvider(api_key)
    if selected == "odds_api_io":
        return OddsApiIoProvider()
    raise ValueError(f"Proveedor desconocido en config.json: {selected}")
