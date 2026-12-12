"""Exercise the Ashby contract without fetching network data."""

import gzip
import json
import socket
from datetime import UTC, date, datetime
from http.client import HTTPResponse
from io import BytesIO
from pathlib import Path
from time import monotonic
from typing import Literal, cast

import pytest

from talent_scout import jobs
from talent_scout.jobs import AshbySource
from talent_scout.schemas import SearchQuery


def _post(job_id: str, **details: object) -> dict[str, object]:
    return {
        "isListed": True,
        "title": "Senior Data Analyst",
        "location": "Bengaluru",
        "address": {"postalAddress": {"addressCountry": "India"}},
        "workplaceType": "Hybrid",
        "isRemote": True,
        "publishedAt": "2026-12-09T09:00:00Z",
        "jobUrl": f"https://jobs.ashbyhq.com/ramp/{job_id}",
        "descriptionPlain": "Analyse operational data with SQL and PostgreSQL.",
        "descriptionHtml": "<script>this field must not be saved</script>",
        **details,
    }


def _payload(*postings: object) -> dict[str, object]:
    return {"apiVersion": "1", "jobs": list(postings)}


def _query(
    *,
    location: str = "Bangalore",
    mode: Literal["any", "remote", "hybrid", "onsite"] = "any",
    days: int = 30,
    target: int = 20,
    seniority: str = "",
) -> SearchQuery:
    return SearchQuery(
        titles=["Data Analyst"],
        location=location,
        work_mode=mode,
        seniority=seniority,
        days=days,
        target=target,
        as_of=date(2026, 12, 12),
    )


def test_filters_alias_dates_title_and_canonical_and_semantic_duplicates() -> None:
    def fetch(_board: str, _timeout: float) -> object:
        return _payload(
            _post("canonical", jobUrl="https://jobs.ashbyhq.com/Ramp/Canonical/?utm_source=example"),
            _post("canonical", publishedAt="2026-12-08T09:00:00Z"),
            _post("same-role", location="Bangalore", publishedAt="2026-12-01T09:00:00Z"),
            _post("different-title", title="Staff Data Analyst"),
            _post("unknown-date", publishedAt="not a date"),
            _post("future-date", publishedAt="2026-12-13T12:00:00Z"),
            _post("outdated", publishedAt="2026-10-31T12:00:00Z"),
            _post("other-city", location="Delhi"),
            _post("other-role", title="Data Analystics Lead"),
            _post("hidden", isListed=False),
            _post("unsafe", jobUrl="https://jobs.ashbyhq.com.evil.example/ramp/unsafe"),
            False,
        )

    source = AshbySource(("ramp",), fetch=fetch)
    result = source.search(_query())
    assert [posting.id for posting in result.postings] == [
        "ashby:ramp:canonical",
        "ashby:ramp:different-title",
    ]
    assert result.postings[0].url == "https://jobs.ashbyhq.com/ramp/canonical"
    assert [(issue.board, issue.code) for issue in result.issues] == [("ramp", "invalid_postings_skipped")]
    assert len(source.search(_query(seniority="senior", target=1)).postings) == 1
    assert source.search(_query(days=2)).postings == []
    narrow_sample = source.search(_query(target=1))
    assert narrow_sample.match_count == 2 and len(narrow_sample.postings) == 1


def test_filters_remote_scope_hybrid_and_secondary_location() -> None:
    def fetch(_board: str, _timeout: float) -> object:
        return _payload(
            _post("hybrid", location="Austin, TX", address={}),
            _post("remote-us", location="Remote (US)", address={}, workplaceType="Remote"),
            _post("remote-world", location="Remote - Worldwide", address={}, workplaceType="Remote"),
            _post("remote-unspecified", location="Remote", address={}, workplaceType="Remote"),
            _post("ambiguous-workplace", location="San Francisco", address={}, workplaceType=None),
            _post(
                "secondary",
                location="Toronto",
                address={"postalAddress": {"addressCountry": "Canada"}},
                secondaryLocations=[
                    {"location": "Dallas", "address": {"addressRegion": "TX", "addressCountry": "USA"}}
                ],
                workplaceType="OnSite",
            ),
        )

    source = AshbySource(("ramp",), fetch=fetch)
    assert [post.id for post in source.search(_query(location="Texas", mode="hybrid")).postings] == [
        "ashby:ramp:hybrid"
    ]
    assert [post.id for post in source.search(_query(location="US", mode="remote")).postings] == [
        "ashby:ramp:remote-us",
        "ashby:ramp:remote-world",
    ]
    assert [post.id for post in source.search(_query(location="India, remote")).postings] == [
        "ashby:ramp:remote-world"
    ]
    assert [post.id for post in source.search(_query(location="Austin TX", mode="remote")).postings] == [
        "ashby:ramp:remote-world"
    ]
    assert [
        post.id for post in source.search(_query(location="Dallas, United States", mode="onsite")).postings
    ] == ["ashby:ramp:secondary"]
    assert source.search(_query(location="Remote", mode="hybrid")).postings == []


