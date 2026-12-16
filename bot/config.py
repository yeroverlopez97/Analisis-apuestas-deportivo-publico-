"""Carga de configuración desde config.json (sin claves dentro del archivo)."""
from __future__ import annotations

import json
import os
from pathlib import Path

DEFAULT_CONFIG_PATH = Path(__file__).resolve().parent.parent / "config.json"


def load_config(path: str | Path | None = None) -> dict:
    config_path = Path(path) if path else DEFAULT_CONFIG_PATH
    with config_path.open(encoding="utf-8") as fh:
        config = json.load(fh)
    if config.get("auto_betting"):
        raise ValueError(
            "auto_betting=true no está permitido en este prototipo: "
            "modo solo alertas acordado con el usuario."
        )
    if not config.get("competitions"):
        raise ValueError("La configuración no define competiciones")
    return config


def api_key_from_env(config: dict) -> str | None:
    """Lee la clave de The Odds API de la variable de entorno configurada."""
    env_name = config.get("odds_api", {}).get("api_key_env", "ODDS_API_KEY")
    key = os.environ.get(env_name, "").strip()
    return key or None
