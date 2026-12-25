"""``frplatform``: serve the web app."""

from __future__ import annotations

import argparse
import logging
import sqlite3
import sys
import threading
from pathlib import Path
from typing import Any

import waitress

from frplatform.app import create_app
from frplatform.config import Config, ConfigError, load
from frplatform.daemon import API, DaemonDown, DaemonError, HttpDaemon
from frplatform.signin import SignIn


def main() -> int:
    """Serve until interrupted."""
    parser = argparse.ArgumentParser(prog="frplatform", description="Serve the FactualReport web app")
    parser.add_argument("--config", type=Path, help="settings file, see config.example.toml")
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    try:
        config = load(args.config)
    except ConfigError as e:
        print(f"frplatform: {e}", file=sys.stderr)
        return 2
    _look_for_the_daemon(config)
    if config.email:
        threading.Thread(target=_purge_hourly, args=(config,), daemon=True).start()
    # waitress writes no access log. Keep it so: the address of a report is the key to it
    waitress.serve(create_app(config), host=config.host, port=config.port, ident=None, **_proxy(config))
    return 0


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
    """Who asks is counted (`signin.PER_CLIENT_HOUR`), so only the proxy may say who that is."""
    if not config.behind_proxy:
        return {}
    return {"trusted_proxy": config.proxy, "trusted_proxy_count": 1, "trusted_proxy_headers": {"x-forwarded-for"},
            "clear_untrusted_proxy_headers": True}


def _purge_hourly(config: Config) -> None:
    """Addresses go after a day, also when nobody comes by."""
    signin = SignIn(config.data_dir)
    while True:
        threading.Event().wait(3600)
        try:
            signin.purge()
        except sqlite3.Error as e:
            logging.getLogger("frplatform").error("Old sign-ins were not deleted: %s", e)
