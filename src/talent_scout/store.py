"""Persist LangGraph checkpoints and cross-thread preferences in SQLite."""

import fcntl
import os
import sqlite3
from collections.abc import Generator, Iterator
from contextlib import closing, contextmanager
from hashlib import sha256
from pathlib import Path

from langgraph.checkpoint.sqlite import SqliteSaver
from langgraph.store.base import BaseStore
from langgraph.store.sqlite import SqliteStore

from .schemas import UserPreferences


class AdmissionStore(SqliteStore):
    """Use LangGraph's native Store operations in the caller's run-admission transaction."""

    @contextmanager
    def _cursor(self, *, transaction: bool = True) -> Generator[sqlite3.Cursor, None, None]:
        # The pinned SqliteStore normally begins and commits a transaction per batch.
        # This short-lived instance shares a connection owned by one admission thread;
        # the outer transaction must commit or roll back both the preference and the run.
        if not self.conn.in_transaction:
            raise sqlite3.ProgrammingError("A run-admission transaction is required.")
        with closing(self.conn.cursor()) as cursor:
            yield cursor


def read_preferences(store: BaseStore, namespace: tuple[str, ...]) -> UserPreferences:
    try:
        item = store.get(namespace, "preferences")
        return UserPreferences.model_validate(item.value) if item is not None else UserPreferences()
    except ValueError:
        raise sqlite3.DatabaseError("Stored reviewer preferences could not be read.") from None


@contextmanager
def open_checkpointer(path: Path) -> Iterator[SqliteSaver]:
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    # SQLite inherits sidecar mode from the database file. Create it with private permissions.
    descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_NOFOLLOW, mode=0o600)
    os.close(descriptor)
    connection = sqlite3.connect(path, timeout=30, check_same_thread=False)
    try:
        yield SqliteSaver(connection)
    finally:
        connection.close()


@contextmanager
def lock_run(path: Path, thread_id: str) -> Iterator[None]:
    """Keep status checks and mutations on one thread atomic across workers."""
    lock_directory = path.parent / f".{path.name}.locks"
    lock_directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    digest = sha256(thread_id.encode("utf-8")).hexdigest()
    descriptor = os.open(lock_directory / digest, os.O_WRONLY | os.O_CREAT | os.O_NOFOLLOW, mode=0o600)
    try:
        fcntl.flock(descriptor, fcntl.LOCK_EX)
        yield
    finally:
        os.close(descriptor)
