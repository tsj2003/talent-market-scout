"""Read listed Ashby postings from an allowlisted endpoint or a local capture."""

import json
import math
import os
import re
import socket
import ssl
import tempfile
import unicodedata
import zlib
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from http.client import HTTPException, HTTPResponse, HTTPSConnection
from ipaddress import ip_address
from itertools import pairwise
from pathlib import Path
from time import monotonic
from typing import Literal, Protocol, cast
from urllib.parse import urlsplit

from pydantic import BaseModel, ConfigDict, ValidationError

from .privacy import mask_text
from .schemas import Posting, Salary, SearchQuery, SearchResult, SourceIssue

_API_HOST = "api.ashbyhq.com"
_JOB_HOST = "jobs.ashbyhq.com"
_MAX_BOARD_BYTES = 16 * 1024 * 1024
_MAX_SNAPSHOT_BYTES = 24 * 1024 * 1024
_MAX_BOARD_POSTINGS = 5000
_BOARD_LABELS = {
    "openai": "OpenAI",
    "ramp": "Ramp",
    "notion": "Notion",
    "perplexity": "Perplexity",
    "ashby": "Ashby",
    "cohere": "Cohere",
    "replit": "Replit",
    "posthog": "PostHog",
}
DEFAULT_BOARDS = tuple(_BOARD_LABELS)

_WORKPLACES: dict[str, Literal["remote", "hybrid", "onsite", "unknown"]] = {
    "remote": "remote",
    "hybrid": "hybrid",
    "onsite": "onsite",
}
_PERIODS: dict[str, Literal["hour", "day", "week", "month", "year"]] = {
    "1 HOUR": "hour",
    "1 DAY": "day",
    "1 WEEK": "week",
    "1 MONTH": "month",
    "1 YEAR": "year",
}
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
_SENIORITY_ALIASES = {
    "entry": "junior",
    "entry level": "junior",
    "jr": "junior",
    "sr": "senior",
    "mid level": "mid",
    "intermediate": "mid",
    "senior level": "senior",
}
_TITLE_ALIASES = {"jr": "junior", "sr": "senior", "swe": "software engineer"}
_GLOBAL_LOCATIONS = frozenset({"global", "worldwide", "anywhere", "anywhere in the world"})
_NO_LOCATION_FILTER = _GLOBAL_LOCATIONS | {"any", "all locations"}
_LOCATION_SEPARATOR = re.compile(r"[,()/|]|\s+[–—-]\s+")
_LOCATION_MODE = re.compile(r"\b(?:remote|hybrid|on[ -]?site)\b", re.IGNORECASE)
_LOCATION_QUALIFIERS = {"hq", "headquarters", "office"}
_EXPLICIT_LEVELS = frozenset(
    {
        "junior",
        "associate",
        "graduate",
        "intern",
        "senior",
        "staff",
        "principal",
        "lead",
        "director",
        "head",
        "vp",
    }
)


class JobSource(Protocol):
    def search(self, query: SearchQuery) -> SearchResult: ...


class _BoardError(RuntimeError):
    def __init__(self, code: str) -> None:
        self.code = code
        super().__init__(code)


@dataclass(frozen=True, slots=True)
class _Board:
    postings: tuple[Posting, ...] = ()
    issue: str = ""
    loaded: bool = False


class _Capture(BaseModel):
    model_config = ConfigDict(extra="forbid")

    version: Literal[1]
    provider: Literal["ashby"]
    captured_at: datetime
    boards: list[str]
    postings: list[Posting]
    issues: list[SourceIssue]


def _remaining(deadline: float) -> float:
    seconds = deadline - monotonic()
    if seconds <= 0:
        raise TimeoutError
    return seconds


class _AshbyConnection(HTTPSConnection):
    """Pin a validated DNS answer while preserving Ashby's TLS hostname."""

    def __init__(self, deadline: float) -> None:
        self.tls_context = ssl.create_default_context()
        super().__init__(_API_HOST, 443, timeout=_remaining(deadline), context=self.tls_context)
        self.deadline = deadline

    def connect(self) -> None:
        addresses = socket.getaddrinfo(_API_HOST, 443, type=socket.SOCK_STREAM)
        timed_out = False
        for family, socket_type, protocol, _, address in addresses:
            ip = ip_address(address[0])
            if not ip.is_global or ip.is_multicast or ip.is_reserved or ip.is_unspecified:
                raise _BoardError("unsafe_address")
            connection = socket.socket(family, socket_type, protocol)
            try:
                connection.settimeout(min(2.0, _remaining(self.deadline)))
                connection.connect(address)
                connection.settimeout(_remaining(self.deadline))
                self.sock = self.tls_context.wrap_socket(connection, server_hostname=_API_HOST)
                return
            except TimeoutError:
                connection.close()
                timed_out = True
            except OSError:
                connection.close()
        if timed_out:
            raise TimeoutError
        raise _BoardError("unavailable")


