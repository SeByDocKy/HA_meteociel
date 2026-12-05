"""Solar factor computations shared by the sensors and the weather entities."""

from __future__ import annotations

import math
from datetime import date, datetime, timedelta
from typing import Any

from homeassistant.util import dt as dt_util

from .api import ForecastRow
from .conditions import solar_factor


def row_factor(row: ForecastRow) -> float | None:
    """Solar factor (0.1..1.0) of one forecast row, from its pictogram."""
    return solar_factor(row.description, row.icon, row.precipitation)


def sunshine(location: Any, start: datetime, end: datetime) -> float:
    """Integral of max(0, sin(sun elevation)) over [start, end], in hours."""
    step = timedelta(minutes=15)
    total = 0.0
    t = start + step / 2
    while t < end:
        try:
            elevation = location.solar_elevation(dt_util.as_utc(t))
        except ValueError:
            elevation = 0.0
        total += max(0.0, math.sin(math.radians(elevation))) * 0.25
        t += step
    return total


def daily_factor(
    location: Any, rows: list[ForecastRow], day: date
) -> tuple[float | None, list[dict[str, Any]]]:
    """Mean factor over the day, weighted by the sunshine each row covers.

    Each row is taken to represent the interval centred on its time and
    half-way to its neighbours (so a 6-hour "tendances" row at 13:00 covers
    10:00-16:00). Its weight is the integral of sin(sun elevation) over that
    interval: night counts for nothing, a cloudy noon counts more than a
    cloudy early morning, and a 3-hour row weighs more than an hourly one.
    """
    total = weight_sum = 0.0
    details: list[dict[str, Any]] = []
    for index, row in enumerate(rows):
        if row.time.date() != day:
            continue
        before = row.time - rows[index - 1].time if index > 0 else None
        after = rows[index + 1].time - row.time if index + 1 < len(rows) else None
        before = before or after or timedelta(hours=1)
        after = after or before
        weight = sunshine(location, row.time - before / 2, row.time + after / 2)
        factor = row_factor(row)
        details.append(
            {
                "datetime": row.time.isoformat(),
                "description": row.description,
                "solar_factor": factor,
                "weight": round(weight, 3),
            }
        )
        if factor is None or weight <= 0:
            continue
        total += factor * weight
        weight_sum += weight
    if weight_sum == 0:
        return None, details
    return round(total / weight_sum, 3), details
