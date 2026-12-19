"""Lightweight 5-field cron matcher (minute hour day month weekday) with zero extra deps."""

from __future__ import annotations

from datetime import datetime

from nomad.core.errors import ConfigError


def _parse_field(expr: str, low: int, high: int) -> set[int]:
    values: set[int] = set()
    for part in expr.split(","):
        part = part.strip()
        if not part:
            continue
        if "/" in part:
            base, step_str = part.split("/", 1)
            step = int(step_str)
            if step <= 0:
                raise ConfigError(f"Invalid cron step: {part}")
            start, end = (low, high) if base == "*" else _parse_range(base, low, high)
            values.update(range(start, end + 1, step))
        elif part == "*":
            values.update(range(low, high + 1))
        elif "-" in part:
            start, end = _parse_range(part, low, high)
            values.update(range(start, end + 1))
        else:
            val = int(part)
            if val < low or val > high:
                raise ConfigError(f"Cron value {val} out of range [{low}, {high}]")
            values.add(val)
    if not values:
        raise ConfigError(f"Empty cron field: {expr}")
    return values


def _parse_range(expr: str, low: int, high: int) -> tuple[int, int]:
    a_str, b_str = expr.split("-", 1)
    a, b = int(a_str), int(b_str)
    if a < low or b > high or a > b:
        raise ConfigError(f"Invalid cron range '{expr}' for [{low}, {high}]")
    return a, b


def cron_matches(expression: str, dt: datetime) -> bool:
    """Return True if `dt` satisfies the standard 5-field cron expression."""
    fields = expression.split()
    if len(fields) != 5:
        raise ConfigError(
            f"Cron expression must have 5 fields (min hour dom mon dow), got: '{expression}'"
        )
    minutes = _parse_field(fields[0], 0, 59)
    hours = _parse_field(fields[1], 0, 23)
    doms = _parse_field(fields[2], 1, 31)
    months = _parse_field(fields[3], 1, 12)
    dows = _parse_field(fields[4], 0, 6)  # 0=Sunday..6=Saturday
    cron_dow = (dt.weekday() + 1) % 7
    return (
        dt.minute in minutes
        and dt.hour in hours
        and dt.day in doms
        and dt.month in months
        and cron_dow in dows
    )
