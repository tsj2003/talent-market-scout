"""Exercise real cross-thread memory, transactional admission and existing SQLite data."""

import sqlite3
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
from pathlib import Path
from threading import Barrier

import pytest
from conftest import LocalTestModel, LocalTestSource
from langgraph.store.sqlite import SqliteStore

from talent_scout.schemas import HiringRequest
from talent_scout.service import ApiFailure, Approval, Run, Service

_ALICE = "a" * 64
_BOB = "b" * 64


def _request(currency: str | None = None) -> HiringRequest:
    fields = {"role": "Software Engineer", "location": "San Francisco"}
    if currency is not None:
        fields["currency"] = currency
    return HiringRequest.model_validate(fields)


def test_native_store_survives_restart_and_paused_run_keeps_currency(service: Service) -> None:
    selected = service.start(_request("cad"), None, profile_id=_ALICE)
    inherited = service.start(_request(), None, profile_id=_ALICE)
    assert selected.id != inherited.id
    assert inherited.request.currency == selected.request.currency == "CAD"
    service.start(_request("eur"), None, profile_id=_ALICE)
    assert service.preferences(_ALICE).currency == "EUR"
    service.close()

    # Read the same namespace with stock LangGraph, independent of the service.
    namespace = ("reviewers", sha256(_ALICE.encode()).hexdigest())
    with SqliteStore.from_conn_string(str(service.directory / "runs.sqlite3")) as store:
        item = store.get(namespace, "preferences")
        assert item and item.value == {"currency": "EUR"}

    restarted = Service(service.directory, LocalTestModel(), LocalTestSource)
    try:
        assert restarted.preferences(_ALICE).currency == "EUR"
        assert restarted.preferences(_BOB).currency is None
        assert restarted.start(_request(), None, profile_id=_ALICE).request.currency == "EUR"
        assert restarted.start(_request(), None, profile_id=_BOB).request.currency == "USD"
        paused = restarted.read(inherited.id)
        assert paused.status == "awaiting_plan" and paused.request.currency == "CAD"
        restarted.approve(inherited.id, Approval(version=paused.version))
    finally:
        restarted.close()
    completed = restarted.read(inherited.id)
    assert completed.brief and completed.brief.request.currency == "CAD"
    assert _ALICE not in completed.model_dump_json()


def test_profile_keys_freeze_retries_and_keep_anonymous_behavior(service: Service) -> None:
    first = service.start(_request("EUR"), "explicit", profile_id=_ALICE)
    second = service.start(_request(), "inherited", profile_id=_ALICE)
    service.start(_request("GBP"), "new-explicit", profile_id=_ALICE)
    assert service.start(_request("EUR"), "explicit", profile_id=_ALICE).id == first.id
    replay = service.start(_request(), "inherited", profile_id=_ALICE)
    assert replay.id == second.id and replay.request.currency == "EUR"
    assert service.preferences(_ALICE).currency == "GBP"

    independent = service.start(_request(), "inherited", profile_id=_BOB)
    anonymous = service.start(_request(), "inherited")
    assert len({anonymous.id, independent.id, second.id}) == 3
    assert independent.request.currency == anonymous.request.currency == "USD"
    assert service.preferences(_BOB).currency is None and service.preferences().currency is None
    # At USD, saving an explicit USD and inheriting USD have distinct effects.
    with pytest.raises(ApiFailure) as conflict:
        service.start(_request("USD"), "inherited", profile_id=_BOB)
    assert conflict.value.error.code == "key_conflict"
    assert service.preferences(_BOB).currency is None
    assert service.start(_request("USD"), "inherited").id == anonymous.id


def test_failed_run_insert_rolls_back_native_store_write(service: Service) -> None:
    service.start(_request("CAD"), "initial", profile_id=_ALICE)
    with sqlite3.connect(service.directory / "runs.sqlite3") as db:
        db.execute("""CREATE TRIGGER reject_run BEFORE INSERT ON runs BEGIN
                      SELECT RAISE(ABORT, 'synthetic write failure'); END""")
    with pytest.raises(sqlite3.IntegrityError):
        service.start(_request("EUR"), "retry", profile_id=_ALICE)
    assert service.preferences(_ALICE).currency == "CAD"
    with sqlite3.connect(service.directory / "runs.sqlite3") as db:
        assert db.execute("SELECT COUNT(*) FROM runs").fetchone() == (1,)
        db.execute("DROP TRIGGER reject_run")
    assert service.start(_request("EUR"), "retry", profile_id=_ALICE).request.currency == "EUR"
    assert service.preferences(_ALICE).currency == "EUR"


def test_concurrent_starts_inherit_in_sqlite_commit_order(service: Service) -> None:
    selections = ["EUR", None, None, "USD", "CAD", None]
    ready = Barrier(len(selections))

    def start(selection: str | None) -> tuple[str, str | None]:
        ready.wait(timeout=5)
        return service.start(_request(selection), None, profile_id=_ALICE).id, selection

    with ThreadPoolExecutor(max_workers=len(selections)) as pool:
        submitted = dict(pool.map(start, selections))
    with sqlite3.connect(service.directory / "runs.sqlite3") as db:
        ordered = db.execute("SELECT payload FROM runs ORDER BY rowid").fetchall()
    latest = "USD"
    assert len(ordered) == len(selections)
    for (payload,) in ordered:
        run = Run.model_validate_json(payload)
        latest = submitted[run.id] or latest
        assert run.request.currency == latest
    assert service.preferences(_ALICE).currency == latest


def test_existing_database_gains_store_and_replays_old_key(tmp_path: Path) -> None:
    request = _request()
    legacy = Run(id="c" * 32, version=2, status="awaiting_input", request=request)
    signature = sha256(request.model_dump_json().encode()).hexdigest()
    with sqlite3.connect(tmp_path / "runs.sqlite3") as db:
        db.execute("""CREATE TABLE runs (
                    id TEXT PRIMARY KEY, status TEXT NOT NULL, payload TEXT NOT NULL,
                    idempotency_key TEXT UNIQUE, request_hash TEXT NOT NULL,
                    resume_version INTEGER, resume_hash TEXT)""")
        db.execute(
            "INSERT INTO runs VALUES (?,?,?,?,?,NULL,NULL)",
            (legacy.id, legacy.status, legacy.model_dump_json(), "existing", signature),
        )
    migrated = Service(tmp_path, LocalTestModel(), LocalTestSource)
    try:
        assert migrated.start(_request(), "existing") == legacy
        assert migrated.preferences(_ALICE).currency is None
        fresh = migrated.start(_request("INR"), "existing", profile_id=_ALICE)
        assert fresh.id != legacy.id and migrated.preferences(_ALICE).currency == "INR"
        assert migrated.read(legacy.id).request.currency == "USD"
    finally:
        migrated.close()
