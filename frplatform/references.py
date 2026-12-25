"""Which reference opens which report, and the versions of it.

A report has two references. The writer's opens everything and allows a new version. The reader's
opens the report and how it was made. It is made from the writer's, and there is no way back.

Both are long and random, and only their fingerprints are kept: whoever reads this file can open
no report with it.
"""

from __future__ import annotations

import base64
import hashlib
import secrets
import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path


@dataclass(frozen=True)
class Version:
    """One text that was handed in, and the job that worked on it."""

    number: int
    job_id: str
    created_at: str
    names: str | None  # keep or separate. None: from before this was noted


@dataclass(frozen=True)
class Opened:
    """What a reference opens."""

    writer: bool
    versions: list[Version]  # Never empty, oldest first


class References:
    """A small SQLite file. One connection for each use, so any thread may call."""

    def __init__(self, data_dir: Path) -> None:
        data_dir.mkdir(parents=True, exist_ok=True, mode=0o700)
        self._file = data_dir / "references.sqlite"
        with self._open() as db:
            db.execute(
                "CREATE TABLE IF NOT EXISTS versions (report TEXT, number INTEGER, job_id TEXT NOT NULL, "
                "created_at TEXT NOT NULL, names TEXT, PRIMARY KEY (report, number))"
            )
            db.execute("CREATE TABLE IF NOT EXISTS readers (fingerprint TEXT PRIMARY KEY, report TEXT NOT NULL)")
            if db.execute("SELECT 1 FROM sqlite_master WHERE name = 'submissions'").fetchone():
                # Before there were versions
                db.execute("INSERT INTO versions SELECT fingerprint, 1, job_id, created_at, NULL FROM submissions")
                db.execute("DROP TABLE submissions")

    @contextmanager
    def _open(self) -> Iterator[sqlite3.Connection]:
        db = sqlite3.connect(self._file, timeout=10, isolation_level=None)
        try:
            db.execute("BEGIN IMMEDIATE")  # Two new versions at once must not get the same number
            with db:
                yield db
        finally:
            db.close()

    def add(self, job_id: str, names: str) -> str:
        """A new report. Returns the writer's reference."""
        reference = secrets.token_urlsafe(18)
        with self._open() as db:
            self._version(db, _fingerprint(reference), job_id, names)
            db.execute("INSERT INTO readers VALUES (?, ?)",
                       (_fingerprint(for_reading(reference)), _fingerprint(reference)))
        return reference

    def revise(self, reference: str, job_id: str, names: str) -> None:
        """A new version of a report. The caller has checked that the reference is a writer's."""
        with self._open() as db:
            self._version(db, _fingerprint(reference), job_id, names)

    @staticmethod
    def _version(db: sqlite3.Connection, report: str, job_id: str, names: str) -> None:
        db.execute(
            "INSERT INTO versions SELECT ?, COALESCE(MAX(number), 0) + 1, ?, ?, ? FROM versions WHERE report = ?",
            (report, job_id, datetime.now(UTC).isoformat(timespec="seconds"), names, report),
        )

    def open(self, reference: str) -> Opened | None:
        """What this reference opens, or None."""
        key = _fingerprint(reference)
        with self._open() as db:
            versions = _versions(db, key)
            if versions:
                # A report from before there were readers gets its second reference now
                db.execute("INSERT OR IGNORE INTO readers VALUES (?, ?)", (_fingerprint(for_reading(reference)), key))
                return Opened(True, versions)
            row = db.execute("SELECT report FROM readers WHERE fingerprint = ?", (key,)).fetchone()
            return Opened(False, _versions(db, row[0])) if row else None


def for_reading(reference: str) -> str:
    """The reader's reference that belongs to a writer's."""
    return base64.urlsafe_b64encode(hashlib.sha256(f"read:{reference}".encode()).digest()[:18]).decode()


def _versions(db: sqlite3.Connection, report: str) -> list[Version]:
    rows = db.execute("SELECT number, job_id, created_at, names FROM versions WHERE report = ? ORDER BY number",
                      (report,))
    return [Version(*row) for row in rows]


def _fingerprint(reference: str) -> str:
    return hashlib.sha256(reference.encode()).hexdigest()
