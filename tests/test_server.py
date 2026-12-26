"""What a server needs: a log without addresses, a check of all parts, a backup that comes back."""

from __future__ import annotations

import io
import logging
import os
import re
import sqlite3
import subprocess
import sys
import tarfile
from pathlib import Path
from typing import Any

import pytest

from frplatform import check as checking
from frplatform import cli
from frplatform.app import create_app
from frplatform.check import check
from frplatform.config import Config
from frplatform.daemon import DaemonDown
from tests.conftest import StandIn
from tests.test_mail import Box, authority, server  # noqa: F401 - fixtures
from tests.test_pages import send

DEPLOY = Path(__file__).parent.parent / "deploy"
sys.path.insert(0, str(DEPLOY))
import backup  # noqa: E402

KEY = "O_S27MCONQRVqBHmA8jWaBpd"


# --- the log ---


@pytest.mark.parametrize("line", [
    f"Client disconnected while serving /r/{KEY}",  # waitress
    f"Exception on /r/{KEY}/2/names [GET]",  # Flask
    f"see 'https://report.example.org/r/{KEY}?x=1'",
])
def test_no_address_in_the_log(line: str) -> None:
    out = io.StringIO()
    handler = logging.StreamHandler(out)
    handler.setFormatter(cli._NoAddresses("%(message)s"))
    log = logging.Logger("somebody")
    log.addHandler(handler)
    log.info(line)
    try:
        raise RuntimeError(line)
    except RuntimeError:
        log.exception("it broke")
    assert KEY not in out.getvalue() and out.getvalue().count("/r/…") >= 2


