"""``frplatform --check``: is this server ready for people? For whoever runs it, before and after a change."""

from __future__ import annotations

import http.client
import os
import shutil
import smtplib
import sqlite3
import subprocess
import time
from collections.abc import Callable
from urllib.parse import urlsplit

from frplatform.config import Config, Resend
from frplatform.daemon import API, ENDED, Daemon, DaemonDown, DaemonError
from frplatform.mail import ResendRefused, mailer_for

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
    if config.behind_proxy:
        parts.append(("site", lambda: _site(config)))
    if config.through:
        parts.append(("tunnel", _tunnel))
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
    if not config.email and not config.url:
        return "not needed. Without a login, the app serves this computer alone"
    if not config.email:
        raise Failed("there is no [auth.email] in the settings, so nobody can sign in")
    if not to:
        raise Failed("not tried. Add --mail-to with an address of your own")
    try:
        mailer_for(config.email, config.url).try_out(to)
    except ResendRefused as e:
        raise Failed(str(e)) from None
    except (OSError, smtplib.SMTPException, http.client.HTTPException) as e:
        raise Failed(f"{type(e).__name__}: {e}") from None
    who = "Resend" if isinstance(config.email, Resend) else config.email.server
    return f"{who} took a message to {to}. Look whether it arrived, and not under spam"


def _get(connection: http.client.HTTPConnection) -> http.client.HTTPResponse:
    try:
        connection.request("GET", "/", headers={"User-Agent": "FactualReport check"})
        answer = connection.getresponse()
        answer.read()
        return answer
    except (OSError, http.client.HTTPException) as e:
        raise Failed(f"{connection.host} cannot be reached from here: {type(e).__name__}: {e}") from None
    finally:
        connection.close()


def _site(config: Config) -> str:
    """Go the way that visitors go. What answers must be this app, unchanged."""
    site = urlsplit(config.url)
    host = site.hostname or ""
    answer = _get(http.client.HTTPSConnection(host, site.port, timeout=20))
    if answer.status != 200:
        raise Failed(f"{config.url} answers {answer.status}, not a page. Does factualreport-web run, and does "
                     "something in front turn visitors away?")
    if "no-transform" not in (answer.getheader("Cache-Control") or ""):
        raise Failed(f"what answers at {config.url} is not this version of the app")
    plain = _get(http.client.HTTPConnection(host, 80, timeout=20))
    if not (plain.getheader("Location") or "").startswith("https://"):
        raise Failed(f"http://{host} does not lead to https, so a text could travel unprotected")
    return f"{config.url} shows the app, and plain http leads there"


def _tunnel() -> str:
    """cloudflared writes the full address of a request into its log when a visitor leaves early or the app restarts."""
    if not (systemctl := shutil.which("systemctl")):
        said = ""
    else:
        said = subprocess.run([systemctl, "show", "cloudflared", "--property=LoadState,Environment"],  # noqa: S603
                              capture_output=True, text=True, check=False).stdout
    if "LoadState=loaded" not in said:
        return "cloudflared is no service here. See to it yourself that it runs with TUNNEL_LOGLEVEL=fatal"
    if "TUNNEL_LOGLEVEL=fatal" not in said:
        raise Failed("cloudflared would write the addresses of reports into its log. "
                     "Set TUNNEL_LOGLEVEL=fatal for it, see docs/SERVER.md")
    return "cloudflared keeps the addresses of reports out of its log"
