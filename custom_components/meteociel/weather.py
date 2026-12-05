"""Weather entities for Météociel (one per selected source)."""

from __future__ import annotations

from collections import Counter, defaultdict
from datetime import date, datetime
from statistics import mean
from typing import Any

from homeassistant.components.weather import (
    Forecast,
    SingleCoordinatorWeatherEntity,
    WeatherEntityFeature,
)
from homeassistant.const import (
    UnitOfPrecipitationDepth,
    UnitOfPressure,
    UnitOfSpeed,
    UnitOfTemperature,
)
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.sun import get_astral_location, is_up
from homeassistant.util import dt as dt_util

from . import MeteocielConfigEntry
from .api import ForecastRow
from .conditions import ICON_ALIASES, SEVERITY, map_condition
from .const import ATTRIBUTION
from .coordinator import MeteocielCoordinator
from .solar import daily_factor, row_factor


async def async_setup_entry(
    hass: HomeAssistant,
    entry: MeteocielConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Create one weather entity per source."""
    async_add_entities(
        MeteocielWeather(coordinator, entry) for coordinator in entry.runtime_data.values()
    )


def _clean_number(value: float | None) -> float | None:
    if value is None:
        return None
    return round(value, 1)


class MeteocielWeather(SingleCoordinatorWeatherEntity[MeteocielCoordinator]):
    """Météociel forecast of one model (or the 10-day trends) for one city."""

    _attr_attribution = ATTRIBUTION
    _attr_has_entity_name = True
    _attr_native_temperature_unit = UnitOfTemperature.CELSIUS
    _attr_native_precipitation_unit = UnitOfPrecipitationDepth.MILLIMETERS
    _attr_native_pressure_unit = UnitOfPressure.HPA
    _attr_native_wind_speed_unit = UnitOfSpeed.KILOMETERS_PER_HOUR
    _attr_supported_features = (
        WeatherEntityFeature.FORECAST_HOURLY | WeatherEntityFeature.FORECAST_DAILY
    )

    def __init__(self, coordinator: MeteocielCoordinator, entry: MeteocielConfigEntry) -> None:
        super().__init__(coordinator)
        self._attr_unique_id = f"{coordinator.city_id}_{coordinator.source}"
        self._attr_name = coordinator.label
        self._attr_device_info = coordinator.device_info

    # ------------------------------------------------------------------ #
    # Helpers
    # ------------------------------------------------------------------ #

    def _is_day(self, when: datetime) -> bool:
        return is_up(self.hass, dt_util.as_utc(when))

    def _condition(self, row: ForecastRow) -> str | None:
        description = row.description
        if not description and row.icon:
            description = ICON_ALIASES.get(row.icon, row.icon.replace("_", " "))
        return map_condition(description, row.precipitation, self._is_day(row.time))

    @property
    def _rows(self) -> list[ForecastRow]:
        return self.coordinator.data or []

    @property
    def _current(self) -> ForecastRow | None:
        """Row covering the current time (last row that already started)."""
        return self.coordinator.current_row()

    def _upcoming(self) -> list[ForecastRow]:
        current = self._current
        if current is None:
            return []
        return [row for row in self._rows if row.time >= current.time]

    # ------------------------------------------------------------------ #
    # Current conditions (taken from the forecast row covering "now")
    # ------------------------------------------------------------------ #

    @property
    def condition(self) -> str | None:
        row = self._current
        return self._condition(row) if row else None

    @property
    def native_temperature(self) -> float | None:
        return row.temperature if (row := self._current) else None

    @property
    def native_apparent_temperature(self) -> float | None:
        return row.apparent_temperature if (row := self._current) else None

    @property
    def humidity(self) -> float | None:
        return row.humidity if (row := self._current) else None

    @property
    def native_pressure(self) -> float | None:
        return row.pressure if (row := self._current) else None

    @property
    def native_wind_speed(self) -> float | None:
        return row.wind_speed if (row := self._current) else None

    @property
    def native_wind_gust_speed(self) -> float | None:
        return row.wind_gust if (row := self._current) else None

    @property
    def wind_bearing(self) -> float | None:
        return row.wind_bearing if (row := self._current) else None

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        row = self._current
        rows = self._rows
        return {
            "source": self.coordinator.source,
            "source_url": self.coordinator.url,
            "base_url": self.coordinator.base_url,
            "description": row.description if row else None,
            "icon_name": row.icon if row else None,
            "solar_factor": (
                row_factor(row) if row else None
            ),
            "forecast_start": rows[0].time.isoformat() if rows else None,
            "forecast_end": rows[-1].time.isoformat() if rows else None,
        }

    # ------------------------------------------------------------------ #
    # Forecasts
    # ------------------------------------------------------------------ #

    @callback
    def _async_forecast_hourly(self) -> list[Forecast] | None:
        return [
            Forecast(
                datetime=dt_util.as_utc(row.time).isoformat(),
                condition=self._condition(row),
                native_temperature=row.temperature,
                native_apparent_temperature=row.apparent_temperature,
                native_precipitation=row.precipitation,
                humidity=row.humidity,
                native_pressure=row.pressure,
                wind_bearing=row.wind_bearing,
                native_wind_speed=row.wind_speed,
                native_wind_gust_speed=row.wind_gust,
                solar_factor=row_factor(row),  # type: ignore[typeddict-unknown-key]
            )
            for row in self._upcoming()
        ]

    @callback
    def _async_forecast_daily(self) -> list[Forecast] | None:
        by_day: dict[date, list[ForecastRow]] = defaultdict(list)
        for row in self._upcoming():
            by_day[row.time.date()].append(row)

        location, _ = get_astral_location(self.hass)
        all_rows = self._rows
        forecasts: list[Forecast] = []
        for day, rows in sorted(by_day.items()):
            temps = [r.temperature for r in rows if r.temperature is not None]
            precip = [r.precipitation for r in rows if r.precipitation is not None]
            wind = [r.wind_speed for r in rows if r.wind_speed is not None]
            gust = [r.wind_gust for r in rows if r.wind_gust is not None]
            hum = [r.humidity for r in rows if r.humidity is not None]
            pres = [r.pressure for r in rows if r.pressure is not None]

            day_rows = [r for r in rows if self._is_day(r.time)] or rows
            conditions = [c for r in day_rows if (c := self._condition(r))]
            condition = None
            if conditions:
                counts = Counter(conditions)
                condition = max(counts, key=lambda c: (counts[c], SEVERITY.get(c, 0)))

            midnight = datetime.combine(day, datetime.min.time(), tzinfo=rows[0].time.tzinfo)
            forecasts.append(
                Forecast(
                    datetime=dt_util.as_utc(midnight).isoformat(),
                    condition=condition,
                    native_temperature=max(temps) if temps else None,
                    native_templow=min(temps) if temps else None,
                    native_precipitation=_clean_number(sum(precip)) if precip else None,
                    native_wind_speed=max(wind) if wind else None,
                    native_wind_gust_speed=max(gust) if gust else None,
                    humidity=_clean_number(mean(hum)) if hum else None,
                    native_pressure=_clean_number(mean(pres)) if pres else None,
                    solar_factor=daily_factor(location, all_rows, day)[0],  # type: ignore[typeddict-unknown-key]
                )
            )
        return forecasts