def test_a_crash_keeps_the_address_to_itself(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    out = io.StringIO()
    root = logging.Logger("root")
    monkeypatch.setattr(logging, "root", root)
    monkeypatch.setattr(sys, "stderr", out)
    cli._log_without_addresses()
    daemon = StandIn()
    app = create_app(Config(data_dir=tmp_path), daemon)
    for handler in root.handlers:
        app.logger.addHandler(handler)
    client = app.test_client()
    address = send(client).location

    def boom(_job: str) -> Any:
        raise RuntimeError("boom")

    monkeypatch.setattr(daemon, "report", boom)
    assert client.get(address).status_code == 500
    assert "boom" in out.getvalue() and address.split("/")[2] not in out.getvalue()


# --- the check ---


def test_everything_works(tmp_path: Path, server: tuple[Box, Any], capsys: pytest.CaptureFixture[str],  # noqa: F811
                          monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(os, "geteuid", lambda: 1000, raising=False)
    box, mail = server
    daemon = StandIn()
    monkeypatch.setattr(checking, "_site", lambda _: "seen")  # Has its own tests
    config = Config(url="https://report.example.org", data_dir=tmp_path / "new", email=mail)
    assert check(config, daemon, "me@example.org")
    assert [line.split()[0] for line in capsys.readouterr().out.splitlines()] == ["ok"] * 5
    assert daemon.deleted, "the sample must not stay"
    assert box.mails[0][0] == ["me@example.org"] and "code" not in str(box.mails[0][1]["Subject"])


def test_it_says_what_does_not_work(tmp_path: Path, server: tuple[Box, Any],  # noqa: F811
                                    capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(os, "geteuid", lambda: 1000, raising=False)
    config = Config(url="https://report.example.org", data_dir=tmp_path, email=server[1])
    daemon = StandIn()
    daemon.status = "queued"  # The API runs and the worker does not
    assert not check(config, daemon, "nobody@example.org", seconds=0)
    said = capsys.readouterr().out
    assert "FAILED  report: none after" in said and "No such user" in said and daemon.deleted
    daemon.problem = DaemonDown("ConnectionRefusedError")
    assert not check(Config(data_dir=tmp_path), daemon, None)
    said = capsys.readouterr().out
    assert "ok      storage" in said and "Does fr-web run?" in said and "serves this computer alone" in said


def test_not_as_root(tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(os, "geteuid", lambda: 0, raising=False)
    assert not check(Config(data_dir=tmp_path / "new"), StandIn(), None)
    assert "not as root" in capsys.readouterr().out and not (tmp_path / "new").exists()


# --- the backup ---


@pytest.fixture()
def machine(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setattr(backup, "_give", lambda *_: None)
    reports = tmp_path / backup.DAEMON / "reports"
    reports.mkdir(parents=True)
    (tmp_path / backup.WEB).mkdir(parents=True)
    with sqlite3.connect(tmp_path / backup.DAEMON / "jobs.sqlite") as db:
        db.execute("CREATE TABLE jobs (job_id TEXT)")
        db.execute("INSERT INTO jobs VALUES ('job_1')")
    db.close()
    with sqlite3.connect(tmp_path / backup.WEB / "references.sqlite") as db:
        db.execute("CREATE TABLE reports (reference TEXT)")
    db.close()
    for name in ("job_1.json", "job_1.input.txt", "job_2.json"):
        (reports / name).write_text(name)
    for file in backup.SETTINGS:
        (tmp_path / file).parent.mkdir(parents=True)
        (tmp_path / file).write_text("token")
    (tmp_path / backup.WEB / "signin.sqlite").write_text("addresses")
    return tmp_path


def test_a_backup_comes_back(machine: Path) -> None:
    database = machine / backup.WEB / "references.sqlite"
    live = sqlite3.connect(database)
    live.execute("PRAGMA journal_mode = WAL")
    live.execute("INSERT INTO reports VALUES ('the newest')")
    live.commit()  # Now only in the -wal file, while the app runs
    assert b"the newest" not in database.read_bytes()
    archive = backup.make(machine, keep=7)
    live.close()
    assert archive.stat().st_mode & 0o777 == 0o600
    with tarfile.open(archive) as tar:
        names = " ".join(tar.getnames())
    assert "signin" not in names and "job_2" not in names  # Not of a job that the database knows

    (machine / backup.DAEMON / "reports" / "job_1.json").write_text("spoiled")
    kept = backup.restore(machine, archive)
    assert (machine / backup.DAEMON / "reports" / "job_1.json").read_text() == "job_1.json"
    with sqlite3.connect(database) as db:
        assert db.execute("SELECT reference FROM reports").fetchall() == [("the newest",)]
    db.close()
    assert len(kept) == 4 and any((old / "reports" / "job_1.json").exists()
                                  and (old / "reports" / "job_1.json").read_text() == "spoiled" for old in kept)


def test_old_backups_go(machine: Path) -> None:
    folder = machine / backup.FOLDER
    folder.mkdir(parents=True)
    for day in range(1, 5):
        (folder / f"2026-01-0{day}T032000Z.tar.gz").write_text("old")
    (folder / "mine.tar.gz").write_text("not ours")
    made = backup.make(machine, keep=2)
    assert backup.backups(machine) == [folder / "2026-01-04T032000Z.tar.gz", made]
    assert (folder / "mine.tar.gz").exists() and not list(folder.glob(".new-*"))


def test_nothing_is_touched_if_it_cannot_work(machine: Path, tmp_path: Path) -> None:
    bad = tmp_path / "bad.tar.gz"
    with tarfile.open(bad, "w:gz") as tar:
        for database in backup.DATABASES:
            entry = tarfile.TarInfo(str(database))
            entry.size = 2000
            tar.addfile(entry, io.BytesIO(b"x" * 2000))
    with pytest.raises((backup.BackupError, sqlite3.Error)):
        backup.restore(machine, bad)
    assert (machine / backup.DAEMON / "reports" / "job_1.json").exists()
    (machine / backup.WEB / "references.sqlite").unlink()
    with pytest.raises(backup.BackupError, match="missing"):
        backup.make(machine, keep=1)
    assert backup.backups(machine) == []


# --- the files for the server ---


def test_the_service_starts_what_there_is() -> None:
    text = (DEPLOY / "factualreport-web.service").read_text()
    assert "/bin/frplatform --config /etc/factualreport-web/config.toml\n" in text
    for wanted in ("User=factualreport-web", "ProtectSystem=strict", "NoNewPrivileges=true", "UMask=0077"):
        assert f"\n{wanted}\n" in text, wanted


def test_nginx_writes_no_address() -> None:
    text = (DEPLOY / "nginx.conf").read_text()
    assert text.count("\nserver {") == text.count("access_log off;") == text.count("error_log /dev/null") == 2


@pytest.mark.skipif(sys.platform == "win32", reason="bash")
def test_the_installer_keeps_what_is_yours() -> None:
    text = (DEPLOY / "install.sh").read_text()
    assert subprocess.run(["bash", "-n", str(DEPLOY / "install.sh")], check=False).returncode == 0  # noqa: S603, S607
    assert os.access(DEPLOY / "install.sh", os.X_OK)
    assert 'if [[ -f "$CONFIG_DST" ]]' in text and 'if [[ -e "$SITE_DST" ]]' in text
    assert not re.search(r"\brm\b|cp -f|ln -sf", text)
