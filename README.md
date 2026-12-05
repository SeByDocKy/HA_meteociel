# Météociel for Home Assistant

[![hacs_badge](https://img.shields.io/badge/HACS-Custom-41BDF5.svg)](https://hacs.xyz/)
[![Validate](https://github.com/SeByDocKy/HA_meteociel/actions/workflows/validate.yml/badge.svg)](https://github.com/SeByDocKy/HA_meteociel/actions/workflows/validate.yml)

Unofficial Home Assistant integration that reads the forecasts published by
[Météociel](https://www.meteociel.fr/) for a city, from one or several weather models
and/or the 10-day trends. Each selected source becomes a `weather` entity with hourly and
daily forecasts, so you can compare models side by side.

> Météociel has no public API: this integration reads the public web pages. Keep the refresh
> interval reasonable (default 30 min) and be aware that a change in the site layout can break
> parsing until the integration is updated.

## Features

- City selection **by name and/or by Météociel `city_id`** (the id wins when both are given).
  When a name matches several cities, a second step lets you pick the right one.
- **Multi-source**: tick any combination of trends and models; one `weather` entity per source.
- Hourly forecast (the native step of the source: 1 h, 3 h or 6 h) and a daily forecast
  aggregated from it (max/min temperature, total precipitation, max wind, dominant daytime
  condition).
- Current conditions taken from the forecast row covering "now".
- **Weather pictogram** ("Temps" column) read from its label (`Ciel clair`, `Peu nuageux`,
  `Mitigé`, `Couvert`…) with the pictogram file name as fallback.
- **Solar factor** sensors (1.0 = clear sky … 0.1 = storm) to weight a PV production forecast.
- Options flow to add/remove sources and change the refresh interval without re-adding the city.
- Fully asynchronous (aiohttp + BeautifulSoup), no pandas/numpy/requests dependency.

## Available sources

| Key         | Source                 | Coverage                |
|-------------|------------------------|-------------------------|
| `trends`    | Tendances              | Global, 10 days (see below) |
| `gfs`       | GFS                    | Global, 25 km           |
| `wrf`       | WRF                    | Western Europe, 5 km    |
| `wrf-1h`    | WRF (1 h step)         | Western Europe, 5 km    |
| `arome`     | AROME                  | France, 1 km            |
| `arome-1h`  | AROME (1 h step)       | France, 1 km            |
| `arpege-1h` | ARPEGE (1 h step)      | Europe, 10 km           |
| `iconeu`    | ICON-EU                | Europe, 7 km            |
| `icond2`    | ICON-D2                | Central Europe, 2.2 km  |

**Trends (10 days)**: Météociel's "tendances" page only covers **D+3 to D+10** (4 steps a day:
01:00, 07:00, 13:00, 19:00), as a follow-up of the 3-day GFS "prévisions" page. The `trends`
source therefore reads both pages and joins them: GFS for D to D+3, then the trends up to
D+10, giving one continuous 10-day forecast (and valid "now", today and tomorrow values).

The time step and range are whatever Météociel publishes for the city: the parser reads every
row of the table, so fine models with an hourly table (ICON-EU, ICON-D2, AROME-1h…) give hourly
forecasts, and a table that changes step further out (e.g. 1 h then 3 h) is handled as is.

Sources that are not available for the chosen city are rejected during configuration with
an explicit message.

## Installation

Requirements: Home Assistant 2024.12 or newer, and [HACS](https://hacs.xyz/) installed.
The integration icon (shipped in `custom_components/meteociel/brand/`) is displayed from
Home Assistant 2026.3 onwards; older versions simply show a placeholder.

### HACS (recommended)

One click (opens HACS on your own Home Assistant):

[![Open your Home Assistant instance and open this repository in HACS.](https://my.home-assistant.io/badges/hacs_repository.svg)](https://my.home-assistant.io/redirect/hacs_repository/?owner=SeByDocKy&repository=HA_meteociel&category=integration)

Or by hand:

1. In Home Assistant, open **HACS**.
2. Top-right menu **⋮** → **Custom repositories**.
3. Repository: `https://github.com/SeByDocKy/HA_meteociel` — Type: **Integration** → **Add**.
4. Search for **Météociel** in HACS, open it and click **Download**.
5. **Restart Home Assistant** (Settings → System → Restart).

Updates are then offered by HACS like any other integration.

### Manual

1. Download this repository (Code → Download ZIP) or the latest release.
2. Copy the `custom_components/meteociel` folder into your Home Assistant
   `config/custom_components/` directory (create `custom_components` if it does not exist).
3. Restart Home Assistant.

## Configuration

[![Open your Home Assistant instance and start setting up Météociel.](https://my.home-assistant.io/badges/config_flow_start.svg)](https://my.home-assistant.io/redirect/config_flow_start/?domain=meteociel)

Or **Settings → Devices & services → Add integration → Météociel**

1. **City**: enter a name (`Toulon`, `Toulouse (31000)`…) and/or the city id. The id is the
   number in the forecast URL, e.g. `https://www.meteociel.fr/previsions/10979/toulouse.htm`
   → `10979`.
2. **Sources**: tick the trends and/or the models you want, and choose the refresh interval.

## Entities

One device per city, with one `weather` entity per source, e.g.:

| Entity                                  | Description                    |
|-----------------------------------------|--------------------------------|
| `weather.meteociel_toulon_gfs`          | GFS forecast                   |
| `weather.meteociel_toulon_arome_1h`     | AROME hourly forecast          |
| `weather.meteociel_toulon_tendances_10_jours` | 10-day trends            |

And three sensors per source:

| Entity                                                        | Description                                   |
|---------------------------------------------------------------|-----------------------------------------------|
| `sensor.meteociel_toulon_gfs_coefficient_solaire`             | Factor of the current forecast row            |
| `sensor.meteociel_toulon_gfs_coefficient_solaire_aujourd_hui` | Daily factor for today                        |
| `sensor.meteociel_toulon_gfs_coefficient_solaire_demain`      | Daily factor for tomorrow                     |

Weather entity extra attributes: `source`, `source_url`, `description` (Météociel's own French wording, e.g.
"Ciel clair"), `forecast_start`, `forecast_end`.

Forecasts are retrieved with the standard action:

```yaml
action: weather.get_forecasts
target:
  entity_id: weather.meteociel_toulon_arome_1h
data:
  type: hourly   # or daily
response_variable: forecast
```

## Solar factor

Each forecast row gets a sunshine weight from its Météociel pictogram:

| Weather                               | Météociel label (French)          | Factor |
|---------------------------------------|-----------------------------------|--------|
| Clear sky / sunny                     | Ciel clair / ensoleillé           | 1.00   |
| Few clouds / hazy                     | Peu nuageux / voilé               | 0.80   |
| Mixed / sunny spells / variable       | Mitigé / éclaircies / variable    | 0.60   |
| Cloudy                                | Nuageux                           | 0.45   |
| Showers                               | Averses                           | 0.35   |
| Fog / mist                            | Brouillard / brume                | 0.30   |
| Overcast / very cloudy                | Couvert / très nuageux            | 0.25   |
| Rain                                  | Pluie                             | 0.20   |
| Heavy rain, snow                      | Pluie forte, neige                | 0.15   |
| Thunderstorm, hail                    | Orage, grêle                      | 0.10   |

Météociel publishes the labels in French only; they are kept in the table because the
integration matches them (they also appear as-is in the `description` attribute).

The scale lives in `SOLAR_FACTOR_RULES` (`conditions.py`) and is easy to tune.

- The **today** sensor also has a `daily` attribute: the factor of every day available
  (up to D+10 with the trends source), handy to anticipate a run of grey days.
- The **current** sensor exposes a `forecast` attribute (one entry per upcoming row with
  `datetime`, `description`, `solar_factor`), not stored by the recorder.
- The **today / tomorrow** sensors average the rows of the day, each weighted by
  `sin(sun elevation)` × the duration the row covers: night rows count for nothing, a cloudy
  noon weighs more than a cloudy early morning, and a 3-hour row weighs three times an hourly
  one when a model mixes steps. The `rows` attribute shows the detail. Hourly models give a
  much finer daily factor than the 6-hour trends.

### Solar factor in the forecasts

Every entry returned by `weather.get_forecasts` also carries a `solar_factor` key:

- `type: hourly` → the factor of each time step of the chosen model (1 h for AROME-1h,
  ICON…, 3 h for GFS, 6 h further out with the trends);
- `type: daily` → the daily factor (same sunshine-weighted mean as the today/tomorrow
  sensors), for every day of the forecast.

```yaml
action: weather.get_forecasts
target:
  entity_id: weather.meteociel_toulon_arome_1h
data:
  type: hourly
response_variable: fc
# fc["weather.meteociel_toulon_arome_1h"].forecast[0] ->
#   {datetime: ..., condition: partlycloudy, temperature: 12, ..., solar_factor: 0.8}
```

Template sensor exposing the hourly factors of a model as an attribute (e.g. for a chart or
an automation):

```yaml
template:
  - trigger:
      - trigger: time_pattern
        minutes: "/30"
    action:
      - action: weather.get_forecasts
        target:
          entity_id: weather.meteociel_toulon_arome_1h
        data:
          type: hourly
        response_variable: fc
    sensor:
      - name: "Solar factor AROME hourly"
        state: "{{ fc['weather.meteociel_toulon_arome_1h'].forecast[0].solar_factor }}"
        attributes:
          hourly: >
            {{ fc['weather.meteociel_toulon_arome_1h'].forecast
               | map(attribute='datetime') | list
               | zip(fc['weather.meteociel_toulon_arome_1h'].forecast
                     | map(attribute='solar_factor') | list) | list }}
```

Example: weight a clear-sky PV estimate (e.g. from Forecast.Solar or your own model):

```yaml
template:
  - sensor:
      - name: "PV forecast tomorrow (weighted)"
        unit_of_measurement: "kWh"
        state: >
          {{ (states('sensor.pv_clear_sky_tomorrow') | float(0)
              * states('sensor.meteociel_toulon_arome_coefficient_solaire_demain') | float(1))
             | round(2) }}
```

### Units

Temperature °C, wind km/h, pressure hPa, precipitation mm (accumulated over the row step).
Times shown by Météociel are local times and are interpreted in Home Assistant's time zone.

## Credits

- Forecast data © [Météociel](https://www.meteociel.fr/).
- Parsing approach inspired by the
  [meteociel_api](https://github.com/Meteo-API/meteociel_api) Python project
  (G. Hausknost, A. Royer); this integration is an independent asynchronous
  re-implementation and does not include its code.

## Development

```bash
pip install -r requirements_test.txt
python -m pytest
```

## License

MIT License

Copyright (c) 2026 e-2-nomy

See [LICENSE](LICENSE).
