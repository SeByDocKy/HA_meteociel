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
        assert daily and "templow" in daily[0] and "solar_factor" in daily[0]
        resp = await hass.services.async_call(
            "weather", "get_forecasts",
            {"entity_id": state.entity_id, "type": "hourly"},
            blocking=True, return_response=True)
        hourly = resp[state.entity_id]["forecast"]
        assert len(hourly) == 16
        assert {h["solar_factor"] for h in hourly} == {1.0, 0.2}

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
    """Trends page = D+3..D+10 only; GFS supplies the first 3 days (Toulon, December)."""
    await hass.config.async_update(
        latitude=43.12, longitude=5.93, time_zone="Europe/Paris"
    )
    tz = dt_util.get_default_time_zone()
    freezer.move_to(datetime(2026, 12, 4, 18, 22, tzinfo=tz))
    evening = False

    def row(day, h, desc):
        return ForecastRow(time=datetime(2026, 12, day, h, tzinfo=tz), temperature=12,
                           precipitation=0.0, description=desc)

    def gfs_rows():
        first_hours = (19, 22) if evening else (7, 10, 13, 16, 19, 22)
        rows = [row(4, h, "Ciel clair") for h in first_hours]
        rows += [row(d, h, "Peu nuageux" if h == 13 else "Couvert")
                 for d in (5, 6) for h in range(1, 23, 3)]
        rows += [row(7, h, "Couvert") for h in (1, 4, 7, 10, 13)]
        return rows

    def trends_rows():  # D+3 .. D+10, 6-hour step
        return [row(d, h, "Mitigé") for d in range(7, 15) for h in (1, 7, 13, 19)]

    async def fetch(self, source, *args):
        return gfs_rows() if source == "gfs" else trends_rows()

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
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {"sources": ["trends"], "scan_interval": 30})
        await hass.async_block_till_done()

        entry = hass.config_entries.async_entries(DOMAIN)[0]
        coordinator = entry.runtime_data["trends"]
        times = [r.time for r in coordinator.data]
        assert times == sorted(times) and len(set(times)) == len(times)
        assert times[0].day == 4 and times[-1].day == 14  # continuous D..D+10
        # trends rows only after the last GFS row (Dec 7 13:00)
        assert all(r.description == "Mitigé" for r in coordinator.data
                   if r.time > datetime(2026, 12, 7, 13, tzinfo=tz))

        base = "sensor.meteociel_toulon_tendances_10_jours_coefficient_solaire"
        assert hass.states.get(base).state not in ("unknown", "unavailable")
        today = hass.states.get(f"{base}_aujourd_hui")
        tomorrow = hass.states.get(f"{base}_demain")
        assert float(today.state) == 1.0, today
        assert 0.25 < float(tomorrow.state) < 0.8, tomorrow
        daily = today.attributes["daily"]
        assert [d["date"] for d in daily][-1] == "2026-12-14"
        assert all(d["solar_factor"] is not None for d in daily[1:])

        weather = hass.states.get("weather.meteociel_toulon_tendances_10_jours")
        resp = await hass.services.async_call(
            "weather", "get_forecasts", {"entity_id": weather.entity_id, "type": "daily"},
            blocking=True, return_response=True)
        days = resp[weather.entity_id]["forecast"]
        assert len(days) == 11
        assert days[1]["solar_factor"] == float(tomorrow.state)

        # Evening refresh: GFS page lost today's daytime rows -> value kept
        evening = True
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
