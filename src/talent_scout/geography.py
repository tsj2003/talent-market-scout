"""Normalize public geographic labels used for posting and compensation matching."""

import re
import unicodedata
from itertools import pairwise

_LOCATION_ALIASES = {
    "bangalore": "bengaluru",
    "bombay": "mumbai",
    "delhi ncr": "delhi",
    "new delhi": "delhi",
    "gurgaon": "gurugram",
    "sf": "san francisco",
    "nyc": "new york city",
    "san francisco bay area": "san francisco",
    "san fransisco": "san francisco",
    "tx": "texas",
    "ny": "new york",
    "ca": "california",
    "wa": "washington",
    "u s a": "united states",
    "usa": "united states",
    "us": "united states",
    "u s": "united states",
    "united states of america": "united states",
    "u k": "united kingdom",
    "uk": "united kingdom",
    "great britain": "united kingdom",
    "eu": "european union",
    "u a e": "united arab emirates",
    "uae": "united arab emirates",
}
_LOCATION_SEPARATOR = re.compile(r"[,()/|]|\s+[–—-]\s+")
LOCATION_MODE = re.compile(r"\b(?:remote|hybrid|on[ -]?site)\b", re.IGNORECASE)
_LOCATION_QUALIFIERS = {"hq", "headquarters", "office"}


def text_key(value: str) -> str:
    text = unicodedata.normalize("NFKD", value.casefold())
    return " ".join(re.findall(r"[^\W_]+", "".join(char for char in text if not unicodedata.combining(char))))


def replace_aliases(value: str, aliases: dict[str, str]) -> str:
    pattern = r"\b(?:" + "|".join(re.escape(key) for key in sorted(aliases, key=len, reverse=True)) + r")\b"
    return re.sub(pattern, lambda match: aliases[match[0]], value)


def location_key(value: str) -> str:
    return replace_aliases(text_key(value), _LOCATION_ALIASES)


def place_components(value: str) -> tuple[str, ...]:
    return tuple(
        place
        for label in _LOCATION_SEPARATOR.split(LOCATION_MODE.sub("", value))
        if (place := location_key(label)) and place not in _LOCATION_QUALIFIERS
    )


def location_scope(label: str) -> set[str]:
    places = place_components(label)
    scope = set(places)
    # Ashby boards commonly use just “New York” as their leading city label.
    if places and places[0] == "new york":
        scope.add("new york city")
    if "new york city" in scope or "new york state" in scope:
        scope.add("new york")
    # Accept address queries without commas using complete adjacent components.
    scope.update(" ".join(pair) for pair in pairwise(places))
    scope.update(" ".join(triple) for triple in zip(places, places[1:], places[2:], strict=False))
    return scope
