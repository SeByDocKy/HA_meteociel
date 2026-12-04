"""Constants for the Météociel integration."""

from __future__ import annotations

from typing import Final

DOMAIN: Final = "meteociel"

BASE_URL: Final = "https://www.meteociel.fr"
CITY_SEARCH_URL: Final = f"{BASE_URL}/prevville.php"

CONF_CITY_ID: Final = "city_id"
CONF_CITY_NAME: Final = "city_name"
CONF_CITY_SLUG: Final = "city_slug"
CONF_SOURCES: Final = "sources"
CONF_SCAN_INTERVAL: Final = "scan_interval"

DEFAULT_SCAN_INTERVAL: Final = 30  # minutes
MIN_SCAN_INTERVAL: Final = 10
MAX_SCAN_INTERVAL: Final = 240

# Source key "trends" = Météociel "tendances" page (10 days, 6-hour step).
# Every other key is a model of the "prévisions" pages (about 3 days).
SOURCE_TRENDS: Final = "trends"

# key -> (url path prefix, human label, coverage)
SOURCES: Final[dict[str, tuple[str, str, str]]] = {
    SOURCE_TRENDS: ("tendances", "Tendances (10 jours)", "Global"),
    "gfs": ("previsions", "GFS", "Global, 25 km"),
    "wrf": ("previsions-wrf", "WRF", "Western Europe, 5 km"),
    "wrf-1h": ("previsions-wrf-1h", "WRF 1h", "Western Europe, 5 km, 1 h"),
    "arome": ("previsions-arome", "AROME", "France, 1 km"),
    "arome-1h": ("previsions-arome-1h", "AROME 1h", "France, 1 km, 1 h"),
    "arpege-1h": ("previsions-arpege-1h", "ARPEGE 1h", "Europe, 10 km, 1 h"),
    "iconeu": ("previsions-iconeu", "ICON-EU", "Europe, 7 km"),
    "icond2": ("previsions-icond2", "ICON-D2", "Central Europe, 2.2 km"),
}

DEFAULT_SOURCES: Final = ["gfs", SOURCE_TRENDS]

ATTRIBUTION: Final = "Données fournies par Météociel (www.meteociel.fr)"
USER_AGENT: Final = "HomeAssistant-Meteociel (+https://github.com/SeByDocKy/HA_meteociel)"

SENSOR_SOLAR_NOW: Final = "solar_factor"
SENSOR_SOLAR_TODAY: Final = "solar_factor_today"
SENSOR_SOLAR_TOMORROW: Final = "solar_factor_tomorrow"
SENSOR_LAST_UPDATE: Final = "last_update"
SENSOR_KEYS: Final = (
    SENSOR_SOLAR_NOW,
    SENSOR_SOLAR_TODAY,
    SENSOR_SOLAR_TOMORROW,
    SENSOR_LAST_UPDATE,
)
