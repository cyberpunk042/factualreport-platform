"""Which reference belongs to which job.

The reference is the person's only key to their report, so it is long and random,
and only its fingerprint is kept: whoever reads this file can open no report with it.
"""

from __future__ import annotations

import hashlib
import secrets
import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path


class References:
    """A small SQLite file. One connection for each use, so any thread may call."""

    def __init__(self, data_dir: Path) -> None:
        data_dir.mkdir(parents=True, exist_ok=True, mode=0o700)
        self._file = data_dir / "references.sqlite"
        with self._open() as db:
            db.execute(
                "CREATE TABLE IF NOT EXISTS submissions "
                "(fingerprint TEXT PRIMARY KEY, job_id TEXT NOT NULL, created_at TEXT NOT NULL)"
            )

    @contextmanager
    def _open(self) -> Iterator[sqlite3.Connection]:
        db = sqlite3.connect(self._file, timeout=10)
        try:
            with db:
                yield db
        finally:
            db.close()

    def add(self, job_id: str) -> str:
        """A new reference to a job."""
        reference = secrets.token_urlsafe(18)
        with self._open() as db:
            db.execute(
                "INSERT INTO submissions VALUES (?, ?, ?)",
                (_fingerprint(reference), job_id, datetime.now(UTC).isoformat(timespec="seconds")),
            )
        return reference

    def job_id(self, reference: str) -> str | None:
        """The job behind a reference, or None."""
        with self._open() as db:
            row = db.execute(
                "SELECT job_id FROM submissions WHERE fingerprint = ?", (_fingerprint(reference),)
            ).fetchone()
        return str(row[0]) if row else None


def _fingerprint(reference: str) -> str:
    return hashlib.sha256(reference.encode()).hexdigest()
