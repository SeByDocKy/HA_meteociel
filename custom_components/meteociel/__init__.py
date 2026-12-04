"""The Météociel integration."""

from __future__ import annotations

import asyncio

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from .api import MeteocielClient
from .const import (
    CONF_CITY_ID,
    CONF_SOURCES,
    DEFAULT_SOURCES,
    DOMAIN,
    SENSOR_KEYS,
)
from .coordinator import MeteocielCoordinator

PLATFORMS: list[Platform] = [Platform.SENSOR, Platform.WEATHER]

type MeteocielConfigEntry = ConfigEntry[dict[str, MeteocielCoordinator]]


async def async_setup_entry(hass: HomeAssistant, entry: MeteocielConfigEntry) -> bool:
    """Set up Météociel from a config entry."""
    client = MeteocielClient(async_get_clientsession(hass))
    sources: list[str] = entry.options.get(CONF_SOURCES, DEFAULT_SOURCES)

    coordinators = {
        source: MeteocielCoordinator(hass, entry, client, source) for source in sources
    }
    # Refresh sources one after the other to stay gentle with the website.
    for coordinator in coordinators.values():
        await coordinator.async_config_entry_first_refresh()
        await asyncio.sleep(0.5)

    entry.runtime_data = coordinators

    # Drop entities of sources that were deselected in the options.
    registry = er.async_get(hass)
    city_id = entry.data[CONF_CITY_ID]
    wanted = {f"{city_id}_{source}" for source in sources} | {
        f"{city_id}_{source}_{key}" for source in sources for key in SENSOR_KEYS
    }
    for reg_entry in er.async_entries_for_config_entry(registry, entry.entry_id):
        if reg_entry.unique_id not in wanted:
            registry.async_remove(reg_entry.entity_id)

    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    entry.async_on_unload(entry.add_update_listener(_async_update_listener))
    return True


async def _async_update_listener(hass: HomeAssistant, entry: MeteocielConfigEntry) -> None:
    await hass.config_entries.async_reload(entry.entry_id)


async def async_unload_entry(hass: HomeAssistant, entry: MeteocielConfigEntry) -> bool:
    """Unload a config entry."""
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)


__all__ = ["DOMAIN", "MeteocielConfigEntry"]
