"""``frplatform``: serve the web app."""

from __future__ import annotations

import argparse
import logging
import sys
from pathlib import Path

import waitress

from frplatform.app import create_app
from frplatform.config import ConfigError, load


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
    # waitress writes no access log. Keep it so: the address of a report is the key to it
    waitress.serve(create_app(config), host=config.host, port=config.port, ident=None)
    return 0