def _read_json(response: HTTPResponse, connection_socket: socket.socket, deadline: float) -> object:
    if response.headers.get_content_type() != "application/json":
        raise _BoardError("invalid_response")
    if response.length is not None and response.length > _MAX_BOARD_BYTES:
        raise _BoardError("response_too_large")
    expected_length = response.length
    body = bytearray()
    while len(body) <= _MAX_BOARD_BYTES:
        connection_socket.settimeout(_remaining(deadline))
        chunk = response.read1(min(128 * 1024, _MAX_BOARD_BYTES + 1 - len(body)))
        if not chunk:
            break
        body.extend(chunk)
    if len(body) > _MAX_BOARD_BYTES:
        raise _BoardError("response_too_large")
    if expected_length is not None and expected_length != len(body):
        raise _BoardError("invalid_response")
    encoding = response.getheader("Content-Encoding", "identity").lower()
    try:
        if encoding == "gzip":
            decoder = zlib.decompressobj(zlib.MAX_WBITS + 16)
            unpacked = decoder.decompress(body, _MAX_BOARD_BYTES + 1)
            if len(unpacked) > _MAX_BOARD_BYTES:
                raise _BoardError("response_too_large")
            if not decoder.eof or decoder.unused_data:
                raise _BoardError("invalid_response")
            return cast(object, json.loads(unpacked))
        if encoding == "identity":
            return cast(object, json.loads(body))
    except (ValueError, RecursionError, zlib.error):
        raise _BoardError("invalid_response") from None
    raise _BoardError("invalid_response")


def _fetch_board(board: str, timeout: float) -> object:
    if board not in _BOARD_LABELS:
        raise _BoardError("unknown_board")
    deadline = monotonic() + timeout
    connection = _AshbyConnection(deadline)
    try:
        connection.request(
            "GET",
            f"/posting-api/job-board/{board}?includeCompensation=true",
            headers={
                "Accept": "application/json",
                "Accept-Encoding": "gzip",
                "User-Agent": "TalentMarketScout/1.0",
            },
        )
        connection_socket = connection.sock
        if connection_socket is None:
            raise _BoardError("unavailable")
        connection_socket.settimeout(_remaining(deadline))
        with connection.getresponse() as response:
            if response.status == 429:
                raise _BoardError("rate_limited")
            if 300 <= response.status < 400:
                raise _BoardError("redirect_rejected")
            if response.status != 200:
                raise _BoardError(f"http_{response.status}")
            return _read_json(response, connection_socket, deadline)
    except TimeoutError:
        raise _BoardError("timeout") from None
    except (OSError, HTTPException):
        raise _BoardError("unavailable") from None
    finally:
        connection.close()


def _object(value: object) -> dict[str, object]:
    return cast(dict[str, object], value) if isinstance(value, dict) else {}


def _array(value: object) -> list[object]:
    return cast(list[object], value) if isinstance(value, list) else []


def _text(value: object, length: int) -> str:
    if not isinstance(value, str):
        return ""
    visible = "".join(char if char.isprintable() else " " for char in value[: length * 8])
    return mask_text(" ".join(visible.split()))[:length]


def _job_url(board: str, value: object) -> tuple[str, str] | None:
    if not isinstance(value, str) or len(value) > 2048 or not value.isprintable():
        return None
    try:
        parsed = urlsplit(value)
    except ValueError:
        return None
    if parsed.scheme != "https" or parsed.netloc.lower() != _JOB_HOST:
        return None
    parts = re.fullmatch(r"/([A-Za-z0-9-]+)/([A-Za-z0-9-]{1,128})/?", parsed.path)
    if parts is None or parts[1].lower() != board:
        return None
    job_id = parts[2].lower()
    return f"ashby:{board}:{job_id}", f"https://{_JOB_HOST}/{board}/{job_id}"


def _key(value: str) -> str:
    text = unicodedata.normalize("NFKD", value.casefold())
    return " ".join(re.findall(r"[^\W_]+", "".join(char for char in text if not unicodedata.combining(char))))


