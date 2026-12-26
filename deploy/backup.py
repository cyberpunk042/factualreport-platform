"""Back up and restore a FactualReport server: reports, names, texts, addresses and settings.

    python3 backup.py make [--keep 7]     # into /var/backups/factualreport
    python3 backup.py list
    python3 backup.py restore FILE        # with the services stopped

A backup holds everything that people wrote, and passwords. Only root can read it here. Encrypt it
before it goes elsewhere. Needs nothing but Python 3.11.
"""

from __future__ import annotations

import argparse
import os
import shutil
import sqlite3
import subprocess
import sys
import tarfile
import tempfile
from contextlib import closing
from datetime import UTC, datetime
from pathlib import Path

FOLDER = Path("var/backups/factualreport")
DAEMON, WEB = Path("var/lib/factualreport"), Path("var/lib/factualreport-web")
# The sign-in database stays out: it holds email addresses, and nothing that lasts
DATABASES = (WEB / "references.sqlite", DAEMON / "jobs.sqlite")
SETTINGS = (Path("etc/factualreport/config.toml"), Path("etc/factualreport-web/config.toml"))
OWNERS = {DAEMON: "factualreport", WEB: "factualreport-web"}
SERVICES = ("factualreport-web", "fr-web", "fr-platform")


class BackupError(RuntimeError):
    """Something that the person at the keyboard has to know."""


def make(root: Path, keep: int) -> Path:
    """One archive with a consistent copy, while everything runs."""
    folder = root / FOLDER
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    name = f"{datetime.now(UTC):%Y-%m-%dT%H%M%SZ}.tar.gz"
    with tempfile.TemporaryDirectory(dir=folder, prefix=".new-") as new:
        copy = Path(new) / "copy"
        for database in DATABASES:
            if not (root / database).exists():
                raise BackupError(f"{root / database} is missing")
            _copy_database(root / database, copy / database)
        _copy_reports(root / DAEMON / "reports", copy / DAEMON / "reports", copy / DAEMON / "jobs.sqlite")
        for file in SETTINGS:
            if (root / file).exists():
                (copy / file).parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(root / file, copy / file)
        archive = Path(new) / name
        with tarfile.open(archive, "w:gz") as tar:
            tar.add(copy, arcname=".")
        archive.chmod(0o600)
        with archive.open("rb") as written:
            os.fsync(written.fileno())
        archive.rename(folder / name)  # Only a complete one gets its name
    for old in backups(root)[:-keep]:
        old.unlink()
    return folder / name


def _copy_database(source: Path, target: Path) -> None:
    """With SQLite's own backup: a plain copy misses what is only in the -wal file."""
    target.parent.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(source, timeout=60)) as old, closing(sqlite3.connect(target)) as new:
        old.backup(new)
        new.execute("PRAGMA journal_mode = DELETE")
        if (said := new.execute("PRAGMA integrity_check").fetchone()[0]) != "ok":
            raise BackupError(f"{source} is damaged: {said}")


def _copy_reports(source: Path, target: Path, jobs: Path) -> None:
    """The files of the jobs in the copied database, and no others."""
    target.mkdir(parents=True)
    with closing(sqlite3.connect(jobs)) as db:
        known = {row[0] for row in db.execute("SELECT job_id FROM jobs")}
    for file in sorted(source.iterdir()) if source.exists() else ():
        if file.name.partition(".")[0] in known:
            try:
                shutil.copy2(file, target / file.name)
            except FileNotFoundError:
                pass  # Its writer deleted it just now


def backups(root: Path) -> list[Path]:
    """All complete ones, the oldest first."""
    return sorted((root / FOLDER).glob("*Z.tar.gz"))


def restore(root: Path, archive: Path) -> list[Path]:
    """Put a backup in place. What was there before is kept beside it: the answer says where."""
    if not archive.is_file():
        raise BackupError(f"There is no {archive}")
    stamp = f"before-restore-{datetime.now(UTC):%Y-%m-%dT%H%M%SZ}"
    kept = []
    (root / FOLDER).mkdir(mode=0o700, parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=root / FOLDER, prefix=".restore-") as new:
        with tarfile.open(archive) as tar:
            tar.extractall(new, filter="data")
        for database in DATABASES:  # Look before anything is moved
            with closing(sqlite3.connect(Path(new) / database)) as db:
                if db.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
                    raise BackupError(f"{database} in {archive} is damaged")
        for part in (DAEMON, WEB, *(s for s in SETTINGS if (Path(new) / s).exists())):
            place = root / part
            if place.exists():
                before = place.with_name(f"{place.name}.{stamp}")
                place.rename(before)
                kept.append(before)
            place.parent.mkdir(parents=True, exist_ok=True)
            shutil.move(Path(new) / part, place)
    for part, owner in OWNERS.items():
        for path in (root / part, *(root / part).rglob("*")):
            path.chmod(0o700 if path.is_dir() else 0o600)
            _give(path, owner, owner)
    for file, owner in zip(SETTINGS, OWNERS.values(), strict=True):
        if (root / file).exists():
            (root / file).chmod(0o640)
            _give(root / file, "root", owner)
    return kept


def _give(path: Path, user: str, group: str) -> None:
    if os.geteuid() == 0:
        shutil.chown(path, user, group)


def main() -> int:
    """The command line."""
    parser = argparse.ArgumentParser(description="Back up and restore a FactualReport server")
    parser.add_argument("--root", type=Path, default=Path("/"), help=argparse.SUPPRESS)  # For the tests
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("make", help="make a backup now").add_argument(
        "--keep", type=int, default=7, help="how many to keep (default 7)")
    commands.add_parser("list", help="which backups there are")
    commands.add_parser("restore", help="put one in place; the services must be stopped").add_argument(
        "file", type=Path)
    args = parser.parse_args()
    if args.root == Path("/") and os.geteuid() != 0:
        print("backup: this needs root", file=sys.stderr)
        return 1
    try:
        if args.command == "make":
            if args.keep < 1:
                raise BackupError("--keep must be at least 1")
            print(make(args.root, args.keep))
        elif args.command == "list":
            for file in backups(args.root):
                print(f"{file}  {file.stat().st_size // 1024 + 1} KB")
        else:
            if args.root == Path("/") and (running := [s for s in SERVICES if _runs(s)]):
                raise BackupError(f"Stop the services first: systemctl stop {' '.join(running)}")
            for old in restore(args.root, args.file):
                print(f"kept what was there: {old}")
            print("restored. Look at it, then delete what was kept: it holds what people wrote")
    except (BackupError, OSError, sqlite3.Error, tarfile.TarError) as e:
        print(f"backup: {e}", file=sys.stderr)
        return 1
    return 0


def _runs(service: str) -> bool:
    return subprocess.run(["systemctl", "is-active", "--quiet", service], check=False).returncode == 0  # noqa: S603, S607


if __name__ == "__main__":
    raise SystemExit(main())
