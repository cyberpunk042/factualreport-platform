"""Which reference opens which report, and the versions of it.

A report has two references. The writer's opens everything and allows a new version. The reader's
opens the report and how it was made. It is made from the writer's, and there is no way back.
The writer can close it and make another one.

A report starts without a reader's reference. When the writer makes one, it opens the one version
that was shared, with names or with labels, and nothing that comes later. References from before
this was so still open every version. A form that a version does not have itself is a copy: a
second job on the same text.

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
from dataclasses import dataclass, field, replace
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
    reader: str | None = None  # For the writer: the reader's reference. None: there is none
    shared: tuple[int, str] | None = None  # Which version it opens, and its names. None: every version as it is
    copies: dict[tuple[int, str], str] = field(default_factory=dict)  # (version, names) -> job

    def job(self, version: Version, names: str) -> str | None:
        """The job that holds this version with names (keep) or with labels (separate)."""
        return version.job_id if version.names == names else self.copies.get((version.number, names))

    @property
    def jobs(self) -> list[str]:
        """Every job that works on this report."""
        return [*(v.job_id for v in self.versions), *self.copies.values()]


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
            # How often the reader's reference was closed, and whether there is one now.
            # No row: never, and yes. So it was before reports started without one
            db.execute("CREATE TABLE IF NOT EXISTS sharing (report TEXT PRIMARY KEY, closed INTEGER NOT NULL, "
                       "open INTEGER NOT NULL)")
            db.execute("CREATE TABLE IF NOT EXISTS shared (report TEXT PRIMARY KEY, number INTEGER NOT NULL, "
                       "names TEXT NOT NULL)")
            db.execute("CREATE TABLE IF NOT EXISTS copies (report TEXT, number INTEGER, names TEXT, "
                       "job_id TEXT NOT NULL, PRIMARY KEY (report, number, names))")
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
            db.execute("INSERT INTO sharing VALUES (?, 0, 0)", (_fingerprint(reference),))
        return reference

    def revise(self, reference: str, job_id: str, names: str) -> bool:
        """A new version of a report. False: this reference is no writer's, or the report was deleted meanwhile."""
        with self._open() as db:
            if not _versions(db, _fingerprint(reference)):
                return False
            self._version(db, _fingerprint(reference), job_id, names)
            return True

    def copy(self, reference: str, number: int, names: str, job_id: str, instead_of: str | None = None) -> str | None:
        """Note the job that makes a copy of a version. Returns the job that counts: a second click finds the first.

        ``instead_of`` is an earlier job that came to nothing.

        None: the report was deleted meanwhile.
        """
        report = _fingerprint(reference)
        with self._open() as db:
            if not any(v.number == number for v in _versions(db, report)):
                return None
            db.execute("DELETE FROM copies WHERE report = ? AND job_id = ?", (report, instead_of))
            db.execute("INSERT OR IGNORE INTO copies VALUES (?, ?, ?, ?)", (report, number, names, job_id))
            return _copies(db, report)[number, names]

    def share(self, reference: str, wanted: tuple[int, str] | None) -> None:
        """Close the reader's reference for good (None), or make one that opens a version in one form.

        For a writer's reference only. While there is one, no other is made: a second click must not
        change what the first one opens.
        """
        report = _fingerprint(reference)
        with self._open() as db:
            closed, is_open = _sharing(db, report)
            if not _versions(db, report) or is_open == (wanted is not None):
                return
            db.execute("DELETE FROM readers WHERE report = ?", (report,))
            db.execute("DELETE FROM shared WHERE report = ?", (report,))
            db.execute("INSERT OR REPLACE INTO sharing VALUES (?, ?, ?)",
                       (report, closed + (wanted is None), wanted is not None))
            if wanted:
                db.execute("INSERT INTO shared VALUES (?, ?, ?)", (report, *wanted))
                db.execute("INSERT INTO readers VALUES (?, ?)", (_fingerprint(for_reading(reference, closed)), report))

    def remove(self, reference: str, jobs: int) -> bool:
        """Forget a report. False: it has more jobs than the caller knows of, and nothing was done."""
        report = _fingerprint(reference)
        with self._open() as db:
            if len(_versions(db, report)) + len(_copies(db, report)) > jobs:
                return False
            for table in ("versions", "readers", "sharing", "shared", "copies"):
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
                copies = _copies(db, key)
                if not is_open:
                    return Opened(True, versions, copies=copies)
                # A new one, or a report from before there were readers, is noted now
                reader = for_reading(reference, closed)
                db.execute("INSERT OR IGNORE INTO readers VALUES (?, ?)", (_fingerprint(reader), key))
                return Opened(True, versions, reader, _shared(db, key), copies)
            row = db.execute("SELECT report FROM readers WHERE fingerprint = ?", (key,)).fetchone()
            if row is None:
                return None
            found = Opened(False, _versions(db, row[0]), shared=_shared(db, row[0]), copies=_copies(db, row[0]))
            if found.shared is None:
                return replace(found, copies={})
            number, names = found.shared
            version = next(v for v in found.versions if v.number == number)
            job_id = found.job(version, names)
            # Nothing else goes out of here. Without its copy there is nothing to show, and never the other form
            return Opened(False, [replace(version, job_id=job_id, names=names)]) if job_id else None


def for_reading(reference: str, closed: int = 0) -> str:
    """The reader's reference that belongs to a writer's, after earlier ones were closed so many times."""
    return base64.urlsafe_b64encode(hashlib.sha256(f"read{closed or ''}:{reference}".encode()).digest()[:18]).decode()


def _sharing(db: sqlite3.Connection, report: str) -> tuple[int, bool]:
    row = db.execute("SELECT closed, open FROM sharing WHERE report = ?", (report,)).fetchone()
    return (int(row[0]), bool(row[1])) if row else (0, True)


def _shared(db: sqlite3.Connection, report: str) -> tuple[int, str] | None:
    row = db.execute("SELECT number, names FROM shared WHERE report = ?", (report,)).fetchone()
    return (int(row[0]), str(row[1])) if row else None


def _copies(db: sqlite3.Connection, report: str) -> dict[tuple[int, str], str]:
    rows = db.execute("SELECT number, names, job_id FROM copies WHERE report = ?", (report,))
    return {(number, names): job_id for number, names, job_id in rows}


def _versions(db: sqlite3.Connection, report: str) -> list[Version]:
    rows = db.execute("SELECT number, job_id, created_at, names FROM versions WHERE report = ? ORDER BY number",
                      (report,))
    return [Version(*row) for row in rows]


def _fingerprint(reference: str) -> str:
    return hashlib.sha256(reference.encode()).hexdigest()
