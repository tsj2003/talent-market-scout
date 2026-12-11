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
from langgraph.types import Command
from pydantic import Field, ValidationError

from .graph import build_graph
from .jobs import JobSource
from .model import ChatModel
from .privacy import mask_text
from .schemas import Contract, HiringRequest, MarketBrief, Question, QuestionKey
from .store import lock_run, open_checkpointer

_LOG = logging.getLogger(__name__)
_RUN_ID = re.compile(r"^[a-f0-9]{32}$")
_KEY = re.compile(r"^[A-Za-z0-9._-]{1,96}$")
Status = Literal["running", "awaiting_input", "completed", "failed"]


class RunError(Contract):
    code: str
    message: str


class Run(Contract):
    id: str
    version: int = Field(ge=1)
    status: Status = "running"
    request: HiringRequest
    questions: list[Question] = Field(default_factory=list)
    brief: MarketBrief | None = None
    error: RunError | None = None


class Resume(Contract):
    answers: dict[QuestionKey, Annotated[str, Field(max_length=120)]] = Field(max_length=3)
    version: int = Field(strict=True, ge=1)


class ApiFailure(Exception):
    def __init__(self, status: int, code: str, message: str) -> None:
        super().__init__(message)
        self.status = status
        self.error = RunError(code=code, message=message)


def _fingerprint(text: str) -> str:
    return sha256(text.encode()).hexdigest()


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

    def read(self, run_id: str) -> Run:
        if not _RUN_ID.fullmatch(run_id):
            raise ApiFailure(404, "run_not_found", "The run does not exist.")
        with self._connect() as connection:
            row = connection.execute("SELECT payload FROM runs WHERE id = ?", (run_id,)).fetchone()
        if row is None:
            raise ApiFailure(404, "run_not_found", "The run does not exist.")
        return Run.model_validate_json(row[0])

    def start(self, request: HiringRequest, key: str | None) -> Run:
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
        request_hash = _fingerprint(clean.model_dump_json())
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
            run = Run(id=uuid4().hex, version=1, request=clean)
            connection.execute(
                "INSERT INTO runs (id,status,payload,idempotency_key,request_hash) VALUES (?,?,?,?,?)",
                (run.id, run.status, run.model_dump_json(), key, request_hash),
            )
        self._executor.submit(self._execute, run, None)
        _event("run_started", run.id)
        return run

    def resume(self, run_id: str, payload: Resume) -> Run:
        self.read(run_id)
        answers = Resume.model_validate(
            {
                "answers": {key: mask_text(value) for key, value in payload.answers.items()},
                "version": payload.version,
            }
        ).answers
        signature = _fingerprint(json.dumps(answers, sort_keys=True))
        with self._connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            row = connection.execute(
                "SELECT payload, resume_version, resume_hash FROM runs WHERE id = ?",
                (run_id,),
            ).fetchone()
            assert row is not None
            run = Run.model_validate_json(row[0])
            if row[1:3] == (payload.version, signature):
                return run
            if run.status != "awaiting_input" or run.version != payload.version:
                raise ApiFailure(409, "stale_run", "Refresh the run before answering.")
            if set(answers) - {question.key for question in run.questions}:
                raise ApiFailure(422, "unexpected_answer", "Answer the questions shown for this run.")
            active = connection.execute("SELECT count(*) FROM runs WHERE status = 'running'").fetchone()
            if active is not None and active[0] >= 8:
                raise ApiFailure(429, "queue_full", "Wait for a current investigation to finish.")
            queued = Run(id=run.id, version=run.version + 1, request=run.request)
            connection.execute(
                "UPDATE runs SET payload=?,status=?,resume_version=?,resume_hash=? WHERE id=?",
                (queued.model_dump_json(), queued.status, payload.version, signature, run.id),
            )
        self._executor.submit(self._execute, queued, answers)
        _event("run_resumed", run.id)
        return queued

    def _publish(self, run: Run) -> None:
        with self._connect() as connection:
            connection.execute(
                "UPDATE runs SET status=?, payload=? WHERE id=?", (run.status, run.model_dump_json(), run.id)
            )

    def _execute(self, run: Run, answers: dict[QuestionKey, str] | None) -> None:
        config: RunnableConfig = {"configurable": {"thread_id": run.id}, "recursion_limit": 120}
        try:
            with lock_run(self.checkpoints, run.id), open_checkpointer(self.checkpoints) as checkpointer:
                graph = build_graph(
                    self._model, self._source(), checkpointer, today=self._today, target=self._target
                )
                if answers is None:
                    graph.invoke({"request": run.request.model_dump(mode="json")}, config)
                else:
                    graph.invoke(Command(resume=answers), config)
                state = graph.get_state(config)
                values = state.values
                request = HiringRequest.model_validate(values["request"])
                if state.interrupts:
                    questions = [
                        Question.model_validate(item) for item in state.interrupts[0].value["questions"]
                    ]
                    result = Run(
                        id=run.id,
                        version=run.version + 1,
                        status="awaiting_input",
                        request=request,
                        questions=questions,
                    )
                else:
                    brief = MarketBrief.model_validate(values["brief"])
                    result = Run(
                        id=run.id, version=run.version + 1, status="completed", request=request, brief=brief
                    )
        except Exception as error:
            _event("run_failed", run.id, type(error).__name__)
            result = Run(
                id=run.id,
                version=run.version + 1,
                status="failed",
                request=run.request,
                error=RunError(
                    code="run_failed", message="The investigation could not finish. Start a new run to retry."
                ),
            )
        for delay in (0.0, 0.1, 0.5):
            sleep(delay)
            try:
                with lock_run(self.checkpoints, run.id):
                    self._publish(result)
            except sqlite3.Error:
                continue
            _event("run_updated", run.id, result.status)
            return
        _event("run_publish_failed", run.id, "sqlite_unavailable")

    def recover_interrupted_jobs(self) -> None:
        with self._connect() as connection:
            rows = connection.execute("SELECT payload FROM runs WHERE status = 'running'").fetchall()
        for (payload,) in rows:
            run = Run.model_validate_json(payload)
            config: RunnableConfig = {"configurable": {"thread_id": run.id}}
            try:
                with lock_run(self.checkpoints, run.id), open_checkpointer(self.checkpoints) as checkpointer:
                    if self.read(run.id).status != "running":
                        continue
                    graph = build_graph(
                        self._model, self._source(), checkpointer, today=self._today, target=self._target
                    )
                    state = graph.get_state(config)
                    if state.interrupts:
                        request = HiringRequest.model_validate(state.values["request"])
                        questions = [
                            Question.model_validate(item) for item in state.interrupts[0].value["questions"]
                        ]
                        result = Run(
                            id=run.id,
                            version=run.version + 1,
                            status="awaiting_input",
                            request=request,
                            questions=questions,
                        )
                    elif state.values and state.values.get("brief"):
                        brief = MarketBrief.model_validate(state.values["brief"])
                        result = Run(
                            id=run.id,
                            version=run.version + 1,
                            status="completed",
                            request=brief.request,
                            brief=brief,
                        )
                    else:
                        result = self._interrupted(run)
                    self._publish(result)
            except (OSError, sqlite3.Error, ValidationError, KeyError):
                self._publish(self._interrupted(run))

    @staticmethod
    def _interrupted(run: Run) -> Run:
        return Run(
            id=run.id,
            version=run.version + 1,
            request=run.request,
            status="failed",
            error=RunError(
                code="worker_stopped",
                message="The worker stopped before finishing. Start a new run to retry.",
            ),
        )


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