def test_matches_whole_geographic_components_and_city_aliases() -> None:
    def fetch(_board: str, _timeout: float) -> object:
        return _payload(
            _post("nyc", location="New York, NY (HQ), USA", address={}),
            _post("upstate", location="Buffalo, New York, USA", address={}),
            _post("york", location="York, United Kingdom", address={}),
            _post("bay-area", location="San Francisco Bay Area, California", address={}),
            _post("austin", location="Austin, TX", address={}),
        )

    source = AshbySource(("ramp",), fetch=fetch)
    for location, job_id in (
        ("York", "york"),
        ("NYC", "nyc"),
        ("New York City, USA", "nyc"),
        ("San Francisco", "bay-area"),
        ("Austin TX", "austin"),
    ):
        assert [post.id for post in source.search(_query(location=location)).postings] == [
            f"ashby:ramp:{job_id}"
        ]


def _component(
    minimum: object = 95_000,
    maximum: object = 115_000,
    **details: object,
) -> dict[str, object]:
    return {
        "compensationType": "Salary",
        "currencyCode": "USD",
        "interval": "1 YEAR",
        "minValue": minimum,
        "maxValue": maximum,
        **details,
    }


def test_extracts_only_bounded_recurring_structure_for_salary() -> None:
    def fetch(_board: str, _timeout: float) -> object:
        return _payload(
            _post(
                "pay",
                compensation={
                    "compensationTiers": [
                        {
                            "components": [
                                _component(),
                                _component(),
                                _component(45, 55, interval="1 HOUR", currencyCode="CAD"),
                                _component(500, 1000, interval="NONE"),
                                _component(compensationType="EquityCashValue"),
                                _component(compensationType="Bonus"),
                                _component(float("inf"), float("inf")),
                                _component(True, 1000),
                                _component(99, 98),
                                _component(200_000_000, 250_000_000, currencyCode="KRW"),
                                _component(95_000, None),
                            ]
                        },
                    ],
                    "summaryComponents": [_component(50_000, 200_000)],
                },
            ),
            _post(
                "summary-only",
                title="Associate Data Analyst",
                compensation={"summaryComponents": [_component(100, 200, interval="1 WEEK")]},
            ),
            _post(
                "free-text-only",
                title="Staff Data Analyst",
                compensation={"scrapeableCompensationSalarySummary": "$80k–$100k"},
            ),
        )

    postings = AshbySource(("ramp",), fetch=fetch).search(_query()).postings
    observed = {
        posting.id: [
            (salary.currency, salary.period, salary.minimum, salary.maximum) for salary in posting.salaries
        ]
        for posting in postings
    }
    assert observed == {
        "ashby:ramp:pay": [("CAD", "hour", 45, 55), ("USD", "year", 95_000, 115_000)],
        "ashby:ramp:summary-only": [("USD", "week", 100, 200)],
        "ashby:ramp:free-text-only": [],
    }


def test_snapshot_round_trip_and_offline_fails_closed(tmp_path: Path) -> None:
    calls: list[str] = []

    def fetch(board: str, _timeout: float) -> object:
        calls.append(board)
        return _payload(_post("record", descriptionPlain="Use SQL. Contact test@example.invalid."))

    live = AshbySource(("ramp",), fetch=fetch, clock=lambda: datetime(2026, 12, 12, tzinfo=UTC))
    before = live.search(_query())
    path = tmp_path / "nested" / "ashby.json"
    live.stage(path)
    raw = path.read_text()
    assert "descriptionHtml" not in raw and "must not be saved" not in raw
    assert "test@example.invalid" not in raw and "[redacted]" in raw
    assert json.loads(raw)["provider"] == "ashby"

    offline = AshbySource(("ramp", "openai"), path, fetch=fetch)
    after = offline.search(_query())
    assert before.source == "ashby-live" and after.source == "ashby-snapshot"
    assert after.postings == before.postings
    assert after.boards == ["ramp"]
    assert [issue.code for issue in after.issues] == ["board_not_captured"]

    tampered = json.loads(raw)
    tampered["postings"][0]["url"] = "https://example.test/ramp/record"
    path.write_text(json.dumps(tampered))
    assert AshbySource(("ramp",), path, fetch=fetch).search(_query()).issues[0].code == "snapshot_invalid"
    bad_path = tmp_path / "missing.json"
    assert (
        AshbySource(("ramp",), bad_path, fetch=fetch).search(_query()).issues[0].code
        == "snapshot_unavailable"
    )
    assert calls == ["ramp"]


