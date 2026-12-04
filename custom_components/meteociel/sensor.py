"""Solar factor sensors (sunshine weight derived from the Météociel pictogram)."""

from __future__ import annotations

import math
from datetime import date, timedelta
from typing import Any

from homeassistant.components.sensor import SensorEntity, SensorStateClass
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.sun import get_astral_location
from homeassistant.helpers.update_coordinator import CoordinatorEntity
from homeassistant.util import dt as dt_util

from . import MeteocielConfigEntry
from .api import ForecastRow
from .conditions import solar_factor
from .const import (
    ATTRIBUTION,
    SENSOR_SOLAR_NOW,
    SENSOR_SOLAR_TODAY,
    SENSOR_SOLAR_TOMORROW,
)
from .coordinator import MeteocielCoordinator

NAMES = {
    SENSOR_SOLAR_NOW: "coefficient solaire",
    SENSOR_SOLAR_TODAY: "coefficient solaire aujourd'hui",
    SENSOR_SOLAR_TOMORROW: "coefficient solaire demain",
}


async def async_setup_entry(
    hass: HomeAssistant,
    entry: MeteocielConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Create the solar factor sensors of every source."""
    async_add_entities(
        MeteocielSolarSensor(coordinator, key)
        for coordinator in entry.runtime_data.values()
        for key in NAMES
    )


def _row_factor(row: ForecastRow) -> float | None:
    return solar_factor(row.description, row.icon, row.precipitation)


class MeteocielSolarSensor(CoordinatorEntity[MeteocielCoordinator], SensorEntity):
    """Sunshine weight: 1.0 = clear sky, 0.1 = storm / heavy overcast."""

    _attr_attribution = ATTRIBUTION
    _attr_has_entity_name = True
    _attr_icon = "mdi:solar-power-variant"
    _attr_state_class = SensorStateClass.MEASUREMENT
    _attr_suggested_display_precision = 2
    _unrecorded_attributes = frozenset({"forecast", "rows"})

    def __init__(self, coordinator: MeteocielCoordinator, key: str) -> None:
        super().__init__(coordinator)
        self._key = key
        self._attr_unique_id = f"{coordinator.city_id}_{coordinator.source}_{key}"
        self._attr_name = f"{coordinator.label} {NAMES[key]}"
        self._attr_device_info = coordinator.device_info

    # -- daily value ------------------------------------------------------ #

    def _daily_factor(self, day: date) -> tuple[float | None, list[dict[str, Any]]]:
        """Mean factor over the day, weighted by sin(sun elevation) x row duration.

        Night rows get no weight, and a cloudy noon counts more than a cloudy
        early morning, which is what matters for PV production.
        """
        location, _ = get_astral_location(self.hass)
        total = weight_sum = 0.0
        details: list[dict[str, Any]] = []
        all_rows = self.coordinator.data or []
        for index, row in enumerate(all_rows):
            if row.time.date() != day:
                continue
            factor = _row_factor(row)
            # Duration covered by the row (time to the next one), so that a
            # 3-hour row weighs three times an hourly one when a model mixes
            # steps (e.g. hourly then 3-hourly further out).
            if index + 1 < len(all_rows):
                step = all_rows[index + 1].time - row.time
            elif index > 0:
                step = row.time - all_rows[index - 1].time
            else:
                step = timedelta(hours=1)
            hours = max(step.total_seconds() / 3600, 0.0)
            try:
                elevation = location.solar_elevation(dt_util.as_utc(row.time + step / 2))
            except ValueError:
                elevation = 0.0
            weight = max(0.0, math.sin(math.radians(elevation))) * hours
            if factor is None or weight <= 0:
                continue
            total += factor * weight
            weight_sum += weight
            details.append(
                {
                    "datetime": row.time.isoformat(),
                    "description": row.description,
                    "solar_factor": factor,
                    "weight": round(weight, 3),
                }
            )
        if weight_sum == 0:
            return None, details
        return round(total / weight_sum, 3), details

    # -- state ------------------------------------------------------------ #

    @property
    def native_value(self) -> float | None:
        if self._key == SENSOR_SOLAR_NOW:
            row = self.coordinator.current_row()
            return _row_factor(row) if row else None
        day = dt_util.now().date()
        if self._key == SENSOR_SOLAR_TOMORROW:
            day += timedelta(days=1)
        return self._daily_factor(day)[0]

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        if self._key == SENSOR_SOLAR_NOW:
            row = self.coordinator.current_row()
            upcoming = [
                r for r in (self.coordinator.data or []) if row is None or r.time >= row.time
            ]
            return {
                "description": row.description if row else None,
                "icon_name": row.icon if row else None,
                "forecast": [
                    {
                        "datetime": r.time.isoformat(),
                        "description": r.description,
                        "solar_factor": _row_factor(r),
                    }
                    for r in upcoming
                ],
            }
        day = dt_util.now().date()
        if self._key == SENSOR_SOLAR_TOMORROW:
            day += timedelta(days=1)
        return {"date": day.isoformat(), "rows": self._daily_factor(day)[1]}
