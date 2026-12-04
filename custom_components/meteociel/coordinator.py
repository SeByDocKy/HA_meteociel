"""Data update coordinator for Météociel (one coordinator per source)."""

from __future__ import annotations

import logging
from datetime import datetime, timedelta

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.device_registry import DeviceEntryType, DeviceInfo
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed
from homeassistant.util import dt as dt_util

from .api import (
    ForecastRow,
    MeteocielClient,
    MeteocielConnectionError,
    MeteocielParseError,
    source_url,
)
from .const import (
    BASE_URL,
    CONF_CITY_ID,
    CONF_CITY_NAME,
    CONF_CITY_SLUG,
    CONF_SCAN_INTERVAL,
    DEFAULT_SCAN_INTERVAL,
    DOMAIN,
    SOURCE_TRENDS,
    SOURCES,
)

_LOGGER = logging.getLogger(__name__)


class MeteocielCoordinator(DataUpdateCoordinator[list[ForecastRow]]):
    """Fetch the forecast table of one source (model or trends) for one city."""

    def __init__(
        self,
        hass: HomeAssistant,
        entry: ConfigEntry,
        client: MeteocielClient,
        source: str,
    ) -> None:
        self.client = client
        self.source = source
        self.city_id: str = entry.data[CONF_CITY_ID]
        self.slug: str = entry.data[CONF_CITY_SLUG]
        self.url = source_url(source, self.city_id, self.slug)
        # "Tendances" only covers D+3..D+10: it is completed with the first
        # three days of the GFS "prévisions" page it follows on from.
        self.base_url = (
            source_url("gfs", self.city_id, self.slug) if source == SOURCE_TRENDS else None
        )
        self.device_info = DeviceInfo(
            identifiers={(DOMAIN, self.city_id)},
            name=f"Météociel {entry.data.get(CONF_CITY_NAME, entry.title)}",
            manufacturer="Météociel",
            model="Prévisions",
            entry_type=DeviceEntryType.SERVICE,
            configuration_url=f"{BASE_URL}/previsions/{self.city_id}/{self.slug}",
        )
        self.last_fetch: datetime | None = None
        minutes = entry.options.get(CONF_SCAN_INTERVAL, DEFAULT_SCAN_INTERVAL)
        super().__init__(
            hass,
            _LOGGER,
            config_entry=entry,
            name=f"{DOMAIN} {self.city_id} {source}",
            update_interval=timedelta(minutes=minutes),
        )

    @property
    def label(self) -> str:
        """Human label of the source."""
        return SOURCES[self.source][1]

    def current_row(self) -> ForecastRow | None:
        """Row covering the current time (last row that already started)."""
        rows = self.data or []
        if not rows:
            return None
        now = dt_util.now()
        if rows[0].time - now > timedelta(hours=6):
            return None  # data does not cover the present (e.g. trends only)
        current = rows[0]
        for row in rows:
            if row.time > now:
                break
            current = row
        return current

    async def _fetch(self, source: str) -> list[ForecastRow]:
        try:
            return await self.client.fetch_forecast(
                source,
                self.city_id,
                self.slug,
                dt_util.get_default_time_zone(),
                dt_util.now(),
            )
        except MeteocielConnectionError as err:
            raise UpdateFailed(f"Météociel unreachable: {err}") from err
        except MeteocielParseError as err:
            raise UpdateFailed(
                f"Cannot read {SOURCES[source][1]} forecast at "
                f"{source_url(source, self.city_id, self.slug)} "
                f"(model not available for this city, or page layout changed): {err}"
            ) from err

    async def _async_update_data(self) -> list[ForecastRow]:
        rows = await self._fetch(self.source)
        if self.source == SOURCE_TRENDS:
            try:
                head = await self._fetch("gfs")
            except UpdateFailed as err:
                _LOGGER.warning("Trends shown without the first 3 days: %s", err)
            else:
                if head:
                    rows = head + [r for r in rows if r.time > head[-1].time]
        self.last_fetch = dt_util.utcnow()
        _LOGGER.debug(
            "%s %s: %d rows from %s to %s",
            self.city_id,
            self.source,
            len(rows),
            rows[0].time.isoformat(),
            rows[-1].time.isoformat(),
        )
        return self._keep_past_rows_of_today(rows)

    def _keep_past_rows_of_today(self, rows: list[ForecastRow]) -> list[ForecastRow]:
        """Prepend today's rows that Météociel already dropped from its page.

        The site only lists upcoming time steps, so late in the day the page
        no longer holds this morning: keep them from the previous refresh so
        that the daily values still cover the whole day.
        """
        if not rows or not self.data:
            return rows
        today = dt_util.now().date()
        first = rows[0].time
        past = [r for r in self.data if r.time < first and r.time.date() >= today]
        return past + rows
