"""Limpieza de la caché diaria ESPN (sin red ni gasto).

Los clientes ESPN cachean por día con nombre ``AAAA-MM-DD-<hash>.json``
y solo leen el fichero de hoy: los de días anteriores nunca se vuelven
a leer. Sin limpieza la caché crecía sin techo (133 MB en 4 días,
auditoría 2026-12-16). Se conservan hoy y ayer (margen de zona
horaria) y se borra el resto, solo ficheros con ese patrón exacto.
Nunca tumba al cliente: cualquier error se ignora.
"""
from __future__ import annotations

import re
from datetime import date, timedelta
from pathlib import Path

_PATTERN = re.compile(r"^(\d{4}-\d{2}-\d{2})-.+\.json$")


def prune_daily_cache(cache_dir: Path, today: date,
                      keep_days: int = 2) -> int:
    """Borra ficheros de caché diaria anteriores a la ventana.

    Devuelve cuántos se borraron. Solo toca nombres
    ``AAAA-MM-DD-*.json`` dentro de ``cache_dir``.
    """
    cutoff = today - timedelta(days=max(1, keep_days) - 1)
    removed = 0
    try:
        entries = list(Path(cache_dir).iterdir())
    except OSError:
        return 0
    for entry in entries:
        match = _PATTERN.match(entry.name)
        if not match:
            continue
        try:
            file_day = date.fromisoformat(match.group(1))
        except ValueError:
            continue
        if file_day >= cutoff:
            continue
        try:
            if entry.is_file():
                entry.unlink()
                removed += 1
        except OSError:
            continue
    return removed
