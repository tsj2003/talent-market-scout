"""Choose a disclosed base-pay range applicable to the requested market."""

import re
from dataclasses import dataclass

from .geography import location_key, location_scope, place_components
from .schemas import AnnualBasePay, Period, Posting, Salary

_ANNUAL: dict[Period, int] = {"hour": 2080, "day": 260, "week": 52, "month": 12, "year": 1}
_US = "united states"
_STATE_NAMES = (
    "alabama|alaska|arizona|arkansas|california|colorado|connecticut|delaware|district of columbia|florida|"
    "georgia|hawaii|idaho|illinois|indiana|iowa|kansas|kentucky|louisiana|maine|maryland|massachusetts|"
    "michigan|minnesota|mississippi|missouri|montana|nebraska|nevada|new hampshire|new jersey|new mexico|"
    "new york|north carolina|north dakota|ohio|oklahoma|oregon|pennsylvania|rhode island|south carolina|"
    "south dakota|tennessee|texas|utah|vermont|virginia|washington|west virginia|wisconsin|wyoming"
).split("|")
_STATE_CODES = dict(
    zip(
        "AL AK AZ AR CA CO CT DE DC FL GA HI ID IL IN IA KS KY LA ME MD MA MI MN MS MO MT NE NV NH NJ NM "
        "NY NC ND OH OK OR PA RI SC SD TN TX UT VT VA WA WV WI WY".lower().split(),
        _STATE_NAMES,
        strict=True,
    )
)
_STATES = set(_STATE_NAMES)
_COUNTRIES = {
    _US,
    "canada",
    "united kingdom",
    "india",
    "australia",
    "france",
    "germany",
    "ireland",
    "netherlands",
    "spain",
    "mexico",
    "brazil",
    "japan",
    "singapore",
    "switzerland",
    "south korea",
    "new zealand",
}
_REGION_SUFFIXES = sorted(_STATES | _COUNTRIES, key=len, reverse=True)
# These commonly abbreviated metros can still be resolved on a source that omits the state.
_CITY_STATE = {
    "new york city": "new york",
    "san francisco": "california",
    "los angeles": "california",
    "seattle": "washington",
    "austin": "texas",
    "dallas": "texas",
    "boston": "massachusetts",
    "chicago": "illinois",
    "denver": "colorado",
    "washington dc": "district of columbia",
}
_BROAD = {"global", "worldwide", "anywhere", "anywhere in the world", "any", "all locations"}
_TIER_SEP = re.compile(r"\s+(?:and|or)\s+|[,/&()|]|\s*[:–—]\s*|\s+-\s+", re.I)
_OTHER_US = re.compile(r"\b(?:all other|elsewhere in (?:the )?)\b")


def _canonical(place: str) -> str:
    return _STATE_CODES.get(place, place.removesuffix(" state"))


@dataclass(frozen=True)
class _Market:
    cities: set[str]
    states: set[str]
    countries: set[str]
    nationwide: bool


def _market(location: str, posting: Posting) -> _Market:
    requested = {_canonical(place) for place in place_components(location)} - _BROAD
    # Address queries may omit commas, for example "Austin TX".
    for place in tuple(requested):
        for suffix in _REGION_SUFFIXES:
            if place.endswith(f" {suffix}") and place not in _STATES | _COUNTRIES:
                requested.remove(place)
                requested.update((place.removesuffix(f" {suffix}"), suffix))
                break
    cities = requested - _STATES - _COUNTRIES
    states = requested & _STATES
    countries = requested & _COUNTRIES
    source_countries: set[str] = set()
    for address in posting.location.split(";"):
        scope = {_canonical(place) for place in location_scope(address)}
        address_states = scope & _STATES
        address_countries = scope & _COUNTRIES
        if not address_countries and (address_states or scope & _CITY_STATE.keys()):
            address_countries = {_US}
        source_countries.update(address_countries)
        # Only inherit ancestors from the recruiting location that actually matched.
        if requested and requested <= scope | address_countries:
            if cities:
                states.update(address_states)
            countries.update(address_countries)
    if not countries or _US in countries:
        states.update(_CITY_STATE[city] for city in cities if city in _CITY_STATE)
        if states:
            countries.add(_US)
    return _Market(
        cities, states, countries, bool(countries) and source_countries == countries and len(countries) == 1
    )


