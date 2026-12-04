"""Map Météociel French weather descriptions to Home Assistant conditions."""

from __future__ import annotations

import unicodedata

# Home Assistant condition strings (homeassistant.components.weather.ATTR_CONDITION_*)
CLEAR_NIGHT = "clear-night"
CLOUDY = "cloudy"
FOG = "fog"
HAIL = "hail"
LIGHTNING = "lightning"
LIGHTNING_RAINY = "lightning-rainy"
PARTLYCLOUDY = "partlycloudy"
POURING = "pouring"
RAINY = "rainy"
SNOWY = "snowy"
SNOWY_RAINY = "snowy-rainy"
SUNNY = "sunny"
WINDY = "windy"

# Severity used to pick the representative condition of a day.
SEVERITY = {
    SUNNY: 0,
    CLEAR_NIGHT: 0,
    PARTLYCLOUDY: 1,
    CLOUDY: 2,
    FOG: 3,
    WINDY: 3,
    RAINY: 4,
    POURING: 5,
    SNOWY_RAINY: 6,
    SNOWY: 6,
    HAIL: 7,
    LIGHTNING: 7,
    LIGHTNING_RAINY: 8,
}


def _normalize(text: str) -> str:
    text = unicodedata.normalize("NFKD", text.lower())
    return "".join(c for c in text if not unicodedata.combining(c))


def map_condition(
    description: str | None, precipitation: float | None, is_daytime: bool
) -> str | None:
    """Return the HA condition for a Météociel description."""
    if description:
        d = _normalize(description)
        if "orag" in d:
            return LIGHTNING_RAINY if ("pluie" in d or "averse" in d) else LIGHTNING
        if "grele" in d:
            return HAIL
        if "neige" in d or "flocon" in d:
            return SNOWY_RAINY if ("pluie" in d or "averse" in d) else SNOWY
        if "verglac" in d:
            return SNOWY_RAINY
        if "pluie" in d or "averse" in d or "bruine" in d:
            if "forte" in d or "fortes" in d or "intense" in d:
                return POURING
            return RAINY
        if "brouillard" in d or "brume" in d:
            return FOG
        if "couvert" in d or "tres nuageux" in d:
            return CLOUDY
        if (
            "nuage" in d
            or "mitige" in d
            or "eclaircie" in d
            or "voile" in d
            or "variable" in d
        ):
            return PARTLYCLOUDY
        if "clair" in d or "soleil" in d or "ensoleille" in d or "degage" in d:
            return SUNNY if is_daytime else CLEAR_NIGHT
        if "vent" in d:
            return WINDY

    if precipitation is not None and precipitation > 0:
        return RAINY
    return None


# --------------------------------------------------------------------------- #
# Solar factor: 1.0 = full sun ... 0.1 = storm / heavy overcast with rain.
# Rules are tested in order on the normalized Météociel label (first match
# wins), so the more specific wordings come first.
# --------------------------------------------------------------------------- #

SOLAR_FACTOR_RULES: list[tuple[tuple[str, ...], float]] = [
    (("orag",), 0.10),
    (("grele",), 0.10),
    (("neige", "flocon", "verglac"), 0.15),
    (("pluie forte", "fortes pluies", "pluie intense", "pluie modere"), 0.15),
    (("averse",), 0.35),  # showers usually come with sunny spells
    (("pluie", "bruine"), 0.20),
    (("brouillard", "brume"), 0.30),
    (("couvert", "tres nuageux"), 0.25),
    (("peu nuageux", "voile"), 0.80),
    (("mitige", "variable", "eclaircie"), 0.60),
    (("nuageux", "nuage"), 0.45),
    (("ciel clair", "clair", "soleil", "ensoleille", "degage"), 1.00),
]

# Pictogram file stems whose name differs from their meaning
# (e.g. "Couvert" is drawn with nuageux.gif).
ICON_ALIASES: dict[str, str] = {
    "soleil": "ciel clair",
    "nuageux": "couvert",
    "peu_nuageux": "peu nuageux",
    "mitige": "mitige",
}


def solar_factor(
    description: str | None, icon: str | None = None, precipitation: float | None = None
) -> float | None:
    """Return a 0.1..1.0 sunshine weight for a forecast row."""
    candidates: list[str] = []
    if description:
        candidates.append(_normalize(description))
    if icon:
        stem = icon.lower()
        candidates.append(ICON_ALIASES.get(stem, stem.replace("_", " ")))
    for text in candidates:
        for keywords, factor in SOLAR_FACTOR_RULES:
            if any(k in text for k in keywords):
                return factor
    if precipitation is not None and precipitation > 0:
        return 0.20
    return None
