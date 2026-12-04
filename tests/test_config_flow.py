"""Config flow + setup tests (network mocked)."""
from datetime import datetime, timedelta
from unittest.mock import AsyncMock, patch

from homeassistant import config_entries
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.util import dt as dt_util

from custom_components.meteociel.api import (
    City,
    CitySearchResult,
    ForecastRow,
    MeteocielParseError,
)
from custom_components.meteociel.const import DOMAIN

CLIENT = "custom_components.meteociel.api.MeteocielClient"


def _rows():
    start = dt_util.now().replace(minute=0, second=0, microsecond=0) - timedelta(hours=1)
    return [
        ForecastRow(time=start + timedelta(hours=3 * i), temperature=10 + i,
                    apparent_temperature=9, wind_bearing=200, wind_speed=10,
                    wind_gust=20, precipitation=0.5 if i % 2 else 0.0, humidity=70,
                    pressure=1012, description="Pluie faible" if i % 2 else "Ciel clair")
        for i in range(16)
    ]


async def _fetch(self, source, *args):
    if source == "arome":
        raise MeteocielParseError("no table")
    return _rows()


async def test_full_flow_with_city_choice(hass: HomeAssistant) -> None:
    search = AsyncMock(return_value=CitySearchResult(candidates=[
        City("12345", "saint_martin.htm", "Saint-Martin (06000)"),
        City("23456", "saint_martin.htm", "Saint-Martin (65000)"),
    ]))
    with patch(f"{CLIENT}.search_city", search), patch(f"{CLIENT}.fetch_forecast", _fetch):
        result = await hass.config_entries.flow.async_init(
            DOMAIN, context={"source": config_entries.SOURCE_USER})
        assert result["type"] is FlowResultType.FORM
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {"city_name": "Saint-Martin"})
        assert result["step_id"] == "pick_city"
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {"city": "23456"})
        assert result["step_id"] == "sources"
        # AROME not available -> error
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {"sources": ["gfs", "arome"], "scan_interval": 30})
        assert result["errors"] == {"sources": "source_unavailable"}
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {"sources": ["gfs", "trends"], "scan_interval": 30})
        assert result["type"] is FlowResultType.CREATE_ENTRY
        assert result["data"]["city_id"] == "23456"
        await hass.async_block_till_done()

        states = hass.states.async_entity_ids("weather")
        assert len(states) == 2, states
        state = hass.states.get("weather.meteociel_saint_martin_65000_gfs")
        assert state is not None, states
        assert state.state in ("sunny", "clear-night", "rainy")
        assert state.attributes["temperature"] == 10

        resp = await hass.services.async_call(
            "weather", "get_forecasts",
            {"entity_id": state.entity_id, "type": "daily"},
            blocking=True, return_response=True)
        daily = resp[state.entity_id]["forecast"]
        assert daily and "templow" in daily[0]
        resp = await hass.services.async_call(
            "weather", "get_forecasts",
            {"entity_id": state.entity_id, "type": "hourly"},
            blocking=True, return_response=True)
        assert len(resp[state.entity_id]["forecast"]) == 16

        sensors = hass.states.async_entity_ids("sensor")
        assert len(sensors) == 8, sensors
        last = hass.states.get("sensor.meteociel_saint_martin_65000_gfs_derniere_mise_a_jour")
        assert last is not None and last.state not in ("unknown", "unavailable"), sensors
        now_s = hass.states.get("sensor.meteociel_saint_martin_65000_gfs_coefficient_solaire")
        assert now_s is not None, sensors
        assert float(now_s.state) in (1.0, 0.2)
        assert len(now_s.attributes["forecast"]) == 16
        today = hass.states.get(
            "sensor.meteociel_saint_martin_65000_gfs_coefficient_solaire_aujourd_hui")
        assert today is not None, sensors
        assert "rows" in today.attributes
        tomorrow = hass.states.get(
            "sensor.meteociel_saint_martin_65000_gfs_coefficient_solaire_demain")
        # rows alternate clear (1.0) / light rain (0.2): weighted mean in between
        assert 0.2 < float(tomorrow.state) < 1.0, tomorrow
        assert any(r["weight"] > 0 for r in tomorrow.attributes["rows"])

        # Options: drop trends -> entity removed
        entry = hass.config_entries.async_entries(DOMAIN)[0]
        result = await hass.config_entries.options.async_init(entry.entry_id)
        result = await hass.config_entries.options.async_configure(
            result["flow_id"], {"sources": ["gfs"], "scan_interval": 60})
        assert result["type"] is FlowResultType.CREATE_ENTRY
        await hass.async_block_till_done()
        assert len(hass.states.async_entity_ids("weather")) == 1
        assert len(hass.states.async_entity_ids("sensor")) == 4