def _tier_places(label: str) -> set[str]:
    cleaned = re.sub(
        r"\b(?:base (?:salary|pay)|salary range|metros?|(?<!united )states$)\b", "", label, flags=re.I
    )
    cleaned = re.sub(r"\b(?:US\s+)?tier\s+\d+\s*[-:–—]\s*", "", cleaned, flags=re.I)
    # Paired metro abbreviations on US boards describe the two cities.
    if re.search(r"\b(?:SF|NYC)\b", cleaned, re.I):
        cleaned = re.sub(r"\bNY\b", "NYC", cleaned, flags=re.I)
    parts = [_canonical(key) for part in _TIER_SEP.split(cleaned) if (key := location_key(part))]
    if len(parts) >= 2 and parts[0] not in _STATES | _COUNTRIES and parts[1] in _STATES:
        # "Portland, OR" describes one city. It does not set pay for the rest of Oregon.
        del parts[1]
    return set(parts)


def _tier_match(label: str, market: _Market) -> tuple[int, bool]:
    """Return specificity and whether a narrower tier could apply somewhere in the requested area."""
    key = location_key(label)
    if key in {"", "base pay", "base salary", "salary range"}:
        return 0, False
    if key == "nationwide":
        return (1 if market.nationwide else -1), False
    if re.search(r"\b(?:l\d+|staff|junior|senior|principal|level|zone|excluding|except|outside)\b", key):
        return -1, True
    if _OTHER_US.search(key) and (_US in key or "states" in key):
        return (2 if market.states and market.countries == {_US} else -1), False
    places = _tier_places(label)
    countries = places & _COUNTRIES
    if countries and market.countries.isdisjoint(countries):
        return -1, False
    named = places - countries
    if any(re.search(r"\btier\b", place) for place in named):
        return -1, True
    if not named:
        return (1 if countries & market.countries else -1), False
    if named & market.cities:
        return 4, False
    if named & market.states:
        return 3, False
    unknown = named - _STATES - _CITY_STATE.keys()
    city_states = {_CITY_STATE[city] for city in named & _CITY_STATE.keys()}
    narrower = not market.cities and (not market.states or bool(unknown) or bool(city_states & market.states))
    return -1, narrower


def comparable_base_pay(posting: Posting, currency: str, location: str) -> AnnualBasePay | None:
    """Return one unambiguous annual local range, or omit this posting from all pay statistics."""
    if not any(band.currency == currency for band in posting.salaries):
        return None
    market = _market(location, posting)
    if any(band.tier for band in posting.salaries) and (len(market.states) > 1 or len(market.countries) > 1):
        # Town names can refer to different recruiting markets on a multi-location post.
        return None
    candidates: list[tuple[int, Salary]] = []
    narrower = False
    for band in posting.salaries:
        rank, partial = _tier_match(band.tier, market)
        narrower = narrower or partial
        if rank >= 0:
            candidates.append((rank, band))
    if not candidates:
        return None
    best = max(rank for rank, _ in candidates)
    if narrower:
        return None
    # An "all other states" band needs identifiable exclusions on the same posting.
    if best == 2 and not any(
        _tier_places(band.tier) & (_STATES | _CITY_STATE.keys()) for band in posting.salaries
    ):
        return None
    selected = [band for rank, band in candidates if rank == best and band.currency == currency]
    ranges = {(band.minimum * _ANNUAL[band.period], band.maximum * _ANNUAL[band.period]) for band in selected}
    if len(ranges) != 1:
        return None
    minimum, maximum = ranges.pop()
    return AnnualBasePay(currency=currency, minimum=minimum, maximum=maximum, tier=selected[0].tier)
