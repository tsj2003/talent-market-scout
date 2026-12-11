"""Exercise the API using its real HTTP, SQLite and graph boundaries."""

import json
import sqlite3
from concurrent.futures import ThreadPoolExecutor
from threading import Thread
from time import monotonic, sleep
from typing import cast
from urllib.error import HTTPError
from urllib.request import Request, urlopen

import pytest

from talent_scout.server import ScoutServer
from talent_scout.service import Run, Service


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
    proposed = _settled(run_url)
    assert proposed.status == "awaiting_plan" and proposed.plan is not None
    approval_url = f"{run_url}/approve"
    approval: dict[str, object] = {"version": proposed.version}
    assert _call(approval_url, approval)[0] == 202
    completed = _settled(run_url)
    assert _call(approval_url, approval)[1]["version"] == completed.version
    assert _call(url, payload)[1]["version"] == completed.version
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


def test_review_edits_are_validated_revisioned_and_exported(app_url: str) -> None:
    _, initial = _call(f"{app_url}/api/runs", {"role": "Software Engineer", "location": "San Francisco"})
    url = f"{app_url}/api/runs/{initial['id']}"
    run = _settled(url)
    assert run.status == "awaiting_plan" and run.plan
    plan = run.plan.model_dump(mode="json")
    review = f"{url}/approve"
    invalid_edits: tuple[dict[str, object], ...] = (
        {"as_of": "2000-01-01"},
        {"unexpected": True},
        {"titles": []},
        {"target": 501},
        {"target": True},
        {"days": 0},
        {"location": "ﬃ" * 60},
    )
    for invalid in invalid_edits:
        assert _call(review, {"version": run.version, "plan": plan | invalid})[0] == 422
    assert _call(f"{url}/resume", {"version": run.version, "answers": {}})[0] == 409
    assert _call(review, {"version": run.version - 1})[0] == 409
    assert _settled(url) == run
    edited = plan | {"location": "Austin contact@example.test", "target": 4, "days": 7}
    command = {"plan": edited, "version": run.version}
    with ThreadPoolExecutor(max_workers=2) as pool:
        assert [status for status, _ in pool.map(lambda _: _call(review, command), range(2))] == [202, 202]
    assert _call(review, {"version": run.version})[0] == 409
    final = _settled(url)
    assert final.brief and final.brief.run_notes.approval
    notes = final.brief.run_notes
    assert notes.approval and notes.approval.action == "edit"
    assert notes.approval.proposed == run.plan
    assert notes.approval.approved.location == "Austin [redacted]"
    assert notes.attempts[0].query == notes.approval.approved
    assert notes.postings_analyzed == 4
    assert "contact@example.test" not in final.brief.model_dump_json()
    with urlopen(f"{url}/brief.md", timeout=4) as response:
        markdown = response.read().decode()
    assert "Search plan decision · edit" in markdown
    assert "Proposed ·" in markdown and "Approved ·" in markdown
    assert "contact@example.test" not in markdown


def test_recovery_of_accepted_review_and_completed_checkpoint(
    app_url: str, service: Service, monkeypatch: pytest.MonkeyPatch
) -> None:
    _, initial = _call(f"{app_url}/api/runs", {"role": "Software Engineer", "location": "San Francisco"})
    url = f"{app_url}/api/runs/{initial['id']}"
    paused = _settled(url)
    # Emulate process exit after the approval transaction, before the worker gets scheduled.
    with monkeypatch.context() as patch:
        patch.setattr(service._executor, "submit", lambda *args: None)
        assert _call(f"{url}/approve", {"version": paused.version})[0] == 202
    queued = service.read(paused.id)
    assert queued.status == "running"
    service.recover_interrupted_jobs()
    completed = _settled(url)
    assert completed.status == "completed" and completed.brief and completed.brief.run_notes.approval
    # Emulate exit between the durable graph checkpoint and the API status update.
    with sqlite3.connect(service.directory / "runs.sqlite3") as db:
        db.execute(
            "UPDATE runs SET payload=?,status='running' WHERE id=?", (queued.model_dump_json(), queued.id)
        )
    service.recover_interrupted_jobs()
    assert _settled(url) == completed


def test_recovery_recognizes_next_pause_after_preceding_review(app_url: str, service: Service) -> None:
    _, run = _call(f"{app_url}/api/runs", {"role": "Engineer", "location": "Texas"})
    url = f"{app_url}/api/runs/{run['id']}"
    clarify = _settled(url)
    version = clarify.version
    status, queued = _call(
        f"{url}/resume",
        {"version": version, "answers": {"role": "Software Engineer", "location": "San Francisco"}},
    )
    assert status == 202
    review = _settled(url)
    assert review.status == "awaiting_plan"
    with sqlite3.connect(service.directory / "runs.sqlite3") as db:
        db.execute("UPDATE runs SET payload=?,status='running' WHERE id=?", (json.dumps(queued), review.id))
    service.recover_interrupted_jobs()
    assert _settled(url) == review


def test_public_proxy_origin_validation(service: Service) -> None:
    origin = "https://scout.example.test"
    with ScoutServer(service, 0, public_origin=origin) as server:
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        url = f"http://127.0.0.1:{server.server_port}/api/runs"
        headers = {"Host": "scout.example.test", "Origin": origin}
        try:
            assert _call(url, {"role": "Engineer"}, headers)[0] == 202
            assert _call(url, {"role": "Engineer"}, headers | {"Origin": "https://bad.test"})[0] == 403
            assert _call(url, {"role": "Engineer"}, headers | {"Host": "unknown.test"})[0] == 403
            assert _call(url, {"role": "Engineer"}, headers | {"Sec-Fetch-Site": "cross-site"})[0] == 403
        finally:
            server.shutdown()
            thread.join(2)
