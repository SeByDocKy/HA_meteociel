"""Parser tests (no network)."""
from datetime import datetime
from zoneinfo import ZoneInfo

import pytest

from custom_components.meteociel.api import (
    MeteocielParseError,
    parse_city_search,
    parse_forecast_page,
    source_url,
)
from custom_components.meteociel.conditions import map_condition, solar_factor

from .fixtures import LIST_PAGE, REDIRECT_PAGE, forecast_page

TZ = ZoneInfo("Europe/Paris")


def test_parse_trends_with_rowspan_and_month_rollover():
    page = forecast_page(
        [
            ("Ven 30", [("01:00", 6, "--", "Ciel clair"), ("07:00", 4, "--", "Mitigé"),
                        ("13:00", 9, "0.4 mm", "Pluie faible"), ("19:00", 7, "--", "Couvert")]),
            ("Sam 01", [("01:00", 5, "1,2 mm", "Averses de neige"), ("07:00", 3, "--", "Brouillard"),
                        ("13:00", 8, "--", "Orage"), ("19:00", 6, "--", "Peu nuageux")]),
        ]
    )
    now = datetime(2026, 1, 30, 10, 0, tzinfo=TZ)
    rows = parse_forecast_page(page, now, TZ)
    assert len(rows) == 8
    assert rows[0].time == datetime(2026, 1, 30, 1, 0, tzinfo=TZ)
    assert rows[4].time == datetime(2026, 1, 31, 1, 0, tzinfo=TZ) or rows[4].time.day == 1
    # "Sam 01" after Jan 30 must be Feb 1st
    assert rows[4].time.date().isoformat() == "2026-02-01"
    r = rows[2]
    assert (r.temperature, r.apparent_temperature, r.wind_bearing) == (9, 8, 206)
    assert (r.wind_speed, r.wind_gust, r.precipitation) == (10, 25, 0.4)
    assert (r.humidity, r.pressure, r.description) == (80, 1015, "Pluie faible")
    assert rows[0].precipitation == 0.0
    assert rows[4].precipitation == 1.2


def test_parse_hourly_midnight_rollover_without_date_cell():
    page = forecast_page([("Jeu 04", [("22:00", 5, "--", "Ciel clair"), ("23:00", 5, "--", "Ciel clair"),
                                       ("00:00", 4, "--", "Ciel clair"), ("01:00", 4, "--", "Ciel clair")])])
    rows = parse_forecast_page(page, datetime(2026, 12, 4, 21, tzinfo=TZ), TZ)
    assert rows[2].time == datetime(2026, 12, 5, 0, 0, tzinfo=TZ)


def test_parse_missing_table():
    with pytest.raises(MeteocielParseError):
        parse_forecast_page("<html><table><tr><td>x</td></tr></table></html>",
                            datetime(2026, 12, 4, tzinfo=TZ), TZ)


def test_city_search_redirect():
    res = parse_city_search(REDIRECT_PAGE)
    assert res.city.city_id == "10979" and res.city.slug == "toulouse.htm"


def test_city_search_list():
    res = parse_city_search(LIST_PAGE)
    assert res.city is None
    assert [c.name for c in res.candidates] == ["Saint-Martin (06000)", "Saint-Martin (65000)"]
    assert res.candidates[1].city_id == "23456"


def test_source_url():
    assert source_url("gfs", "1", "a.htm") == "https://www.meteociel.fr/previsions/1/a.htm"
    assert source_url("arome-1h", "1", "a.htm") == "https://www.meteociel.fr/previsions-arome-1h/1/a.htm"
    assert source_url("trends", "1", "a.htm") == "https://www.meteociel.fr/tendances/1/a.htm"


@pytest.mark.parametrize(
    ("desc", "day", "expected"),
    [
        ("Ciel clair", True, "sunny"),
        ("Ciel clair", False, "clear-night"),
        ("Mitigé", True, "partlycloudy"),
        ("Très nuageux", True, "cloudy"),
        ("Pluie forte", True, "pouring"),
        ("Averses de neige", True, "snowy-rainy"),
        ("Orage", True, "lightning"),
        ("Brouillard", True, "fog"),
    ],
)
def test_conditions(desc, day, expected):
    assert map_condition(desc, 0, day) == expected


def test_picto_icon_and_fallback():
    page = forecast_page([("Ven 04", [("10:00", 6, "--", "Peu nuageux"),
                                       ("11:00", 6, "--", "NOALT:nuageux")])])
    rows = parse_forecast_page(page, datetime(2026, 12, 4, 9, tzinfo=TZ), TZ)
    assert (rows[0].description, rows[0].icon) == ("Peu nuageux", "peu_nuageux")
    assert rows[1].description is None and rows[1].icon == "nuageux"
    assert solar_factor(rows[0].description, rows[0].icon) == 0.8
    # nuageux.gif is the "Couvert" pictogram
    assert solar_factor(rows[1].description, rows[1].icon) == 0.25


@pytest.mark.parametrize(
    ("desc", "expected"),
    [("Ciel clair", 1.0), ("Peu nuageux", 0.8), ("Mitigé", 0.6), ("Nuageux", 0.45),
     ("Couvert", 0.25), ("Très nuageux", 0.25), ("Averses", 0.35), ("Pluie faible", 0.2),
     ("Pluie forte", 0.15), ("Neige", 0.15), ("Orage", 0.1), ("Averses orageuses", 0.1)],
)
def test_solar_factor_scale(desc, expected):
    assert solar_factor(desc) == expected


def test_mixed_step_table():
    hours = [(f"{h:02d}:00", 10, "--", "Ciel clair") for h in range(9, 13)]
    hours += [("15:00", 10, "--", "Couvert"), ("18:00", 9, "--", "Couvert")]
    page = forecast_page([("Ven 04", hours)])
    rows = parse_forecast_page(page, datetime(2026, 12, 4, 8, tzinfo=TZ), TZ)
    steps = [(b.time - a.time).seconds // 3600 for a, b in zip(rows, rows[1:])]
    assert steps == [1, 1, 1, 3, 3]
