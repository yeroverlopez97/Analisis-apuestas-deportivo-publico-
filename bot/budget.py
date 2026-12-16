"""Guarda de presupuesto de créditos para el polling en directo.

The Odds API cobra créditos por consulta según mercados x regiones
(por competición). Con el plan gratuito de referencia (500 créditos/mes)
consultar en directo cada pocos minutos agotaría el mes en un día, así
que esta guarda estima el coste, proyecta el consumo y bloquea consultas
que superen el tope diario o mensual configurado.
"""
from __future__ import annotations

import math
import sqlite3
from datetime import date


def estimate_credits(num_competitions: int, num_markets: int, num_regions: int = 1) -> int:
    """Créditos estimados de una ronda de consultas (1 petición por competición)."""
    if min(num_competitions, num_markets, num_regions) < 1:
        raise ValueError("competiciones, mercados y regiones deben ser >= 1")
    return num_competitions * num_markets * num_regions


def projected_monthly_credits(
    *,
    poll_interval_seconds: int,
    live_hours_per_day: float,
    credits_per_poll: int,
    days: int = 30,
) -> float:
    """Créditos/mes si se consulta en directo a ese ritmo cada día."""
    if poll_interval_seconds <= 0:
        raise ValueError("El intervalo de consulta debe ser positivo")
    polls_per_day = live_hours_per_day * 3600 / poll_interval_seconds
    return polls_per_day * credits_per_poll * days


def min_interval_seconds_for_budget(
    *,
    monthly_credits: int,
    live_hours_per_day: float,
    credits_per_poll: int,
    days: int = 30,
) -> int:
    """Intervalo mínimo entre consultas en directo para no pasar el presupuesto."""
    if monthly_credits <= 0 or credits_per_poll <= 0:
        raise ValueError("presupuesto y coste por consulta deben ser positivos")
    polls_allowed_per_day = monthly_credits / days / credits_per_poll
    if polls_allowed_per_day <= 0:
        return math.inf  # type: ignore[return-value]
    return math.ceil(live_hours_per_day * 3600 / polls_allowed_per_day)


class CreditGuard:
    """Registra créditos gastados en SQLite y decide si se puede consultar."""

    def __init__(
        self,
        conn: sqlite3.Connection,
        *,
        monthly_credits: int = 500,
        daily_credit_cap: int = 16,
    ) -> None:
        self.conn = conn
        self.monthly_credits = monthly_credits
        self.daily_credit_cap = daily_credit_cap
        self.conn.execute(
            "CREATE TABLE IF NOT EXISTS credit_usage ("
            " day TEXT PRIMARY KEY, credits INTEGER NOT NULL DEFAULT 0)"
        )
        self.conn.commit()

    def used_today(self, today: date | None = None) -> int:
        day = (today or date.today()).isoformat()
        row = self.conn.execute(
            "SELECT credits FROM credit_usage WHERE day = ?", (day,)
        ).fetchone()
        return int(row[0]) if row else 0

    def used_this_month(self, today: date | None = None) -> int:
        prefix = (today or date.today()).strftime("%Y-%m")
        row = self.conn.execute(
            "SELECT COALESCE(SUM(credits), 0) FROM credit_usage WHERE day LIKE ?",
            (prefix + "%",),
        ).fetchone()
        return int(row[0])

    def can_spend(self, credits: int, today: date | None = None) -> tuple[bool, str]:
        if credits < 0:
            raise ValueError("credits no puede ser negativo")
        if self.used_today(today) + credits > self.daily_credit_cap:
            return False, (
                f"tope diario de créditos alcanzado "
                f"({self.used_today(today)}+{credits} > {self.daily_credit_cap})"
            )
        if self.used_this_month(today) + credits > self.monthly_credits:
            return False, (
                f"presupuesto mensual de créditos alcanzado "
                f"({self.used_this_month(today)}+{credits} > {self.monthly_credits})"
            )
        return True, "ok"

    def spend(self, credits: int, today: date | None = None) -> None:
        ok, reason = self.can_spend(credits, today)
        if not ok:
            raise RuntimeError(f"Consulta bloqueada por la guarda de créditos: {reason}")
        day = (today or date.today()).isoformat()
        self.conn.execute(
            "INSERT INTO credit_usage (day, credits) VALUES (?, ?) "
            "ON CONFLICT(day) DO UPDATE SET credits = credits + excluded.credits",
            (day, credits),
        )
        self.conn.commit()