def _alias(value: str, aliases: dict[str, str]) -> str:
    pattern = r"\b(?:" + "|".join(re.escape(key) for key in sorted(aliases, key=len, reverse=True)) + r")\b"
    return re.sub(pattern, lambda match: aliases[match[0]], value)


def _location_key(value: str) -> str:
    return _alias(_key(value), _LOCATION_ALIASES)


def _place_components(value: str) -> tuple[str, ...]:
    return tuple(
        place
        for label in _LOCATION_SEPARATOR.split(_LOCATION_MODE.sub("", value))
        if (place := _location_key(label)) and place not in _LOCATION_QUALIFIERS
    )


def _location_scope(label: str) -> set[str]:
    places = _place_components(label)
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


def _published(value: object) -> date | None:
    if not isinstance(value, str) or len(value) > 48:
        return None
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError:
        return None
    return parsed.astimezone(UTC).date() if parsed.tzinfo else parsed.date()


def _location_parts(raw: dict[str, object]) -> str:
    address = _object(raw.get("address"))
    address = _object(address.get("postalAddress")) or address
    entries: list[str] = []
    for field in (
        _text(raw.get("location"), 100),
        _text(address.get("addressLocality"), 60),
        _text(address.get("addressRegion"), 60),
        _text(address.get("addressCountry"), 60),
    ):
        key = _location_key(field)
        seen = f" {_location_key(' '.join(entries))} "
        if key and f" {key} " not in seen:
            entries.append(field.replace(";", ","))
    return ", ".join(entries)


def _pay_component(raw: object) -> Salary | None:
    component = _object(raw)
    if component.get("compensationType") != "Salary":
        return None
    currency = component.get("currencyCode")
    interval = component.get("interval")
    minimum, maximum = component.get("minValue"), component.get("maxValue")
    if not isinstance(currency, str) or not re.fullmatch(r"[A-Z]{3}", currency):
        return None
    if not isinstance(interval, str) or interval not in _PERIODS:
        return None
    if (
        isinstance(minimum, bool)
        or isinstance(maximum, bool)
        or not isinstance(minimum, (int, float))
        or not isinstance(maximum, (int, float))
        or not 0 < minimum <= maximum <= 10**12
    ):
        return None
    try:
        return Salary(
            minimum=float(minimum), maximum=float(maximum), currency=currency, period=_PERIODS[interval]
        )
    except ValidationError:
        return None


def _salaries(raw: object) -> list[Salary]:
    compensation = _object(raw)
    tiers = _array(compensation.get("compensationTiers"))
    tier_components = [component for tier in tiers for component in _array(_object(tier).get("components"))]
    pay = [salary for component in tier_components if (salary := _pay_component(component)) is not None]
    if not pay:
        pay = [
            salary
            for component in _array(compensation.get("summaryComponents"))
            if (salary := _pay_component(component)) is not None
        ]
    unique = {(salary.currency, salary.period, salary.minimum, salary.maximum): salary for salary in pay}
    return [unique[details] for details in sorted(unique)[:30]]


def _posting(raw: dict[str, object], board: str) -> Posting | None:
    title = _text(raw.get("title"), 180)
    link = _job_url(board, raw.get("jobUrl"))
    if not title or link is None:
        return None
    locations = [_location_parts(raw)]
    locations.extend(_location_parts(_object(item)) for item in _array(raw.get("secondaryLocations"))[:12])
    location = "; ".join(dict.fromkeys(item for item in locations if item))[:400]
    workplace = _WORKPLACES.get(_key(_text(raw.get("workplaceType"), 20)), "unknown")
    return Posting(
        id=link[0],
        title=title,
        employer=_BOARD_LABELS[board],
        location=location or "Unspecified",
        workplace=workplace,
        published_at=_published(raw.get("publishedAt")),
        url=link[1],
        description=_text(raw.get("descriptionPlain"), 2200),
        salaries=_salaries(raw.get("compensation")),
        board=board,
    )


def _normalize(payload: object, board: str) -> _Board:
    data = _object(payload)
    entries = data.get("jobs")
    if data.get("apiVersion") != "1" or not isinstance(entries, list):
        raise _BoardError("invalid_response")
    if len(entries) > _MAX_BOARD_POSTINGS:
        raise _BoardError("response_too_large")
    postings: list[Posting] = []
    invalid = False
    for entry in _array(entries):
        record = _object(entry)
        if record.get("isListed") is False:
            continue
        try:
            posting = _posting(record, board) if record.get("isListed") is True else None
        except (ValidationError, OverflowError):
            posting = None
        if posting is None:
            invalid = True
        else:
            postings.append(posting)
    return _Board(tuple(postings), "invalid_postings_skipped" if invalid else "", loaded=True)


