"""Minimal asynchronous client for the Météociel website.

Météociel has no official API: this module fetches the public HTML pages and
parses the forecast table. It is an independent asyncio re-implementation of
the approach used by the ``meteociel-api`` project
(https://github.com/Meteo-API/meteociel_api), without pandas/numpy/requests so
that it runs inside Home Assistant's event loop.

Nothing here imports Home Assistant, so the parser can be unit-tested alone.
"""

from __future__ import annotations

import asyncio
import html as html_lib
import re
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta, tzinfo
from typing import Any

import aiohttp
from bs4 import BeautifulSoup, Tag

from .const import BASE_URL, CITY_SEARCH_URL, SOURCES, USER_AGENT

REQUEST_TIMEOUT = aiohttp.ClientTimeout(total=20)

_HOUR_RE = re.compile(r"^\s*([0-2]?\d)\s*[:hH]\s*([0-5]\d)\s*$")
_NUMBER_RE = re.compile(r"-?\d+(?:[.,]\d+)?")
_BEARING_RE = re.compile(r"(\d+(?:[.,]\d+)?)\s*°")
_DAY_RE = re.compile(r"(\d{1,2})")
_REDIRECT_RE = re.compile(r"location\.href\s*=\s*['\"]/[^'\"/]+/(\d+)/([^'\"]+?\.htm)['\"]")
_CITY_LINK_RE = re.compile(r"^/previsions[^/]*/(\d+)/([^/]+?\.htm)$")


class MeteocielError(Exception):
    """Base error."""


class MeteocielConnectionError(MeteocielError):
    """The website could not be reached or answered with an error."""


class MeteocielCityNotFound(MeteocielError):
    """No city matched the search."""


class MeteocielParseError(MeteocielError):
    """The forecast table could not be found or parsed (model not available?)."""


@dataclass(slots=True, frozen=True)
class City:
    """A Météociel city."""

    city_id: str
    slug: str  # e.g. "toulouse.htm"
    name: str


@dataclass(slots=True)
class CitySearchResult:
    """Result of a city search: either one resolved city or several candidates."""

    city: City | None = None
    candidates: list[City] = field(default_factory=list)


@dataclass(slots=True)
class ForecastRow:
    """One row of a Météociel forecast table (local time, metric units)."""

    time: datetime
    temperature: float | None = None  # °C
    apparent_temperature: float | None = None  # °C
    wind_bearing: float | None = None  # °
    wind_speed: float | None = None  # km/h
    wind_gust: float | None = None  # km/h
    precipitation: float | None = None  # mm over the row step
    humidity: float | None = None  # %
    pressure: float | None = None  # hPa
    description: str | None = None  # e.g. "Ciel clair" (pictogram alt/title)
    icon: str | None = None  # pictogram file stem, e.g. "peu_nuageux"


# --------------------------------------------------------------------------- #
# Parsing helpers (pure functions)
# --------------------------------------------------------------------------- #


def _clean(text: str | None) -> str:
    if not text:
        return ""
    text = html_lib.unescape(text).replace("\xa0", " ")
    return re.sub(r"\s+", " ", text).strip()


def _number(text: str | None) -> float | None:
    if not text:
        return None
    match = _NUMBER_RE.search(text)
    if not match:
        return None
    return float(match.group(0).replace(",", "."))


def _precipitation(text: str | None) -> float | None:
    text = _clean(text)
    if not text or text.startswith("--") or text == "-":
        return 0.0
    return _number(text)


def _bearing(text: str | None) -> float | None:
    if not text:
        return None
    match = _BEARING_RE.search(text)
    if match:
        return float(match.group(1).replace(",", "."))
    return None


def _cell_value(cell: Tag) -> str:
    """Return the visible text of a cell, or the alt/title of its image."""
    text = _clean(cell.get_text(" ", strip=True))
    if text:
        return text
    img = cell.find("img")
    if isinstance(img, Tag):
        for attr in ("alt", "title"):
            if value := _clean(img.get(attr)):
                return value
        if value := img.get("onmouseover"):
            # Keep the readable part of a javascript tooltip.
            return _clean(re.sub(r"<[^>]+>", " ", str(value)))
    return ""


def _icon_stem(cell: Tag) -> str | None:
    """Return the pictogram file stem of a cell (".../picto/soleil.gif" -> "soleil")."""
    img = cell.find("img")
    if not isinstance(img, Tag) or not (src := str(img.get("src") or "")):
        return None
    stem = src.rsplit("/", 1)[-1].split("?", 1)[0].rsplit(".", 1)[0]
    return stem.lower() or None


def _resolve_day(day: int, reference: date) -> date:
    """Find the date (near ``reference``) whose day-of-month is ``day``."""
    for offset in range(-2, 32):
        candidate = reference + timedelta(days=offset)
        if candidate.day == day:
            return candidate
    return reference


def _find_forecast_table(soup: BeautifulSoup) -> Tag | None:
    for table in soup.find_all("table"):
        if (
            str(table.get("bordercolor", "")).lower() == "#a0a0b0"
            and str(table.get("border", "")) == "1"
        ):
            return table
    # Fallback: first table containing the expected headers.
    for table in soup.find_all("table"):
        head = _clean(table.get_text(" "))[:400].lower()
        if "heure" in head and "temp" in head and "pression" in head:
            return table
    return None


