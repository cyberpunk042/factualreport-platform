"""How long things take, on this computer. Prints a table in Markdown.

    REDIS_URL=redis://127.0.0.1:6379/8 python scripts/bench.py

It starts the real daemon and the real app, in a folder of their own, and takes about a minute. Nothing else should
be busy meanwhile. The texts are the invented case of the example page, once and repeated.
"""

from __future__ import annotations

import http.client
import json
import os
import platform
import statistics
import sys
import tempfile
import time
import urllib.parse
from collections.abc import Callable
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

import frplatform
from frplatform.app import create_app
from frplatform.config import Config
from frplatform.daemon import ENDED, HttpDaemon
from tests.conftest import REDIS, real_daemon, serving

CASE: str = json.loads(Path(frplatform.__file__).with_name("example.json").read_text(encoding="utf-8"))["text"]
SENTENCE = "Officer Greg Hanson grabbed my arm on Elm Street on Monday."


def timed(times: int, act: Callable[[], object]) -> list[float]:
    """Milliseconds of each run."""
    taken = []
    for _ in range(times):
        started = time.perf_counter_ns()
        act()
        taken.append((time.perf_counter_ns() - started) / 1e6)
    return taken


def shown(ms: float) -> str:
    return f"{ms / 1000:.1f} s" if ms >= 1000 else f"{ms:.0f} ms" if ms >= 10 else f"{ms:.1f} ms"


def row(what: str, taken: list[float]) -> None:
    ordered = sorted(taken)
    slow = shown(ordered[min(len(ordered) - 1, round(0.95 * len(ordered)))]) if len(ordered) >= 10 else "–"
    print(f"| {what} | {shown(statistics.median(ordered))} | {slow} | {len(ordered)} |", flush=True)


def get(port: int, path: str) -> None:
    connection = http.client.HTTPConnection("127.0.0.1", port, timeout=30)
    connection.request("GET", path)
    answer = connection.getresponse()
    answer.read()
    connection.close()
    if answer.status != 200:
        raise RuntimeError(f"{path} answers {answer.status}")


def send(port: int, text: str) -> str:
    connection = http.client.HTTPConnection("127.0.0.1", port, timeout=30)
    connection.request("POST", "/reports", urllib.parse.urlencode({"text": text}),
                       {"Content-Type": "application/x-www-form-urlencoded"})
    address = connection.getresponse().getheader("Location")
    connection.close()
    if not address:
        raise RuntimeError("The app did not take the text")
    return address


def finish(api: HttpDaemon, jobs: list[str]) -> None:
    for job in jobs:
        while (status := api.job(job)["status"]) not in ENDED:
            time.sleep(0.005)
        if status != "done":
            raise RuntimeError(f"A report ended as {status}")


def engine() -> None:
    started = time.perf_counter()
    from factualreport import Engine

    run = Engine().run
    run(SENTENCE)
    first = (time.perf_counter() - started) * 1000
    row("The first report after a start: loads the language model", [first])
    for what, text, times in (("one sentence", SENTENCE, 30), ("the example", CASE, 20),
                              ("the example, 10 times over", "\n\n".join([CASE] * 10), 3)):
        taken = timed(times, lambda text=text: run(text))  # type: ignore[misc]
        words = len(text.split())
        row(f"Engine: {what}, {words:,} words ({statistics.median(taken) / words:.1f} ms a word)", taken)


def site(folder: Path) -> None:
    with real_daemon(folder) as api, serving(create_app(Config(data_dir=folder / "web"), api)) as port:
        finish(api, [api.submit(CASE, "inline")])  # So that the worker has its model

        def whole() -> str:
            job = api.submit(CASE, "inline")
            finish(api, [job])
            return job

        row("From sending the example to the report, through the queue", timed(10, whole))
        address = send(port, CASE)
        while 'id="progress"' in _text(port, address):
            time.sleep(0.05)
        row("App: the first page", timed(200, lambda: get(port, "/")))
        row("App: a report, with the account beside it", timed(100, lambda: get(port, address)))
        row("App: how the report was made", timed(100, lambda: get(port, f"{address}/1/how")))


def _text(port: int, path: str) -> str:
    connection = http.client.HTTPConnection("127.0.0.1", port, timeout=30)
    connection.request("GET", path)
    text = connection.getresponse().read().decode()
    connection.close()
    return text


def crowd(folder: Path, workers: int, texts: int = 12) -> None:
    with real_daemon(folder, workers=workers) as api:
        finish(api, [api.submit(CASE, "inline") for _ in range(workers * 2)])
        started = time.perf_counter()
        finish(api, [api.submit(CASE, "inline") for _ in range(texts)])
        taken = time.perf_counter() - started
    print(f"| {workers} | {taken:.1f} s | {texts / taken * 60:.0f} |", flush=True)


def processor() -> str:
    try:
        names = [line.partition(":")[2].strip() for line in Path("/proc/cpuinfo").read_text().splitlines()
                 if line.startswith("model name")]
        return names[0]
    except (OSError, IndexError):
        return platform.processor() or platform.machine()


def main() -> int:
    if not REDIS:
        print("Set REDIS_URL, for example redis://127.0.0.1:6379/8", file=sys.stderr)
        return 2
    import ntnrt

    print(f"{processor()}, {os.cpu_count()} cores, {platform.system()}, Python {platform.python_version()}, "
          f"Engine {ntnrt.__version__}\n")
    print("| What | Usually (median) | 95 of 100 are within | Runs |\n|---|---|---|---|")
    engine()
    with tempfile.TemporaryDirectory() as folder:
        for name in ("site", "one", "two"):
            (Path(folder) / name).mkdir()
        site(Path(folder) / "site")
        print("\n12 examples sent at once:\n\n| Workers | All are done after | Reports a minute |\n|---|---|---|")
        crowd(Path(folder) / "one", 1)
        crowd(Path(folder) / "two", 2)
    return 0


if __name__ == "__main__":
    sys.exit(main())
