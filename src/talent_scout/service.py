"""Persist API run revisions and invoke the graph through a bounded local worker."""

import json
import logging
import os
import re
import sqlite3
from collections.abc import Callable, Iterator
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from datetime import date
from hashlib import sha256
from pathlib import Path
from time import sleep
from typing import Annotated, Literal
from uuid import uuid4

from langchain_core.runnables import RunnableConfig
from langgraph.store.sqlite import SqliteStore
from langgraph.types import Command, StateSnapshot
from pydantic import Field, field_validator

from .graph import build_graph
from .jobs import JobSource
from .model import ChatModel
from .privacy import mask_text
from .schemas import (
    Contract,
    HiringRequest,
    MarketBrief,
    PlanDecision,
    PlanEdits,
    Question,
    QuestionKey,
    SearchQuery,
    UserPreferences,
)
from .store import AdmissionStore, lock_run, open_checkpointer, read_preferences

_LOG = logging.getLogger(__name__)
_RUN_ID = re.compile(r"^[a-f0-9]{32}$")
_KEY = re.compile(r"^[A-Za-z0-9._-]{1,96}$")
_PROFILE_ID = re.compile(r"[A-Za-z0-9_-]{1,128}")
Status = Literal["running", "awaiting_input", "awaiting_plan", "completed", "failed"]


class RunError(Contract):
    code: str
    message: str


class Run(Contract):
    id: str
    version: int = Field(ge=1)
    status: Status = "running"
    request: HiringRequest
    questions: list[Question] = Field(default_factory=list)
    plan: SearchQuery | None = None
    brief: MarketBrief | None = None
    error: RunError | None = None


class Resume(Contract):
    answers: dict[QuestionKey, Annotated[str, Field(max_length=120)]] = Field(max_length=3)
    version: int = Field(strict=True, ge=1)


class Approval(Contract):
    version: int = Field(strict=True, ge=1)
    plan: SearchQuery | None = None

    @field_validator("plan")
    @classmethod
    def sanitize_plan(cls, plan: SearchQuery | None) -> SearchQuery | None:
        if plan is None:
            return None
        fields = PlanEdits.model_validate(plan.model_dump(exclude={"as_of"}))
        return SearchQuery.model_validate({**fields.model_dump(), "as_of": plan.as_of})


class ApiFailure(Exception):
    def __init__(self, status: int, code: str, message: str) -> None:
        super().__init__(message)
        self.status = status
        self.error = RunError(code=code, message=message)


def _fingerprint(text: str) -> str:
    return sha256(text.encode()).hexdigest()


def _namespace(profile_id: str) -> tuple[str, str]:
    if not _PROFILE_ID.fullmatch(profile_id):
        raise ApiFailure(400, "invalid_profile", "The reviewer profile identifier is invalid.")
    return ("reviewers", _fingerprint(profile_id))


def _event(event: str, run_id: str, code: str = "") -> None:
    _LOG.info(json.dumps({"event": event, "run_id": run_id, "code": code}))


