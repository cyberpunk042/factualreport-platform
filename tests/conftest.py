"""Two daemons: a small stand-in for states that are hard to reach, and the real one."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import threading
import time
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

import pytest
from flask import Flask
from flask.testing import FlaskClient
from waitress import wasyncore
from waitress.server import create_server

from frplatform.app import create_app
from frplatform.config import Config
from frplatform.daemon import DaemonDown, DaemonError, HttpDaemon


@contextmanager
def serving(app: Flask, **settings: Any) -> Iterator[int]:
    """The app in the real web server. Gives its port.

    The order of the end matters. If a pipe is closed while a thread still uses it, that thread
    writes its wake-up byte into whichever file got the number next: once, a new database.
    """
    server: Any = create_server(app, host="127.0.0.1", port=0, **settings)
    end = threading.Event()

    def run() -> None:
        while not end.is_set():
            wasyncore.loop(timeout=0.05, map=server._map, count=1)

    thread = threading.Thread(target=run, daemon=True)
    thread.start()
    try:
        yield server.effective_port
    finally:
        end.set()
        thread.join()
        server.task_dispatcher.shutdown()
        wasyncore.close_all(server._map)


REDIS = os.environ.get("REDIS_URL", "")
PROGRESS: dict[str, Any] = {
    "position": None, "wait_ms": None, "stage_index": None, "stage_total": None,
    "stage_name": None, "elapsed_ms": None, "remaining_ms": None, "percent": None,
}
REPORT: dict[str, Any] = {
    "format_version": "1.6", "status": "success", "text": "THE TEXT", "diagnostics": [], "metadata": {},
    "sentences": ["He brutally grabbed me."],
    "changes": [{"text": "brutally", "replacement": "", "sentence": "He brutally grabbed me."}],
    "sections": [{"id": "observed_events", "title": "OBSERVED EVENTS",
                  "items": [{"text": "He grabbed Reporter.", "sentence": "He brutally grabbed me.",
                             "said_in": [1]}]}],
    "record": {
        "request_id": "r", "made_at": "2026-12-25T10:00:00+00:00",
        "versions": {"ntnrt": "0.8.0", "language_model": "en 3.8"},
        "code": "sha256:c",
        "rules": {"profile": "law_enforcement", "fingerprint": "sha256:r"}, "options": {"details": "inline"},
        "input": "sha256:i", "steps": ["normalize"], "writing_models": [],
    },
}


LOG: list[dict[str, Any]] = [
    {"at": "2026-12-25T10:00:00+00:00", "kind": "submitted"},
    {"at": "2026-12-25T10:00:01+00:00", "kind": "status", "status": "running"},
    {"at": "2026-12-25T10:00:03+00:00", "kind": "stage", "stage": "normalize", "index": 1,
     "total": 2, "elapsed_ms": 2000},
    {"at": "2026-12-25T10:00:03+00:00", "kind": "stage", "stage": "package", "index": 2,
     "total": 2, "elapsed_ms": 2050},
    {"at": "2026-12-25T10:00:03+00:00", "kind": "status", "status": "done"},
]


class StandIn:
    """A daemon that says what a test wants it to say."""

    def __init__(self) -> None:
        self.status = "done"
        self.progress = dict(PROGRESS)
        self.data: dict[str, Any] = json.loads(json.dumps(REPORT))
        self.sent: list[tuple[str, str]] = []
        self.problem: DaemonDown | DaemonError | None = None
        self.events = list(LOG)
        self.report_gone = False
        self.key: dict[str, Any] | None = None  # Who the labels are
        self.kept = True  # Whether the narratives are still there
        self.deleted: list[str] = []
        self.days: int | None = None  # After how many days reports go by themselves
        self.jobs: dict[str, tuple[str, dict[str, Any]]] = {}  # A job of its own, if a test needs several

    def _maybe_fail(self) -> None:
        if self.problem:
            raise self.problem

    def version(self) -> tuple[int, int]:
        self._maybe_fail()
        return 1, 2

    def submit(self, text: str, details: str) -> str:
        self._maybe_fail()
        assert details in ("inline", "separate"), "The real daemon refuses anything else"
        self.sent.append((text, details))
        return "job_secret" if len(self.sent) == 1 else f"job_secret{len(self.sent)}"

    def job(self, job_id: str) -> dict[str, Any]:
        self._maybe_fail()
        return {"job_id": job_id, "status": self.jobs.get(job_id, (self.status,))[0], "created_at": "",
                "finished_at": LOG[-1]["at"] if self.status == "done" else None,
                "progress": self.progress}

    def report(self, job_id: str) -> dict[str, Any]:
        if self.report_gone:
            raise DaemonError(410, "gone", "The report was deleted")
        return self.jobs[job_id][1] if job_id in self.jobs else self.data

    def text(self, job_id: str) -> str:
        if not self.kept:
            raise DaemonError(410, "gone", "The narrative was not kept")
        return self.sent[int(job_id.removeprefix("job_secret") or 1) - 1][0]

    def log(self, job_id: str) -> list[dict[str, Any]]:
        return self.events

    def delete(self, job_id: str) -> None:
        self._maybe_fail()
        self.deleted.append(job_id)

    def deletes_after(self) -> int | None:
        self._maybe_fail()
        return self.days

    def details(self, job_id: str) -> dict[str, Any]:
        if self.key is None:
            raise DaemonError(410, "gone", "No details were kept")
        return self.key


@pytest.fixture()
def daemon() -> StandIn:
    return StandIn()


@pytest.fixture()
def client(daemon: StandIn, tmp_path: Path) -> FlaskClient:
    return create_app(Config(data_dir=tmp_path), daemon).test_client()


@contextmanager
def real_daemon(folder: Path, port: int = 18732, workers: int = 1) -> Iterator[HttpDaemon]:
    """The real daemon, with its queue, its workers and the Engine. Its settings are in config.toml in the folder."""
    config = folder / "config.toml"
    config.write_text(
        f'[queue]\nredis_url = "{REDIS}"\nworkers = {workers}\npoll_ms = 200\n'
        f'[store]\ndata_dir = "{folder / "data"}"\n[auth]\nenabled = true\ntoken = "test-token"\n'
    )
    fr = [str(Path(sys.executable).parent / "fr"), "--config", str(config)]
    running = [subprocess.Popen([*fr, *command], stdout=subprocess.DEVNULL)
               for command in (["serve"], ["web", "--port", str(port)])]
    api = HttpDaemon(f"http://127.0.0.1:{port}", "test-token")
    try:
        for _ in range(100):
            try:
                assert api._call("/health")["redis"]
                break
            except DaemonDown:
                assert all(p.poll() is None for p in running), "The daemon ended"
                time.sleep(0.2)
        else:
            raise AssertionError("The daemon does not answer")
        yield api
    finally:
        for process in running:
            process.terminate()
        for process in running:
            process.wait(timeout=20)


@pytest.fixture(scope="session")
def real(tmp_path_factory: pytest.TempPathFactory) -> Iterator[HttpDaemon]:
    if not REDIS:
        pytest.skip("Set REDIS_URL and install the 'daemon' extra to test against the real daemon")
    with real_daemon(tmp_path_factory.mktemp("daemon")) as api:
        yield api
