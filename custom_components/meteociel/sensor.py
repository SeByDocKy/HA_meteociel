"""Solar factor sensors (sunshine weight derived from the Météociel pictogram)."""

from __future__ import annotations

from datetime import date, datetime, timedelta
from typing import Any

from homeassistant.components.sensor import (
    RestoreSensor,
    SensorDeviceClass,
    SensorEntity,
    SensorStateClass,
)
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.sun import get_astral_location
from homeassistant.helpers.update_coordinator import CoordinatorEntity
from homeassistant.util import dt as dt_util

from . import MeteocielConfigEntry
from .const import (
    ATTRIBUTION,
    SENSOR_LAST_UPDATE,
    SENSOR_SOLAR_NOW,
    SENSOR_SOLAR_TODAY,
    SENSOR_SOLAR_TOMORROW,
)
from .coordinator import MeteocielCoordinator
from .solar import daily_factor, row_factor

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
    entities: list[SensorEntity] = []
    for coordinator in entry.runtime_data.values():
        entities.extend(MeteocielSolarSensor(coordinator, key) for key in NAMES)
        entities.append(MeteocielLastUpdateSensor(coordinator))
    async_add_entities(entities)


class MeteocielLastUpdateSensor(CoordinatorEntity[MeteocielCoordinator], SensorEntity):
    """Time of the last successful download of the source page (diagnostic)."""

    _attr_has_entity_name = True
    _attr_device_class = SensorDeviceClass.TIMESTAMP
    _attr_entity_category = EntityCategory.DIAGNOSTIC
    _attr_icon = "mdi:update"

    def __init__(self, coordinator: MeteocielCoordinator) -> None:
        super().__init__(coordinator)
        self._attr_unique_id = (
            f"{coordinator.city_id}_{coordinator.source}_{SENSOR_LAST_UPDATE}"
        )
        self._attr_name = f"{coordinator.label} dernière mise à jour"
        self._attr_device_info = coordinator.device_info

    @property
    def native_value(self) -> datetime | None:
        return self.coordinator.last_fetch

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        rows = self.coordinator.data or []
        return {
            "source_url": self.coordinator.url,
            "rows": len(rows),
            "first_row": rows[0].time.isoformat() if rows else None,
            "last_row": rows[-1].time.isoformat() if rows else None,
        }


class MeteocielSolarSensor(CoordinatorEntity[MeteocielCoordinator], RestoreSensor):
    """Sunshine weight: 1.0 = clear sky, 0.1 = storm / heavy overcast."""

    _attr_attribution = ATTRIBUTION
    _attr_has_entity_name = True
    _attr_icon = "mdi:solar-power-variant"
    _attr_state_class = SensorStateClass.MEASUREMENT
    _attr_suggested_display_precision = 2
    _unrecorded_attributes = frozenset({"forecast", "rows", "daily"})

    def __init__(self, coordinator: MeteocielCoordinator, key: str) -> None:
        super().__init__(coordinator)
        self._key = key
        self._attr_unique_id = f"{coordinator.city_id}_{coordinator.source}_{key}"
        self._attr_name = f"{coordinator.label} {NAMES[key]}"
        self._attr_device_info = coordinator.device_info

    async def async_added_to_hass(self) -> None:
        """Restore the last daily value (used if the page no longer has the day)."""
        await super().async_added_to_hass()
        self._restored: tuple[str, float] | None = None
        if self._key == SENSOR_SOLAR_NOW:
            return
        last_state = await self.async_get_last_state()
        last_data = await self.async_get_last_sensor_data()
        if last_state and last_data and last_data.native_value is not None:
            if restored_date := last_state.attributes.get("date"):
                self._restored = (restored_date, float(last_data.native_value))

    # -- daily value ------------------------------------------------------ #

    def _daily_factor(self, day: date) -> tuple[float | None, list[dict[str, Any]]]:
        location, _ = get_astral_location(self.hass)
        return daily_factor(location, self.coordinator.data or [], day)

    # -- state ------------------------------------------------------------ #

    @property
    def native_value(self) -> float | None:
        if self._key == SENSOR_SOLAR_NOW:
            row = self.coordinator.current_row()
            return row_factor(row) if row else None
        day = self._target_day()
        value = self._daily_factor(day)[0]
        if value is not None:
            self._restored = (day.isoformat(), value)
        elif (restored := getattr(self, "_restored", None)) and restored[0] == day.isoformat():
            value = restored[1]
        return value

    def _target_day(self) -> date:
        day = dt_util.now().date()
        if self._key == SENSOR_SOLAR_TOMORROW:
            day += timedelta(days=1)
        return day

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
                        "solar_factor": row_factor(r),
                    }
                    for r in upcoming
                ],
            }
        day = self._target_day()
        attrs: dict[str, Any] = {"date": day.isoformat(), "rows": self._daily_factor(day)[1]}
        if self._key == SENSOR_SOLAR_TODAY:
            days = sorted({r.time.date() for r in (self.coordinator.data or [])})
            attrs["daily"] = [
                {"date": d.isoformat(), "solar_factor": self._daily_factor(d)[0]}
                for d in days
                if d >= day
            ]
        return attrs