class Service:
    def __init__(
        self,
        directory: Path,
        model: ChatModel,
        source: Callable[[], JobSource],
        *,
        today: Callable[[], date] = date.today,
        target: int = 30,
    ) -> None:
        self.directory = directory
        self.checkpoints = directory / "checkpoints.sqlite3"
        self._db = directory / "runs.sqlite3"
        self._model = model
        self._source = source
        self._today = today
        self._target = target
        directory.mkdir(mode=0o700, parents=True, exist_ok=True)
        with lock_run(self.checkpoints, "runtime-initialization"):
            fd = os.open(self._db, os.O_CREAT | os.O_WRONLY | os.O_NOFOLLOW, 0o600)
            os.close(fd)
            with self._connect() as connection:
                connection.execute("PRAGMA journal_mode=WAL")
                connection.execute("""
                    CREATE TABLE IF NOT EXISTS runs (
                        id TEXT PRIMARY KEY,
                        status TEXT NOT NULL,
                        payload TEXT NOT NULL,
                        idempotency_key TEXT UNIQUE,
                        request_hash TEXT NOT NULL,
                        resume_version INTEGER,
                        resume_hash TEXT
                    )
                """)
                connection.execute("""
                    CREATE TABLE IF NOT EXISTS decisions (
                        run_id TEXT NOT NULL,
                        version INTEGER NOT NULL,
                        kind TEXT NOT NULL,
                        signature TEXT NOT NULL,
                        command TEXT NOT NULL,
                        interrupt_id TEXT,
                        PRIMARY KEY (run_id, version)
                    )
                """)
            memory_connection = sqlite3.connect(
                self._db, timeout=10, isolation_level=None, check_same_thread=False
            )
            try:
                self._memory = SqliteStore(memory_connection)
                self._memory.setup()
            except BaseException:
                memory_connection.close()
                raise
        self._executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="talent-scout")

    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        connection = sqlite3.connect(self._db, timeout=10)
        try:
            with connection:
                yield connection
        finally:
            connection.close()

    def close(self) -> None:
        self._executor.shutdown(wait=True)
        self._memory.conn.close()

    def preferences(self, profile_id: str | None = None) -> UserPreferences:
        if profile_id is None:
            return UserPreferences()
        return read_preferences(self._memory, _namespace(profile_id))

    def read(self, run_id: str) -> Run:
        if not _RUN_ID.fullmatch(run_id):
            raise ApiFailure(404, "run_not_found", "The run does not exist.")
        with self._connect() as connection:
            row = connection.execute("SELECT payload FROM runs WHERE id = ?", (run_id,)).fetchone()
        if row is None:
            raise ApiFailure(404, "run_not_found", "The run does not exist.")
        return Run.model_validate_json(row[0])

    def start(self, request: HiringRequest, key: str | None, *, profile_id: str | None = None) -> Run:
        if key is not None and not _KEY.fullmatch(key):
            raise ApiFailure(400, "invalid_idempotency_key", "Use a short ASCII idempotency key.")
        clean = HiringRequest.model_validate(
            {
                **request.model_dump(),
                "role": mask_text(request.role),
                "location": mask_text(request.location),
                "seniority": mask_text(request.seniority),
            }
        )
        namespace = _namespace(profile_id) if profile_id is not None else None
        explicit_currency = "currency" in request.model_fields_set
        # An omitted currency means "inherit". Replaying a key must recover the
        # frozen run even if the profile's default changed after acceptance.
        exclude = {"currency"} if namespace and not explicit_currency else set()
        request_hash = _fingerprint(clean.model_dump_json(exclude=exclude))
        if namespace and key is not None:
            key = f"{namespace[1]}:{key}"
        with self._connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            if key is not None:
                previous = connection.execute(
                    "SELECT payload, request_hash FROM runs WHERE idempotency_key = ?",
                    (key,),
                ).fetchone()
                if previous is not None:
                    if previous[1] != request_hash:
                        raise ApiFailure(
                            409, "key_conflict", "This idempotency key belongs to another request."
                        )
                    return Run.model_validate_json(previous[0])
            active = connection.execute("SELECT count(*) FROM runs WHERE status = 'running'").fetchone()
            if active is not None and active[0] >= 8:
                raise ApiFailure(429, "queue_full", "Wait for a current investigation to finish.")
            if namespace:
                store = AdmissionStore(connection)
                if explicit_currency:
                    try:
                        store.put(
                            namespace, "preferences", UserPreferences(currency=clean.currency).model_dump()
                        )
                    except ValueError:
                        raise sqlite3.DatabaseError("Reviewer preferences could not be saved.") from None
                elif currency := read_preferences(store, namespace).currency:
                    clean = clean.model_copy(update={"currency": currency})
            run = Run(id=uuid4().hex, version=1, request=clean)
            connection.execute(
                "INSERT INTO runs (id,status,payload,idempotency_key,request_hash) VALUES (?,?,?,?,?)",
                (run.id, run.status, run.model_dump_json(), key, request_hash),
            )
        self._executor.submit(self._execute, run)
        _event("run_started", run.id)
        return run

    def resume(self, run_id: str, payload: Resume) -> Run:
        clean = Resume.model_validate(
            {
                "version": payload.version,
                "answers": {key: mask_text(value) for key, value in payload.answers.items()},
            }
        )
        return self._submit(run_id, clean)

    def approve(self, run_id: str, payload: Approval) -> Run:
        return self._submit(run_id, payload)

    @staticmethod
    def _command(run: Run, payload: Resume | Approval) -> dict[str, object]:
        if isinstance(payload, Resume):
            if run.status != "awaiting_input":
                raise ApiFailure(409, "stale_run", "Refresh the run to see the pending review.")
            if set(payload.answers) - {question.key for question in run.questions}:
                raise ApiFailure(422, "unexpected_answer", "Answer the questions shown for this run.")
            return {key: value for key, value in payload.answers.items()}
        if run.status != "awaiting_plan" or run.plan is None:
            raise ApiFailure(409, "stale_run", "Refresh the run to see the pending review.")
        decision = PlanDecision(action="approve")
        if payload.plan is not None:
            if payload.plan.as_of != run.plan.as_of:
                raise ApiFailure(422, "immutable_date", "Keep the reference date shown in the plan.")
            proposed = run.plan.model_dump(exclude={"as_of"})
            edits = {
                key: value
                for key, value in payload.plan.model_dump(exclude={"as_of"}).items()
                if proposed[key] != value
            }
            if edits:
                decision = PlanDecision(action="edit", edits=PlanEdits.model_validate(edits))
        return decision.model_dump(mode="json", exclude_none=True)

    def _submit(self, run_id: str, payload: Resume | Approval) -> Run:
        kind = "clarification" if isinstance(payload, Resume) else "plan_approval"
        signature = _fingerprint(json.dumps(payload.model_dump(mode="json"), sort_keys=True))
        with self._connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            row = connection.execute(
                "SELECT payload, resume_version, resume_hash FROM runs WHERE id = ?", (run_id,)
            ).fetchone()
            if row is None:
                raise ApiFailure(404, "run_not_found", "The run does not exist.")
            run = Run.model_validate_json(row[0])
            previous = connection.execute(
                "SELECT kind, signature FROM decisions WHERE run_id=? AND version=?",
                (run_id, payload.version),
            ).fetchone()
            if previous == (kind, signature):
                return run
            # Recognize retries accepted by the earlier single-interrupt service.
            if isinstance(payload, Resume) and row[1] == payload.version:
                if row[2] == _fingerprint(json.dumps(payload.answers, sort_keys=True)):
                    return run
            if run.version != payload.version:
                raise ApiFailure(409, "stale_run", "Refresh the run before submitting a review.")
            command = self._command(run, payload)
            active = connection.execute("SELECT count(*) FROM runs WHERE status = 'running'").fetchone()
            if active is not None and active[0] >= 8:
                raise ApiFailure(429, "queue_full", "Wait for a current investigation to finish.")
            queued = Run(id=run.id, version=run.version + 1, request=run.request)
            connection.execute(
                "INSERT INTO decisions (run_id,version,kind,signature,command) VALUES (?,?,?,?,?)",
                (run_id, payload.version, kind, signature, json.dumps(command)),
            )
            connection.execute(
                "UPDATE runs SET payload=?,status=? WHERE id=?",
                (queued.model_dump_json(), queued.status, run_id),
            )
        self._executor.submit(self._execute, queued)
        _event("run_resumed", run_id, kind)
        return queued

    @staticmethod
    def _result(run: Run, state: StateSnapshot) -> Run:
        request = HiringRequest.model_validate(state.values["request"])
        version = run.version + 1
        if state.interrupts:
            pause = state.interrupts[0].value
            if pause.get("kind") == "plan_approval":
                return Run(
                    id=run.id,
                    version=version,
                    request=request,
                    status="awaiting_plan",
                    plan=SearchQuery.model_validate(pause["plan"]),
                )
            return Run(
                id=run.id,
                version=version,
                request=request,
                status="awaiting_input",
                questions=[Question.model_validate(item) for item in pause["questions"]],
            )
        return Run(
            id=run.id,
            version=version,
            request=request,
            status="completed",
            brief=MarketBrief.model_validate(state.values["brief"]),
        )

    def _pending_command(self, run: Run, state: StateSnapshot) -> dict[str, object] | None:
        if not state.interrupts:
            return None
        interrupt_id = state.interrupts[0].id
        revision = (run.id, run.version - 1)
        with self._connect() as connection:
            # Persist the target interrupt before invoking. A restart can replay the decision
            # if that interrupt is still pending, or publish the next pause if it advanced.
            connection.execute(
                "UPDATE decisions SET interrupt_id=? WHERE run_id=? AND version=? AND interrupt_id IS NULL",
                (interrupt_id, *revision),
            )
            row = connection.execute(
                "SELECT command FROM decisions WHERE run_id=? AND version=? AND interrupt_id=?",
                (*revision, interrupt_id),
            ).fetchone()
        if row is None:
            return None
        command: dict[str, object] = json.loads(row[0])
        return command

    def _execute(self, run: Run) -> None:
        config: RunnableConfig = {"configurable": {"thread_id": run.id}, "recursion_limit": 120}
        with lock_run(self.checkpoints, run.id):
            current = self.read(run.id)
            if current.status != "running" or current.version != run.version:
                return
            try:
                with open_checkpointer(self.checkpoints) as checkpointer:
                    graph = build_graph(
                        self._model,
                        self._source(),
                        checkpointer,
                        store=self._memory,
                        today=self._today,
                        target=self._target,
                    )
                    state = graph.get_state(config)
                    if not state.values:
                        graph.invoke(
                            {"request": run.request.model_dump(mode="json")}, config, durability="sync"
                        )
                    elif (command := self._pending_command(run, state)) is not None:
                        graph.invoke(Command(resume=command), config, durability="sync")
                    elif state.next and not state.interrupts:
                        graph.invoke(None, config, durability="sync")
                    result = self._result(run, graph.get_state(config))
            except Exception as error:
                _event("run_failed", run.id, type(error).__name__)
                result = Run(
                    id=run.id,
                    version=run.version + 1,
                    status="failed",
                    request=run.request,
                    error=RunError(
                        code="run_failed",
                        message="The investigation could not finish. Start a new run to retry.",
                    ),
                )
            for delay in (0.0, 0.1, 0.5):
                sleep(delay)
                try:
                    with self._connect() as connection:
                        connection.execute(
                            "UPDATE runs SET status=?,payload=? WHERE id=?",
                            (result.status, result.model_dump_json(), run.id),
                        )
                except sqlite3.Error:
                    continue
                _event("run_updated", run.id, result.status)
                return
            _event("run_publish_failed", run.id, "sqlite_unavailable")

    def recover_interrupted_jobs(self) -> None:
        with self._connect() as connection:
            rows = connection.execute("SELECT payload FROM runs WHERE status = 'running'").fetchall()
        for (payload,) in rows:
            self._executor.submit(self._execute, Run.model_validate_json(payload))


@contextmanager
def claim_worker(directory: Path) -> Iterator[None]:
    """Hold exclusive worker ownership until listening has stopped."""
    import fcntl

    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    fd = os.open(directory / "worker.lock", os.O_CREAT | os.O_WRONLY | os.O_NOFOLLOW, 0o600)
    try:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as error:
            raise ValueError("A worker is already using this data directory.") from error
        yield
    finally:
        os.close(fd)
