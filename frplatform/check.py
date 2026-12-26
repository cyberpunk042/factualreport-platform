"""``frplatform --check``: is this server ready for people? For whoever runs it, before and after a change."""

from __future__ import annotations

import os
import smtplib
import sqlite3
import time
from collections.abc import Callable

from frplatform.config import Config
from frplatform.daemon import API, ENDED, Daemon, DaemonDown, DaemonError
from frplatform.mail import SmtpMailer

SAMPLE = "I waited at the front desk. Nobody came."
SECONDS = 120  # The first report waits for the language model to load


class Failed(Exception):
    """This part does not work, and why."""


def check(config: Config, daemon: Daemon, mail_to: str | None, seconds: float = SECONDS) -> bool:
    """Try every part as people would use it, and say what came of it."""
    parts: list[tuple[str, Callable[[], str]]] = [
        ("storage", lambda: _storage(config)),
        ("daemon", lambda: _daemon(daemon)),
        ("report", lambda: _report(daemon, seconds)),
        ("mail", lambda: _mail(config, mail_to)),
    ]
    good = True
    for name, part in parts:
        try:
            print(f"ok      {name}: {part()}", flush=True)
        except Failed as e:
            good = False
            print(f"FAILED  {name}: {e}", flush=True)
    return good


def _storage(config: Config) -> str:
    if hasattr(os, "geteuid") and os.geteuid() == 0:
        # Files that root makes here are files the service cannot open
        raise Failed("run this as the user of the service, not as root: sudo -u factualreport-web …")
    try:
        config.data_dir.mkdir(parents=True, exist_ok=True)
        probe = config.data_dir / ".check"
        probe.write_text("")
        probe.unlink()
        if (references := config.data_dir / "references.sqlite").exists():
            db = sqlite3.connect(references, timeout=10)
            try:
                if (said := db.execute("PRAGMA quick_check").fetchone()[0]) != "ok":
                    raise Failed(f"{references} is damaged: {said}")
            finally:
                db.close()
    except (OSError, sqlite3.Error) as e:
        raise Failed(str(e)) from None
    return str(config.data_dir)


def _daemon(daemon: Daemon) -> str:
    try:
        version, days = daemon.version(), daemon.deletes_after()
    except (DaemonDown, DaemonError, ValueError, KeyError) as e:
        raise Failed(f"no answer ({e}). Does fr-web run?") from None
    if version[0] != API[0] or version < API:
        raise Failed("it speaks version {}.{} of the API, and this app needs {}.{}".format(*version, *API))
    return f"reports are deleted after {days} days" if days else "reports stay until their writers delete them"


def _report(daemon: Daemon, seconds: float) -> str:
    started = time.monotonic()
    try:
        job = daemon.submit(SAMPLE, "inline")
        try:
            while (status := daemon.job(job)["status"]) not in ENDED:
                if time.monotonic() - started > seconds:
                    raise Failed(f"none after {seconds:.0f} seconds. Does fr-platform run, or is the queue long?")
                time.sleep(0.2)
        finally:
            daemon.delete(job)
    except (DaemonDown, DaemonError) as e:
        raise Failed(str(e)) from None
    if status != "done":
        raise Failed(f"the sample ended as “{status}”")
    return f"made one in {time.monotonic() - started:.1f} seconds, and deleted it"


def _mail(config: Config, to: str | None) -> str:
    if not config.email:
        raise Failed("there is no [auth.email] in the settings, so nobody can sign in")
    if not to:
        raise Failed("not tried. Add --mail-to with an address of your own")
    try:
        SmtpMailer(config.email, config.url).try_out(to)
    except (OSError, smtplib.SMTPException) as e:
        raise Failed(f"{type(e).__name__}: {e}") from None
    return f"{config.email.server} took a message to {to}. Look whether it arrived, and not under spam"
