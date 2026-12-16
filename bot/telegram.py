"""Notificador de Telegram (Bot API) usando solo stdlib.

Seguridad:
- El token se lee SOLO de la variable de entorno (TELEGRAM_BOT_TOKEN por
  defecto). Nunca va en el código ni en config.json, y nunca se imprime.
- El chat_id puede venir de config.json o de TELEGRAM_CHAT_ID.
- Sin token o sin chat_id: modo dry-run, imprime la alerta en consola
  tal y como se enviaría. No se envía nada real.
"""
from __future__ import annotations

import json
import os
import urllib.request
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

from .core import Alert

CANARY_TZ = ZoneInfo("Atlantic/Canary")


def format_alert_es(alert: Alert) -> str:
    """Texto de la alerta en español, con hora en Atlantic/Canary."""
    try:
        created = datetime.fromisoformat(alert.created_at)
        if created.tzinfo is None:
            created = created.replace(tzinfo=timezone.utc)
        hora = created.astimezone(CANARY_TZ).strftime("%d/%m/%Y %H:%M")
    except ValueError:
        hora = alert.created_at
    if alert.phase == "live":
        fase = "En directo"
        if alert.event_minute is not None:
            fase += f" · min {alert.event_minute}"
        if alert.score:
            fase += f" · marcador {alert.score}"
    else:
        fase = "Prepartido"
    demo = "⚠️ DEMO FICTICIO — no es una señal real\n" if alert.is_demo else ""
    jugador = ""
    if alert.player:
        jugador = f"Jugador: {alert.player}"
        if alert.team:
            jugador += f" ({alert.team})"
        jugador += "\n"
        if alert.projection_mean is not None:
            proyeccion = f"{alert.projection_mean:.1f}".replace(".", ",")
            jugador += f"Proyección del modelo: {proyeccion}"
            if alert.projection_sd is not None:
                dispersion = f"{alert.projection_sd:.1f}".replace(".", ",")
                jugador += f" (±{dispersion})"
            jugador += "\n"
        if alert.hit_rate:
            jugador += f"Frecuencia: {alert.hit_rate}\n"
    referencia = f"Referencia: {alert.reference}\n" if alert.reference else ""
    precision = ""
    if alert.confidence:
        precision = f"Confianza: {alert.confidence}\n"
        if alert.reason:
            precision += f"Por qué: {alert.reason}\n"
    return (
        f"{demo}🔔 Alerta de valor\n"
        f"Competición: {alert.competition}\n"
        f"Partido: {alert.event}\n"
        f"{jugador}"
        f"Mercado: {alert.market} · {alert.outcome}\n"
        f"Casa: {alert.bookmaker}\n"
        f"Cuota: {alert.candidate_odds:.2f} (cuota justa {alert.fair_odds:.2f})\n"
        f"Probabilidad estimada: {alert.fair_probability:.1%}\n"
        f"EV: {alert.ev:+.1%}\n"
        f"{referencia}"
        f"{precision}"
        f"Fase: {fase}\n"
        f"Hora (Canarias): {hora}"
    )


class TelegramNotifier:
    def __init__(
        self,
        token: str | None = None,
        chat_id: str | int | None = None,
        *,
        opener=None,  # inyectable para tests; por defecto urllib
        timeout: int = 15,
    ) -> None:
        self.token = token or None
        self.chat_id = str(chat_id) if chat_id not in (None, "") else None
        self.opener = opener or urllib.request.urlopen
        self.timeout = timeout

    @property
    def dry_run(self) -> bool:
        return not self.token or not self.chat_id

    @classmethod
    def from_config(cls, config: dict) -> "TelegramNotifier":
        tg = config.get("telegram", {})
        token = os.environ.get(tg.get("token_env", "TELEGRAM_BOT_TOKEN"), "").strip() or None
        chat_id = (
            os.environ.get(tg.get("chat_id_env", "TELEGRAM_CHAT_ID"), "").strip()
            or tg.get("chat_id")
            or None
        )
        return cls(token=token, chat_id=chat_id)

    def send_alert(self, alert: Alert) -> bool:
        """Envía la alerta; en dry-run la imprime. Devuelve True si se envió."""
        text = format_alert_es(alert)
        if self.dry_run:
            print("[Telegram dry-run: sin token/chat_id, no se envía nada]")
            print(text)
            return False
        payload = json.dumps(
            {"chat_id": self.chat_id, "text": text, "disable_web_page_preview": True}
        ).encode("utf-8")
        request = urllib.request.Request(
            f"https://api.telegram.org/bot{self.token}/sendMessage",
            data=payload,
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with self.opener(request, timeout=self.timeout) as response:
            body = json.loads(response.read().decode("utf-8"))
        if not body.get("ok"):
            raise RuntimeError(f"Telegram rechazó el mensaje: {body.get('description', body)}")
        return True

    def fetch_chat_ids(self) -> list[dict]:
        """Lee getUpdates para descubrir el chat_id tras escribir al bot.

        Solo lee; no envía mensajes. Requiere token en el entorno.
        """
        if not self.token:
            raise RuntimeError("Falta el token en la variable de entorno")
        request = urllib.request.Request(
            f"https://api.telegram.org/bot{self.token}/getUpdates"
        )
        with self.opener(request, timeout=self.timeout) as response:
            body = json.loads(response.read().decode("utf-8"))
        return parse_chat_ids(body)


def parse_chat_ids(get_updates_payload: dict) -> list[dict]:
    """Extrae {chat_id, name} únicos de una respuesta de getUpdates."""
    chats: dict[str, dict] = {}
    for update in get_updates_payload.get("result", []):
        message = update.get("message") or update.get("channel_post") or {}
        chat = message.get("chat") or {}
        if "id" in chat:
            name = (
                chat.get("title")
                or " ".join(
                    x for x in (chat.get("first_name"), chat.get("last_name")) if x
                )
                or chat.get("username")
                or ""
            )
            chats[str(chat["id"])] = {"chat_id": str(chat["id"]), "name": name}
    return list(chats.values())
