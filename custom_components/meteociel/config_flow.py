"""Config flow for the Météociel integration."""

from __future__ import annotations

import asyncio
from typing import Any

import voluptuous as vol
from homeassistant.config_entries import ConfigEntry, ConfigFlow, ConfigFlowResult, OptionsFlow
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.selector import (
    NumberSelector,
    NumberSelectorConfig,
    NumberSelectorMode,
    SelectOptionDict,
    SelectSelector,
    SelectSelectorConfig,
    SelectSelectorMode,
    TextSelector,
)
from homeassistant.util import dt as dt_util

from .api import (
    City,
    MeteocielCityNotFound,
    MeteocielClient,
    MeteocielConnectionError,
    MeteocielError,
)
from .const import (
    CONF_CITY_ID,
    CONF_CITY_NAME,
    CONF_CITY_SLUG,
    CONF_SCAN_INTERVAL,
    CONF_SOURCES,
    DEFAULT_SCAN_INTERVAL,
    DEFAULT_SOURCES,
    DOMAIN,
    MAX_SCAN_INTERVAL,
    MIN_SCAN_INTERVAL,
    SOURCES,
)

CONF_CITY = "city"


def _sources_schema(defaults: dict[str, Any]) -> vol.Schema:
    return vol.Schema(
        {
            vol.Required(
                CONF_SOURCES, default=defaults.get(CONF_SOURCES, DEFAULT_SOURCES)
            ): SelectSelector(
                SelectSelectorConfig(
                    options=[
                        SelectOptionDict(value=key, label=f"{label} ({coverage})")
                        for key, (_, label, coverage) in SOURCES.items()
                    ],
                    multiple=True,
                    mode=SelectSelectorMode.LIST,
                )
            ),
            vol.Required(
                CONF_SCAN_INTERVAL,
                default=defaults.get(CONF_SCAN_INTERVAL, DEFAULT_SCAN_INTERVAL),
            ): NumberSelector(
                NumberSelectorConfig(
                    min=MIN_SCAN_INTERVAL,
                    max=MAX_SCAN_INTERVAL,
                    step=5,
                    unit_of_measurement="min",
                    mode=NumberSelectorMode.BOX,
                )
            ),
        }
    )


async def _validate_sources(
    hass: HomeAssistant, city_id: str, slug: str, sources: list[str]
) -> tuple[dict[str, str], dict[str, str]]:
    """Check that every selected source has a readable page for this city."""
    errors: dict[str, str] = {}
    placeholders: dict[str, str] = {}
    if not sources:
        errors[CONF_SOURCES] = "no_source"
        return errors, placeholders

    client = MeteocielClient(async_get_clientsession(hass))
    tz = dt_util.get_default_time_zone()
    results = await asyncio.gather(
        *(
            client.fetch_forecast(source, city_id, slug, tz, dt_util.now())
            for source in sources
        ),
        return_exceptions=True,
    )
    if any(isinstance(r, MeteocielConnectionError) for r in results):
        errors["base"] = "cannot_connect"
        return errors, placeholders

    failed = [
        SOURCES[source][1]
        for source, result in zip(sources, results, strict=True)
        if isinstance(result, Exception)
    ]
    if failed:
        errors[CONF_SOURCES] = "source_unavailable"
        placeholders["sources"] = ", ".join(failed)
    return errors, placeholders