def _title_matches(posting: Posting, titles: tuple[str, ...], seniority: str) -> bool:
    title = _alias(_key(posting.title), _TITLE_ALIASES)
    if not any(f" {variant} " in f" {title} " for variant in titles):
        return False
    level = _SENIORITY_ALIASES.get(seniority, seniority)
    if not level:
        return True
    if level == "mid":
        return not (set(title.split()) & _EXPLICIT_LEVELS)
    if level == "junior":
        return bool(set(title.split()) & {"junior", "associate", "graduate"})
    return f" {level} " in f" {title} "


def _location_matches(posting: Posting, query: SearchQuery) -> bool:
    marker = _LOCATION_MODE.search(query.location)
    requested_mode = _key(marker[0]).replace(" ", "") if marker else ""
    if (query.work_mode != "any" and posting.workplace != query.work_mode) or (
        requested_mode and posting.workplace != requested_mode
    ):
        return False
    requested = set(_place_components(query.location))
    if not requested or requested <= _NO_LOCATION_FILTER:
        return True
    placings = (_location_scope(location) for location in posting.location.split(";"))
    return any(
        requested <= actual or (posting.workplace == "remote" and bool(actual & _GLOBAL_LOCATIONS))
        for actual in placings
    )


def _deduplicate(postings: list[Posting]) -> list[Posting]:
    by_url: set[str] = set()
    by_role: set[tuple[str, str, str, tuple[str, ...]]] = set()
    selected: list[Posting] = []
    ordered = sorted(
        postings,
        key=lambda posting: (
            -(posting.published_at or date.min).toordinal(),
            -len(posting.salaries),
            posting.url,
            posting.title,
            posting.location,
            posting.description,
        ),
    )
    for posting in ordered:
        locations = tuple(sorted({_location_key(location) for location in posting.location.split(";")}))
        role = (_key(posting.employer), _key(posting.title), posting.workplace, locations)
        if posting.url not in by_url and role not in by_role:
            selected.append(posting)
            by_url.add(posting.url)
            by_role.add(role)
    return selected


def _load_capture(path: Path) -> _Capture:
    try:
        with path.open("rb") as source:
            body = source.read(_MAX_SNAPSHOT_BYTES + 1)
    except OSError:
        raise _BoardError("snapshot_unavailable") from None
    if len(body) > _MAX_SNAPSHOT_BYTES:
        raise _BoardError("snapshot_invalid")
    try:
        capture = _Capture.model_validate_json(body, strict=True)
    except ValidationError:
        raise _BoardError("snapshot_invalid") from None
    if (
        capture.captured_at.utcoffset() is None
        or len(set(capture.boards)) != len(capture.boards)
        or any(board not in _BOARD_LABELS for board in capture.boards)
        or any(
            issue.board not in _BOARD_LABELS or not re.fullmatch(r"[a-z0-9_]+", issue.code)
            for issue in capture.issues
        )
        or any(
            posting.board not in capture.boards
            or posting.employer != _BOARD_LABELS[posting.board]
            or _job_url(posting.board, posting.url) != (posting.id, posting.url)
            for posting in capture.postings
        )
    ):
        raise _BoardError("snapshot_invalid")
    for posting in capture.postings:
        posting.title = _text(posting.title, 180)
        posting.location = _text(posting.location, 400)
        posting.description = _text(posting.description, 2200)
        if not posting.title or not posting.location:
            raise _BoardError("snapshot_invalid")
    return capture


def _save_capture(destination: Path, capture: _Capture) -> None:
    payload = capture.model_dump_json().encode("utf-8")
    if len(payload) > _MAX_SNAPSHOT_BYTES:
        raise _BoardError("snapshot_too_large")
    temporary: Path | None = None
    try:
        destination.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(dir=destination.parent, prefix=".ashby-", delete=False) as target:
            temporary = Path(target.name)
            target.write(payload)
            target.flush()
            os.fsync(target.fileno())
        os.replace(temporary, destination)
    except OSError:
        raise _BoardError("snapshot_write_failed") from None
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