def parse_forecast_page(page: str, now: datetime, tz: tzinfo) -> list[ForecastRow]:
    """Parse a Météociel "prévisions" or "tendances" page.

    ``now`` is used to resolve "Mar 08"-like day labels into full dates; times
    in the table are local times and are interpreted in ``tz``.
    """
    soup = BeautifulSoup(page, "html.parser")
    table = _find_forecast_table(soup)
    if table is None:
        raise MeteocielParseError("forecast table not found")

    rows: list[ForecastRow] = []
    current_day: date | None = None
    reference = now.astimezone(tz).date()
    previous: datetime | None = None

    for tr in table.find_all("tr"):
        cells = tr.find_all("td", recursive=False)
        if len(cells) < 9:
            continue
        values = [_cell_value(cell) for cell in cells]

        if _HOUR_RE.match(values[0]):
            hour_values = values
            hour_cells = cells
        elif len(values) >= 10 and _HOUR_RE.match(values[1]):
            hour_cells = cells[1:]
            # First row of a day: the date cell spans the following rows.
            if day_match := _DAY_RE.search(values[0]):
                current_day = _resolve_day(int(day_match.group(1)), current_day or reference)
            hour_values = values[1:]
        else:
            continue  # header or unrelated row

        if len(hour_values) < 9:
            continue
        if current_day is None:
            current_day = reference

        hour_match = _HOUR_RE.match(hour_values[0])
        assert hour_match is not None
        row_time = datetime.combine(
            current_day,
            time(int(hour_match.group(1)) % 24, int(hour_match.group(2))),
            tzinfo=tz,
        )
        if previous is not None and row_time <= previous:
            # Midnight rollover without a new date cell.
            current_day += timedelta(days=1)
            row_time += timedelta(days=1)
        previous = row_time

        rows.append(
            ForecastRow(
                time=row_time,
                temperature=_number(hour_values[1]),
                apparent_temperature=_number(hour_values[2]),
                wind_bearing=_bearing(hour_values[3]),
                wind_speed=_number(hour_values[4]),
                wind_gust=_number(hour_values[5]),
                precipitation=_precipitation(hour_values[6]),
                humidity=_number(hour_values[7]),
                pressure=_number(hour_values[8]),
                description=(hour_values[9] or None) if len(hour_values) > 9 else None,
                icon=_icon_stem(hour_cells[9]) if len(hour_cells) > 9 else None,
            )
        )

    if not rows:
        raise MeteocielParseError("forecast table is empty")
    return rows


def parse_city_search(page: str) -> CitySearchResult:
    """Parse the answer of ``prevville.php``."""
    if match := _REDIRECT_RE.search(page):
        city_id, slug = match.groups()
        return CitySearchResult(
            city=City(city_id=city_id, slug=slug, name=slug.removesuffix(".htm"))
        )

    soup = BeautifulSoup(page, "html.parser")
    seen: set[str] = set()
    candidates: list[City] = []
    for link in soup.find_all("a", href=True):
        match = _CITY_LINK_RE.match(str(link["href"]))
        if not match or match.group(1) in seen:
            continue
        name = _clean(link.get_text(" "))
        name = name.replace("( ", "(").replace(" )", ")")
        if not name:
            continue
        seen.add(match.group(1))
        candidates.append(City(city_id=match.group(1), slug=match.group(2), name=name))
    return CitySearchResult(candidates=candidates)


def source_url(source: str, city_id: str, slug: str) -> str:
    """Build the page URL of a source (model or trends) for a city."""
    prefix = SOURCES[source][0]
    return f"{BASE_URL}/{prefix}/{city_id}/{slug}"


# --------------------------------------------------------------------------- #
# Client
# --------------------------------------------------------------------------- #


class MeteocielClient:
    """Asynchronous Météociel client."""

    def __init__(self, session: aiohttp.ClientSession) -> None:
        self._session = session

    async def _get(self, url: str, params: dict[str, Any] | None = None) -> str:
        try:
            async with self._session.get(
                url,
                params=params,
                timeout=REQUEST_TIMEOUT,
                headers={
                    "User-Agent": USER_AGENT,
                    "Cache-Control": "no-cache",
                    "Pragma": "no-cache",
                },
            ) as resp:
                if resp.status >= 400:
                    raise MeteocielConnectionError(f"HTTP {resp.status} for {url}")
                raw = await resp.read()
                charset = resp.charset or "iso-8859-1"
        except (aiohttp.ClientError, TimeoutError) as err:
            raise MeteocielConnectionError(str(err)) from err
        try:
            return raw.decode(charset, errors="replace")
        except LookupError:
            return raw.decode("iso-8859-1", errors="replace")

    async def search_city(self, name: str = "", city_id: str = "") -> CitySearchResult:
        """Search a city by name and/or Météociel id (the id wins)."""
        page = await self._get(
            CITY_SEARCH_URL,
            params={
                "action": "getville",
                "villeid": city_id,
                "ville": name,
                "envoyer": "OK",
            },
        )
        result = await asyncio.get_running_loop().run_in_executor(
            None, parse_city_search, page
        )
        if result.city is None and not result.candidates:
            raise MeteocielCityNotFound(name or city_id)
        if result.city is None and name:
            # Exact (case-insensitive) match among candidates.
            wanted = name.strip().lower()
            for candidate in result.candidates:
                if candidate.name.lower() == wanted:
                    result.city = candidate
                    break
        return result

    async def fetch_forecast(
        self, source: str, city_id: str, slug: str, tz: tzinfo, now: datetime
    ) -> list[ForecastRow]:
        """Fetch and parse the forecast of one source for a city."""
        page = await self._get(source_url(source, city_id, slug))
        return await asyncio.get_running_loop().run_in_executor(
            None, parse_forecast_page, page, now, tz
        )
