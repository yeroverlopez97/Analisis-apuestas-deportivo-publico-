"""Cliente OddsPapi v4 (plan gratuito: 250 peticiones/mes, sin tarjeta).

Estado: conectado con la clave gratuita guardada por la vía segura
de Muse como conexión `custom.odds-papi` (placement query_param
`apiKey`, host api.oddspapi.io, verificado en vivo el 2026-12-13);
este cliente pide una URL con surrogate a
`dynamic_credentials` y Muse sustituye la clave real solo en la
petición saliente aprobada. Respaldo documentado: variable de entorno
ODDSPAPI_API_KEY. La clave nunca va en código, config ni logs, y los
errores nunca incluyen la URL (llevaría la clave/surrogate).

Guarda de presupuesto: cada llamada real se registra en SQLite antes de
hacerse y se bloquea si superaría el tope mensual configurado (250).
Sin credencial no se gasta presupuesto ni se hace ninguna llamada.
"""
from __future__ import annotations

import json
import os
import sqlite3
import sys
import urllib.error
import urllib.parse
import urllib.request
from datetime import date

BASE_URL = "https://api.oddspapi.io/v4"
API_HOST = "api.oddspapi.io"
CREDENTIAL_NAME = "custom.odds-papi"
ENV_KEY = "ODDSPAPI_API_KEY"
FREE_MONTHLY_REQUESTS = 250
_DYNAMIC_CREDENTIALS_DIR = "/opt/muse/skills/custom-connector-setup/bin"


class OddsPapiError(RuntimeError):
    """Fallo controlado al consultar OddsPapi (sin clave en el mensaje)."""


class OddsPapiNotConfigured(OddsPapiError):
    """Aún no hay clave guardada por la vía segura ni en el entorno."""


class OddsPapiBudgetExceeded(OddsPapiError):
    """La guarda mensual bloquea la llamada para no agotar el plan gratis."""


class OddsPapiBudget:
    """Contador mensual de peticiones en SQLite (tope del plan gratuito)."""

    def __init__(self, conn: sqlite3.Connection,
                 monthly_limit: int = FREE_MONTHLY_REQUESTS) -> None:
        self.conn = conn
        self.monthly_limit = monthly_limit
        self.conn.execute(
            "CREATE TABLE IF NOT EXISTS oddspapi_usage ("
            " month TEXT PRIMARY KEY, requests INTEGER NOT NULL DEFAULT 0)"
        )
        self.conn.commit()

    def used_this_month(self, today: date | None = None) -> int:
        month = (today or date.today()).strftime("%Y-%m")
        row = self.conn.execute(
            "SELECT requests FROM oddspapi_usage WHERE month = ?", (month,)
        ).fetchone()
        return int(row[0]) if row else 0

    def reserve(self, today: date | None = None) -> int:
        """Registra una petición antes de hacerla; bloquea si pasa el tope."""
        used = self.used_this_month(today)
        if used + 1 > self.monthly_limit:
            raise OddsPapiBudgetExceeded(
                f"Presupuesto OddsPapi agotado: {used}/{self.monthly_limit} "
                "peticiones este mes (plan gratuito). No se hace la llamada."
            )
        month = (today or date.today()).strftime("%Y-%m")
        self.conn.execute(
            "INSERT INTO oddspapi_usage (month, requests) VALUES (?, 1) "
            "ON CONFLICT(month) DO UPDATE SET requests = requests + 1",
            (month,),
        )
        self.conn.commit()
        return used + 1


def _surrogate_url(url: str) -> str:
    """URL con surrogate de la credencial segura custom.odds-papi."""
    if _DYNAMIC_CREDENTIALS_DIR not in sys.path:
        sys.path.insert(0, _DYNAMIC_CREDENTIALS_DIR)
    from dynamic_credentials import url_with_surrogate_query_param

    return url_with_surrogate_query_param(
        url, CREDENTIAL_NAME, allowed_hosts=[API_HOST]
    )


def _default_transport(url: str, timeout: float) -> tuple[int, bytes]:
    class NoRedirect(urllib.request.HTTPRedirectHandler):
        def redirect_request(self, *args):  # no seguir redirecciones con clave
            raise OddsPapiError("OddsPapi redirigió la petición; se rechaza por seguridad.")

    request = urllib.request.Request(url, headers={"Accept": "application/json"})
    try:
        with urllib.request.build_opener(NoRedirect()).open(
            request, timeout=timeout
        ) as response:
            return response.status, response.read()
    except urllib.error.HTTPError as exc:
        return exc.code, b""


class OddsPapiClient:
    """Cliente v4; `transport`/`url_builder` inyectables para tests sin red."""

    def __init__(
        self,
        *,
        budget: OddsPapiBudget | None = None,
        timeout: float = 30.0,
        transport=None,
        url_builder=None,
        environ: dict | None = None,
    ) -> None:
        self.budget = budget
        self.timeout = timeout
        self.transport = transport or _default_transport
        self.url_builder = url_builder  # None = credencial segura / entorno
        self.environ = os.environ if environ is None else environ

    def _authorized_url(self, url: str) -> str:
        if self.url_builder is not None:
            return self.url_builder(url)
        try:
            return _surrogate_url(url)
        except Exception:
            env_key = (self.environ.get(ENV_KEY) or "").strip()
            if env_key:
                sep = "&" if "?" in url else "?"
                return f"{url}{sep}apiKey={urllib.parse.quote(env_key, safe='')}"
            raise OddsPapiNotConfigured(
                "OddsPapi aún sin clave: el usuario debe crear la cuenta "
                "gratuita y guardar la clave por la vía segura de Muse "
                f"({CREDENTIAL_NAME}, query_param apiKey) o, como respaldo, "
                f"en la variable de entorno {ENV_KEY}. Nunca en el chat."
            ) from None

    def _get(self, path: str, params: dict | None = None):
        query = urllib.parse.urlencode(
            {k: v for k, v in (params or {}).items() if v is not None}
        )
        url = f"{BASE_URL}{path}" + (f"?{query}" if query else "")
        authorized = self._authorized_url(url)  # sin clave: ni llamada ni gasto
        if self.budget is not None:
            self.budget.reserve()
        try:
            status, body = self.transport(authorized, self.timeout)
        except OddsPapiError:
            raise
        except Exception as exc:
            raise OddsPapiError(
                f"OddsPapi no respondió ({type(exc).__name__})."
            ) from exc
        if status == 429:
            raise OddsPapiError(
                "OddsPapi devolvió 429 (límite alcanzado): parar y no reintentar en bucle."
            )
        if status != 200:
            raise OddsPapiError(
                f"OddsPapi devolvió HTTP {status} en {path} "
                "(clave inválida o cobertura no incluida en la clave)."
            )
        try:
            return json.loads(body.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise OddsPapiError("OddsPapi devolvió algo que no es JSON válido.") from exc

    # -- endpoints v4 ---------------------------------------------------------
    def sports(self):
        return self._get("/sports")

    def tournaments(self, sport_id):
        return self._get("/tournaments", {"sportId": sport_id})

    def fixtures(self, **params):
        """params típicos: sportId, tournamentId, from, to (máx. 10 días)."""
        return self._get("/fixtures", params)

    def odds(self, fixture_id, **params):
        return self._get("/odds", {"fixtureId": fixture_id, **params})

    def bookmakers(self):
        """Catálogo real de la clave: comprobar winamax.es y player props."""
        return self._get("/bookmakers")

    def markets(self):
        return self._get("/markets")
