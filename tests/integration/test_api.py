"""Exercise the API using its real HTTP, SQLite and graph boundaries."""

import json
from concurrent.futures import ThreadPoolExecutor
from time import monotonic, sleep
from typing import cast
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from talent_scout.service import Run


def _call(
    url: str,
    payload: dict[str, object] | None = None,
    headers: dict[str, str] | None = None,
) -> tuple[int, dict[str, object]]:
    request = Request(
        url,
        data=json.dumps(payload).encode() if payload is not None else None,
        headers={"Content-Type": "application/json"} | (headers or {}),
    )
    try:
        with urlopen(request, timeout=4) as response:
            return response.status, cast(dict[str, object], json.load(response))
    except HTTPError as error:
        with error:
            assert error.headers["Content-Type"] == "application/json"
            return error.code, cast(dict[str, object], json.load(error))


def _settled(url: str) -> Run:
    deadline = monotonic() + 6
    while monotonic() < deadline:
        status, payload = _call(url)
        assert status == 200
        run = Run.model_validate(payload)
        if run.status != "running":
            return run
        sleep(0.02)
    raise AssertionError("run did not settle")


def test_inspect_conflict_and_mask_before_checkpoint(app_url: str) -> None:
    endpoint = f"{app_url}/api/runs"
    status, initial = _call(endpoint, {"role": "Engineer", "location": "Texas"})
    assert status == 202
    run_url = f"{endpoint}/{initial['id']}"
    paused = _settled(run_url)
    assert paused.status == "awaiting_input"
    assert {item.key for item in paused.questions} == {"role", "location"}
    assert _call(f"{run_url}/brief.json")[0] == 409
    url = f"{run_url}/resume"
    status, _ = _call(url, {"answers": {"role": "Software Engineer"}, "version": 1})
    assert status == 409
    payload = {
        "answers": {
            "role": "Software Engineer",
            "location": "Austin, TX",
        },
        "version": paused.version,
    }
    assert _call(url, payload)[0] == 202
    assert _call(url, payload)[0] == 202
    completed = _settled(run_url)
    assert completed.brief is not None
    assert completed.status == "completed"
    assert completed.brief.run_notes.clarifications[1].answer == "Austin, TX"
    assert completed.brief.request.location == "Austin, TX"
    assert _call(f"{run_url}/brief.json")[1] == completed.brief.model_dump(mode="json")

    status, started = _call(
        endpoint, {"role": "Software Engineer", "location": "San Francisco person@example.com"}
    )
    assert status == 202
    masked = _settled(f"{endpoint}/{started['id']}")
    assert "person@example.com" not in masked.model_dump_json()
    assert "[redacted]" in masked.request.location


def test_atomic_idempotency_and_origin(app_url: str) -> None:
    endpoint = f"{app_url}/api/runs"

    def start() -> tuple[int, dict[str, object]]:
        return _call(
            endpoint,
            {"role": "Software Engineer", "location": "San Francisco"},
            {"Idempotency-Key": "same-request-123"},
        )

    with ThreadPoolExecutor(max_workers=2) as pool:
        first = pool.submit(start)
        second = pool.submit(start)
        a, b = first.result(), second.result()
    assert a[0] == b[0] == 202
    assert a[1]["id"] == b[1]["id"]
    status, _ = _call(
        endpoint,
        {"role": "Data Analyst", "location": "Toronto"},
        {"Idempotency-Key": "same-request-123"},
    )
    assert status == 409
    assert _call(endpoint, {"role": []})[0] == 422
    assert _call(endpoint, {"role": "Data Analyst"}, {"Origin": "https://example.test"})[0] == 403
    assert _call(endpoint, {"role": "Data Analyst"}, {"Host": "example.test"})[0] == 403
    assert _call(f"{endpoint}/{'a' * 32}")[0] == 404


def test_normalized_overflow_stays_out_of_storage(app_url: str) -> None:
    endpoint = f"{app_url}/api/runs"
    status, payload = _call(endpoint, {"role": "ﬃ" * 60, "location": "San Francisco"})
    assert status == 422
    assert payload == {
        "error": {"code": "invalid_request", "message": "Check the request fields and try again."}
    }