class AshbySource:
    """Cache each board once in a run, including non-retryable source failures."""

    def __init__(
        self,
        boards: tuple[str, ...] = DEFAULT_BOARDS,
        snapshot: Path | None = None,
        *,
        timeout: float = 10.0,
        max_requests: int = len(DEFAULT_BOARDS),
        fetch: Callable[[str, float], object] = _fetch_board,
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        if not boards or any(board not in _BOARD_LABELS for board in boards):
            raise ValueError("unknown Ashby board")
        if len(set(boards)) != len(boards) or not 0 <= max_requests <= len(DEFAULT_BOARDS):
            raise ValueError("invalid Ashby request budget")
        if not math.isfinite(timeout) or not 0 < timeout <= 15:
            raise ValueError("invalid Ashby request timeout")
        self.boards = boards
        self.snapshot = snapshot
        self.timeout = timeout
        self.max_requests = max_requests
        self._fetch = fetch
        self._clock = clock
        self._result: SearchResult | None = None

    def _live(self) -> SearchResult:
        postings: list[Posting] = []
        issues: list[SourceIssue] = []
        retrieved: list[str] = []
        rate_limited = False
        deadline = monotonic() + 35.0
        for index, board in enumerate(self.boards):
            try:
                if rate_limited:
                    raise _BoardError("skipped_after_rate_limit")
                if index >= self.max_requests:
                    raise _BoardError("request_budget_exhausted")
                remaining = deadline - monotonic()
                if remaining <= 0:
                    raise _BoardError("time_budget_exhausted")
                result = _normalize(self._fetch(board, min(self.timeout, remaining)), board)
            except _BoardError as error:
                result = _Board(issue=error.code)
            except TimeoutError:
                result = _Board(issue="timeout")
            except (OSError, HTTPException):
                result = _Board(issue="unavailable")
            if result.loaded:
                retrieved.append(board)
                postings.extend(result.postings)
            if result.issue:
                issues.append(SourceIssue(board=board, code=result.issue))
                rate_limited = rate_limited or result.issue == "rate_limited"
        return SearchResult(source="ashby-live", postings=postings, boards=retrieved, issues=issues)

    def _offline(self, path: Path) -> SearchResult:
        try:
            capture = _load_capture(path)
        except _BoardError as error:
            return SearchResult(
                source="ashby-snapshot",
                postings=[],
                boards=[],
                issues=[SourceIssue(board=board, code=error.code) for board in self.boards],
            )
        boards = [board for board in self.boards if board in capture.boards]
        postings = [posting for posting in capture.postings if posting.board in boards]
        issues = [issue for issue in capture.issues if issue.board in self.boards]
        covered = set(boards) | {issue.board for issue in issues}
        issues.extend(
            SourceIssue(board=board, code="board_not_captured")
            for board in self.boards
            if board not in covered
        )
        return SearchResult(source="ashby-snapshot", postings=postings, boards=boards, issues=issues)

    def _all(self) -> SearchResult:
        if self._result is None:
            self._result = self._live() if self.snapshot is None else self._offline(self.snapshot)
        return self._result

    def search(self, query: SearchQuery) -> SearchResult:
        source = self._all()
        titles = tuple(variant for title in query.titles if (variant := _alias(_key(title), _TITLE_ALIASES)))
        seniority = _key(query.seniority)
        first_date = query.as_of - timedelta(days=min(query.days - 1, query.as_of.toordinal() - 1))
        matches = [
            posting
            for posting in source.postings
            if posting.published_at is not None
            and first_date <= posting.published_at <= query.as_of
            and _title_matches(posting, titles, seniority)
            and _location_matches(posting, query)
        ]
        unique = _deduplicate(matches)
        return SearchResult(
            source=source.source,
            postings=[posting.model_copy(deep=True) for posting in unique[: query.target]],
            boards=list(source.boards),
            issues=list(source.issues),
            match_count=len(unique),
        )

    def stage(self, destination: Path) -> SearchResult:
        """Persist normalized public fields, never the upstream response."""
        if self.snapshot is not None:
            raise ValueError("staging requires a live Ashby source")
        result = self._all()
        if not result.boards:
            raise _BoardError("no_boards_to_capture")
        _save_capture(
            destination,
            _Capture(
                version=1,
                provider="ashby",
                captured_at=self._clock(),
                boards=result.boards,
                postings=result.postings,
                issues=result.issues,
            ),
        )
        return result.model_copy(deep=True)
