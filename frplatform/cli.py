"""``frplatform``: serve the web app."""

from __future__ import annotations

import argparse
import logging
import re
import sqlite3
import sys
import threading
from pathlib import Path
from typing import Any

import waitress

from frplatform.app import create_app
from frplatform.check import check
from frplatform.config import Config, ConfigError, load
from frplatform.daemon import API, DaemonDown, DaemonError, HttpDaemon
from frplatform.signin import SignIn


def main() -> int:
    """Serve until interrupted."""
    parser = argparse.ArgumentParser(prog="frplatform", description="Serve the FactualReport web app")
    parser.add_argument("--config", type=Path, help="settings file, see config.example.toml")
    parser.add_argument("--check", action="store_true", help="try every part, say what works, and end")
    parser.add_argument("--mail-to", metavar="ADDRESS", help="with --check: send a test message there")
    args = parser.parse_args()
    if args.mail_to and not args.check:
        parser.error("--mail-to belongs to --check")
    _log_without_addresses()
    try:
        config = load(args.config)
    except ConfigError as e:
        print(f"frplatform: {e}", file=sys.stderr)
        return 2
    if args.check:
        return 0 if check(config, HttpDaemon(config.daemon_url, config.daemon_token), args.mail_to) else 1
    _look_for_the_daemon(config)
    if config.email:
        threading.Thread(target=_purge_hourly, args=(config,), daemon=True).start()
    # waitress writes no access log. Keep it so: the address of a report is the key to it
    waitress.serve(create_app(config), host=config.host, port=config.port, ident=None, **_proxy(config))
    return 0


class _NoAddresses(logging.Formatter):
    """The address of a report is the key to it, and a log is read by others and kept.

    waitress names the address when a visitor leaves early, and Flask when something breaks. This is
    where every line passes, whoever writes it.
    """

    def format(self, record: logging.LogRecord) -> str:
        return re.sub(r"/r/[^/\s\"'?]+", "/r/…", super().format(record))


def _log_without_addresses() -> None:
    handler = logging.StreamHandler()
    handler.setFormatter(_NoAddresses("%(asctime)s %(levelname)s %(message)s"))
    logging.basicConfig(level=logging.INFO, handlers=[handler])


def _look_for_the_daemon(config: Config) -> None:
    """Say at once what would otherwise show only when somebody needs it. The app starts all the same."""
    log = logging.getLogger("frplatform")
    try:
        version = HttpDaemon(config.daemon_url, config.daemon_token).version()
    except (DaemonDown, DaemonError, ValueError) as e:
        log.warning("The daemon does not answer yet: %s", e)
        return
    if version[0] != API[0] or version < API:
        log.error("The daemon speaks version %d.%d of the API. This app needs %d.%d", *version, *API)


def _proxy(config: Config) -> dict[str, Any]:
    """Who asks is counted (`signin.PER_CLIENT_HOUR`), so only the proxy may say who that is, and whether by https."""
    if not config.behind_proxy:
        return {}
    return {"trusted_proxy": config.proxy, "trusted_proxy_count": 1,
            "trusted_proxy_headers": {"x-forwarded-for", "x-forwarded-proto"}, "clear_untrusted_proxy_headers": True}


def _purge_hourly(config: Config) -> None:
    """Addresses go after a day, also when nobody comes by."""
    signin = SignIn(config.data_dir)
    while True:
        threading.Event().wait(3600)
        try:
            signin.purge()
        except sqlite3.Error as e:
            logging.getLogger("frplatform").error("Old sign-ins were not deleted: %s", e)