async def test_flow_by_id_and_errors(hass: HomeAssistant) -> None:
    search = AsyncMock(return_value=CitySearchResult(city=City("10979", "toulouse.htm", "toulouse")))
    with patch(f"{CLIENT}.search_city", search), patch(f"{CLIENT}.fetch_forecast", _fetch):
        result = await hass.config_entries.flow.async_init(
            DOMAIN, context={"source": config_entries.SOURCE_USER})
        result = await hass.config_entries.flow.async_configure(result["flow_id"], {})
        assert result["errors"] == {"base": "missing_city"}
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {"city_id": "abc"})
        assert result["errors"] == {"city_id": "invalid_city_id"}
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {"city_id": "10979"})
        assert result["step_id"] == "sources"
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {"sources": ["trends"], "scan_interval": 30})
        assert result["type"] is FlowResultType.CREATE_ENTRY
        assert result["title"] == "Toulouse"


async def test_trends_six_hour_rows_toulon(hass: HomeAssistant, freezer) -> None:
    """6-hour trends in Toulon, late afternoon in December (issue: unknown sensors)."""
    await hass.config.async_update(
        latitude=43.12, longitude=5.93, time_zone="Europe/Paris"
    )
    tz = dt_util.get_default_time_zone()
    freezer.move_to(datetime(2026, 12, 4, 18, 22, tzinfo=tz))
    first_fetch = True

    def make(start_day, hours):
        rows = []
        for day in range(start_day, 9):
            for h in hours if day == start_day else (1, 7, 13, 19):
                rows.append(ForecastRow(time=datetime(2026, 12, day, h, tzinfo=tz),
                                        temperature=12, precipitation=0.0,
                                        description="Peu nuageux" if h == 13 else "Couvert"))
        return rows

    async def fetch(self, source, *args):
        nonlocal first_fetch
        if first_fetch:  # morning page still had today's daytime rows
            first_fetch = False
            return make(4, (7, 13, 19))
        return make(4, (19,))  # evening page: only 19:00 left for today

    search = AsyncMock(return_value=CitySearchResult(city=City("1", "toulon.htm", "toulon")))
    with (
        patch(f"{CLIENT}.search_city", search),
        patch(f"{CLIENT}.fetch_forecast", fetch),
        patch("custom_components.meteociel.asyncio.sleep", AsyncMock()),
    ):
        result = await hass.config_entries.flow.async_init(
            DOMAIN, context={"source": config_entries.SOURCE_USER})
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {"city_name": "Toulon"})
        # validation consumed the first fetch; setup gets the full-day page next
        first_fetch = True
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {"sources": ["trends"], "scan_interval": 30})
        await hass.async_block_till_done()

        base = "sensor.meteociel_toulon_tendances_10_jours_coefficient_solaire"
        today = hass.states.get(f"{base}_aujourd_hui")
        tomorrow = hass.states.get(f"{base}_demain")
        assert tomorrow.state not in ("unknown", "unavailable"), tomorrow
        assert 0.25 < float(tomorrow.state) < 0.8
        assert today.state not in ("unknown", "unavailable"), today

        # Evening refresh: page lost today's 07:00 and 13:00 -> value kept
        entry = hass.config_entries.async_entries(DOMAIN)[0]
        coordinator = entry.runtime_data["trends"]
        await coordinator.async_refresh()
        await hass.async_block_till_done()
        assert hass.states.get(f"{base}_aujourd_hui").state == today.state


async def test_periodic_refresh_updates_last_update(hass: HomeAssistant, freezer) -> None:
    """The source page is fetched again after the scan interval."""
    from pytest_homeassistant_custom_component.common import async_fire_time_changed

    calls = 0

    async def fetch(self, source, *args):
        nonlocal calls
        calls += 1
        return _rows()

    search = AsyncMock(return_value=CitySearchResult(city=City("1", "toulon.htm", "toulon")))
    with (
        patch(f"{CLIENT}.search_city", search),
        patch(f"{CLIENT}.fetch_forecast", fetch),
        patch("custom_components.meteociel.asyncio.sleep", AsyncMock()),
    ):
        result = await hass.config_entries.flow.async_init(
            DOMAIN, context={"source": config_entries.SOURCE_USER})
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {"city_name": "Toulon"})
        await hass.config_entries.flow.async_configure(
            result["flow_id"], {"sources": ["gfs"], "scan_interval": 30})
        await hass.async_block_till_done()
        entity = "sensor.meteociel_toulon_gfs_derniere_mise_a_jour"
        first = hass.states.get(entity).state
        before = calls

        freezer.tick(timedelta(minutes=31))
        async_fire_time_changed(hass)
        await hass.async_block_till_done()

        assert calls == before + 1
        assert hass.states.get(entity).state != first
