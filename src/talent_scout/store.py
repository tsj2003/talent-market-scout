"""Access persistent LangGraph checkpoints and serialize writes per run."""

import fcntl
import os
import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from hashlib import sha256
from pathlib import Path

from langgraph.checkpoint.sqlite import SqliteSaver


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
