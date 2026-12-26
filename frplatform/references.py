"""Which reference opens which report, and the versions of it.

A report has two references. The writer's opens everything and allows a new version. The reader's
opens the report and how it was made. It is made from the writer's, and there is no way back.
The writer can close it and make another one.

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
    reader: str | None = None  # For the writer: the reader's reference. None: it is closed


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
            # How often the reader's reference was closed, and whether there is one now. No row: never, and yes
            db.execute("CREATE TABLE IF NOT EXISTS sharing (report TEXT PRIMARY KEY, closed INTEGER NOT NULL, "
                       "open INTEGER NOT NULL)")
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

    def revise(self, reference: str, job_id: str, names: str) -> bool:
        """A new version of a report. False: this reference is no writer's, or the report was deleted meanwhile."""
        with self._open() as db:
            if not _versions(db, _fingerprint(reference)):
                return False
            self._version(db, _fingerprint(reference), job_id, names)
            return True

    def share(self, reference: str, wanted: bool) -> None:
        """Close the reader's reference for good, or make a new one. For a writer's reference only.

        Doing the same twice changes nothing: a second click must not close the new one.
        """
        report = _fingerprint(reference)
        with self._open() as db:
            closed, is_open = _sharing(db, report)
            if not _versions(db, report) or is_open == wanted:
                return
            db.execute("DELETE FROM readers WHERE report = ?", (report,))
            db.execute("INSERT OR REPLACE INTO sharing VALUES (?, ?, ?)", (report, closed + (not wanted), wanted))

    def remove(self, reference: str, versions: int) -> bool:
        """Forget a report. False: it has more versions than the caller knows of, and nothing was done."""
        report = _fingerprint(reference)
        with self._open() as db:
            if len(_versions(db, report)) > versions:
                return False
            for table in ("versions", "readers", "sharing"):
                db.execute(f"DELETE FROM {table} WHERE report = ?", (report,))  # noqa: S608 - our own names
            return True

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
                closed, is_open = _sharing(db, key)
                if not is_open:
                    return Opened(True, versions)
                # A new one, or a report from before there were readers, is noted now
                reader = for_reading(reference, closed)
                db.execute("INSERT OR IGNORE INTO readers VALUES (?, ?)", (_fingerprint(reader), key))
                return Opened(True, versions, reader)
            row = db.execute("SELECT report FROM readers WHERE fingerprint = ?", (key,)).fetchone()
            return Opened(False, _versions(db, row[0])) if row else None


def for_reading(reference: str, closed: int = 0) -> str:
    """The reader's reference that belongs to a writer's, after earlier ones were closed so many times."""
    return base64.urlsafe_b64encode(hashlib.sha256(f"read{closed or ''}:{reference}".encode()).digest()[:18]).decode()


def _sharing(db: sqlite3.Connection, report: str) -> tuple[int, bool]:
    row = db.execute("SELECT closed, open FROM sharing WHERE report = ?", (report,)).fetchone()
    return (int(row[0]), bool(row[1])) if row else (0, True)


def _versions(db: sqlite3.Connection, report: str) -> list[Version]:
    rows = db.execute("SELECT number, job_id, created_at, names FROM versions WHERE report = ? ORDER BY number",
                      (report,))
    return [Version(*row) for row in rows]


def _fingerprint(reference: str) -> str:
    return hashlib.sha256(reference.encode()).hexdigest()
