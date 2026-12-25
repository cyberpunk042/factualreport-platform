"""Two daemons: a small stand-in for states that are hard to reach, and the real one."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from flask.testing import FlaskClient

from frplatform.app import create_app
from frplatform.config import Config
from frplatform.daemon import DaemonDown, DaemonError, HttpDaemon

REDIS = os.environ.get("REDIS_URL", "")
PROGRESS: dict[str, Any] = {
    "position": None, "wait_ms": None, "stage_index": None, "stage_total": None,
    "stage_name": None, "elapsed_ms": None, "remaining_ms": None, "percent": None,
}
REPORT: dict[str, Any] = {
    "format_version": "1.3", "status": "success", "text": "THE TEXT", "diagnostics": [], "metadata": {},
    "sections": [{"id": "observed_events", "title": "OBSERVED EVENTS", "items": [{"text": "He grabbed Reporter."}]}],
    "record": {
        "request_id": "r", "made_at": "2026-12-25T10:00:00+00:00", "versions": {"ntnrt": "0.6.0"}, "code": "sha256:c",
        "rules": {"profile": "law_enforcement", "fingerprint": "sha256:r"}, "options": {"details": "inline"},
        "input": "sha256:i", "steps": ["normalize"], "writing_models": [],
    },
}


class StandIn:
    """A daemon that says what a test wants it to say."""

    def __init__(self) -> None:
        self.status = "done"
        self.progress = dict(PROGRESS)
        self.data: dict[str, Any] = json.loads(json.dumps(REPORT))
        self.sent: list[tuple[str, str]] = []
        self.problem: DaemonDown | DaemonError | None = None

    def _maybe_fail(self) -> None:
        if self.problem:
            raise self.problem

    def submit(self, text: str, details: str) -> str:
        self._maybe_fail()
        self.sent.append((text, details))
        return "job_secret"

    def job(self, job_id: str) -> dict[str, Any]:
        self._maybe_fail()
        return {"job_id": job_id, "status": self.status, "created_at": "", "finished_at": None,
                "progress": self.progress}

    def report(self, job_id: str) -> dict[str, Any]:
        return self.data

    def details(self, job_id: str) -> dict[str, Any]:
        raise DaemonError(410, "gone", "No details were kept")


@pytest.fixture()
def daemon() -> StandIn:
    return StandIn()


@pytest.fixture()
def client(daemon: StandIn, tmp_path: Path) -> FlaskClient:
    return create_app(Config(data_dir=tmp_path), daemon).test_client()


@pytest.fixture(scope="session")
def real(tmp_path_factory: pytest.TempPathFactory) -> Iterator[HttpDaemon]:
    """The real daemon, with its queue, its workers and the Engine."""
    if not REDIS:
        pytest.skip("Set REDIS_URL and install the 'daemon' extra to test against the real daemon")
    folder = tmp_path_factory.mktemp("daemon")
    config = folder / "config.toml"
    config.write_text(
        f'[queue]\nredis_url = "{REDIS}"\nworkers = 1\npoll_ms = 200\n'
        f'[store]\ndata_dir = "{folder / "data"}"\n[auth]\nenabled = true\ntoken = "test-token"\n'
    )
    fr = [str(Path(sys.executable).parent / "fr"), "--config", str(config)]
    running = [subprocess.Popen([*fr, *command]) for command in (["serve"], ["web", "--port", "18732"])]
    api = HttpDaemon("http://127.0.0.1:18732", "test-token")
    try:
        for _ in range(100):
            try:
                assert api._call("/health")["redis"]
                break
            except DaemonDown:
                assert all(p.poll() is None for p in running), "The daemon ended"
                time.sleep(0.2)
        else:
            pytest.fail("The daemon does not answer")
        yield api
    finally:
        for process in running:
            process.terminate()
        for process in running:
            process.wait(timeout=20)