class MeteocielConfigFlow(ConfigFlow, domain=DOMAIN):
    """Handle a config flow for Météociel."""

    VERSION = 1

    def __init__(self) -> None:
        self._city: City | None = None
        self._candidates: list[City] = []

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Step 1: city name and/or Météociel city id."""
        errors: dict[str, str] = {}
        if user_input is not None:
            name = str(user_input.get(CONF_CITY_NAME) or "").strip()
            city_id = str(user_input.get(CONF_CITY_ID) or "").strip()
            if not name and not city_id:
                errors["base"] = "missing_city"
            elif city_id and not city_id.isdigit():
                errors[CONF_CITY_ID] = "invalid_city_id"
            else:
                client = MeteocielClient(async_get_clientsession(self.hass))
                try:
                    result = await client.search_city(name=name, city_id=city_id)
                except MeteocielCityNotFound:
                    errors["base"] = "city_not_found"
                except MeteocielError:
                    errors["base"] = "cannot_connect"
                else:
                    if result.city is not None:
                        city = result.city
                        if name and city.name == city.slug.removesuffix(".htm"):
                            city = City(city.city_id, city.slug, name)
                        elif not name:
                            city = City(city.city_id, city.slug, city.name.title())
                        self._city = city
                        return await self.async_step_sources()
                    self._candidates = result.candidates
                    return await self.async_step_pick_city()

        return self.async_show_form(
            step_id="user",
            data_schema=self.add_suggested_values_to_schema(
                vol.Schema(
                    {
                        vol.Optional(CONF_CITY_NAME): TextSelector(),
                        vol.Optional(CONF_CITY_ID): TextSelector(),
                    }
                ),
                user_input or {},
            ),
            errors=errors,
        )

    async def async_step_pick_city(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Step 1b: several cities match the name, let the user pick one."""
        if user_input is not None:
            chosen = user_input[CONF_CITY]
            self._city = next(c for c in self._candidates if c.city_id == chosen)
            return await self.async_step_sources()

        return self.async_show_form(
            step_id="pick_city",
            data_schema=vol.Schema(
                {
                    vol.Required(CONF_CITY): SelectSelector(
                        SelectSelectorConfig(
                            options=[
                                SelectOptionDict(
                                    value=c.city_id, label=f"{c.name} (id {c.city_id})"
                                )
                                for c in self._candidates[:100]
                            ],
                            mode=SelectSelectorMode.DROPDOWN,
                        )
                    )
                }
            ),
        )

    async def async_step_sources(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Step 2: choose the forecast models and/or trends."""
        assert self._city is not None
        await self.async_set_unique_id(self._city.city_id)
        self._abort_if_unique_id_configured()

        errors: dict[str, str] = {}
        placeholders = {"city": self._city.name, "sources": ""}
        if user_input is not None:
            errors, extra = await _validate_sources(
                self.hass, self._city.city_id, self._city.slug, user_input[CONF_SOURCES]
            )
            placeholders.update(extra)
            if not errors:
                return self.async_create_entry(
                    title=self._city.name,
                    data={
                        CONF_CITY_ID: self._city.city_id,
                        CONF_CITY_SLUG: self._city.slug,
                        CONF_CITY_NAME: self._city.name,
                    },
                    options={
                        CONF_SOURCES: user_input[CONF_SOURCES],
                        CONF_SCAN_INTERVAL: int(user_input[CONF_SCAN_INTERVAL]),
                    },
                )

        return self.async_show_form(
            step_id="sources",
            data_schema=_sources_schema(user_input or {}),
            errors=errors,
            description_placeholders=placeholders,
        )

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> MeteocielOptionsFlow:
        """Return the options flow."""
        return MeteocielOptionsFlow()


class MeteocielOptionsFlow(OptionsFlow):
    """Change the sources and the refresh interval."""

    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        placeholders = {"city": self.config_entry.title, "sources": ""}
        if user_input is not None:
            errors, extra = await _validate_sources(
                self.hass,
                self.config_entry.data[CONF_CITY_ID],
                self.config_entry.data[CONF_CITY_SLUG],
                user_input[CONF_SOURCES],
            )
            placeholders.update(extra)
            if not errors:
                return self.async_create_entry(
                    data={
                        CONF_SOURCES: user_input[CONF_SOURCES],
                        CONF_SCAN_INTERVAL: int(user_input[CONF_SCAN_INTERVAL]),
                    }
                )

        return self.async_show_form(
            step_id="init",
            data_schema=_sources_schema(user_input or dict(self.config_entry.options)),
            errors=errors,
            description_placeholders=placeholders,
        )