def test_rate_limits_timeouts_and_board_budget_are_run_cached() -> None:
    calls: list[str] = []

    def fetch(board: str, timeout: float) -> object:
        assert 0 < timeout <= 10.0
        calls.append(board)
        if board == "ramp":
            raise TimeoutError
        if board == "openai":
            raise jobs._BoardError("rate_limited")
        return _payload()

    rate_limited = AshbySource(("ramp", "openai", "notion"), fetch=fetch)
    assert [issue.code for issue in rate_limited.search(_query()).issues] == [
        "timeout",
        "rate_limited",
        "skipped_after_rate_limit",
    ]
    rate_limited.search(_query(location="India"))
    assert calls == ["ramp", "openai"]

    bounded = AshbySource(("ramp", "openai"), max_requests=1, fetch=fetch)
    assert [issue.code for issue in bounded.search(_query()).issues] == [
        "timeout",
        "request_budget_exhausted",
    ]
    assert calls == ["ramp", "openai", "ramp"]


def test_rejects_nonconfigured_board_and_nonpublic_dns(monkeypatch: pytest.MonkeyPatch) -> None:
    with pytest.raises(ValueError, match="unknown Ashby board"):
        AshbySource(("../hidden",))

    def resolver(host: str, port: int, **_kwargs: object) -> list[tuple[int, int, int, str, tuple[str, int]]]:
        assert host == "api.ashbyhq.com" and port == 443
        return [(socket.AF_INET, socket.SOCK_STREAM, socket.IPPROTO_TCP, "", ("127.0.0.1", 443))]

    monkeypatch.setattr(socket, "getaddrinfo", resolver)
    assert AshbySource(("ramp",)).search(_query()).issues[0].code == "unsafe_address"


def test_supports_over_200_unique_matches_and_samples_with_a_cap() -> None:
    def fetch(_board: str, _timeout: float) -> object:
        return _payload(*(_post(f"role-{idx}", title=f"Data Analyst – Team {idx}") for idx in range(240)))

    source = AshbySource(("ramp",), fetch=fetch)
    result = source.search(_query(target=220))
    assert result.match_count == 240 and len(result.postings) == 220
    assert source.search(_query(target=30)).match_count == 240


class _ResponseBuffer:
    def __init__(self, body: bytes) -> None:
        self.stream = BytesIO(
            b"HTTP/1.1 200 OK\r\nContent-Type: application/json\r\nContent-Encoding: gzip\r\n"
            + f"Content-Length: {len(body)}\r\n\r\n".encode()
            + body
        )

    def makefile(self, _mode: str) -> BytesIO:
        return self.stream

    def settimeout(self, timeout: float) -> None:
        assert timeout > 0


def test_decodes_gzip_and_caps_expansion(monkeypatch: pytest.MonkeyPatch) -> None:
    def read(data: bytes) -> object:
        connection = cast(socket.socket, _ResponseBuffer(gzip.compress(data)))
        with HTTPResponse(connection) as response:
            response.begin()
            return jobs._read_json(response, connection, monotonic() + 5)

    assert read(b'{"apiVersion":"1","jobs":[]}') == _payload()
    monkeypatch.setattr(jobs, "_MAX_BOARD_BYTES", 80)
    with pytest.raises(jobs._BoardError, match="response_too_large"):
        read(b" " * 4096)


def test_retains_masked_tier_labels_and_line_breaks_through_staging(tmp_path: Path) -> None:
    original = (
        "Summary\n"
        + ("Public information. " * 160)
        + "\nRequirements\nUse SQL. hello@example.test\n"
        + ("x" * 9000)
    )
    label = "SF & NYC"

    def fetch(_board: str, _timeout: float) -> object:
        return _payload(
            _post(
                "tiers",
                descriptionPlain=original,
                compensation={
                    "compensationTiers": [
                        {"title": label, "components": [_component()]},
                        {"title": "Texas", "components": [_component()]},
                        {
                            "title": "Canada - benefits@example.test",
                            "components": [_component(currencyCode="CAD")],
                        },
                        {"title": "OTE (Base + Bonus)", "components": [_component(100_000, 200_000)]},
                    ]
                },
            )
        )

    live = AshbySource(("ramp",), fetch=fetch)
    path = tmp_path / "captured.json"
    live.stage(path)
    record = AshbySource(("ramp",), path).search(_query()).postings[0]
    assert len(record.description) == 8000
    assert "\nRequirements\nUse SQL. [redacted]\n" in record.description
    assert "example.test" not in path.read_text()
    assert {(band.tier, band.currency) for band in record.salaries} == {
        (label, "USD"),
        ("Texas", "USD"),
        ("Canada - [redacted]", "CAD"),
    }


def test_only_ote_tiers_cannot_reenter_as_summary_salary() -> None:
    source = AshbySource(
        ("ramp",),
        fetch=lambda _board, _timeout: _payload(
            _post(
                "ote-only",
                compensation={
                    "compensationTiers": [{"title": "US On-Target Earnings", "components": [_component()]}],
                    "summaryComponents": [_component()],
                },
            )
        ),
    )
    assert source.search(_query()).postings[0].salaries == []
