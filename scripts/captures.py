"""Take the pictures of README.md and docs/TUTORIAL.md: the pages, and `fr tui` in a terminal.

    pip install -e ".[daemon,captures]" && playwright install chromium
    REDIS_URL=redis://127.0.0.1:6379/8 python scripts/captures.py

The case in them is invented. Everything else is real: the daemon, its reports and the terminal.
"""

from __future__ import annotations

import fcntl
import html
import json
import os
import pty
import select
import struct
import sys
import tempfile
import termios
import time
from pathlib import Path
from typing import Any

import pyte
from playwright.sync_api import Browser, sync_playwright

sys.path.insert(0, str(Path(__file__).parent.parent))

import frplatform
from frplatform.app import create_app
from frplatform.config import Config
from tests.conftest import REDIS, real_daemon, serving

ROOT = Path(__file__).parent.parent
IMAGES = ROOT / "docs" / "images"
CASE: str = json.loads(Path(frplatform.__file__).with_name("example.json").read_text(encoding="utf-8"))["text"]
ROWS, COLUMNS = 23, 92
COLORS = {"default": "#d7dee4", "green": "#7bd88f", "red": "#ff7a7a", "brown": "#ffd866", "cyan": "#6fd3e8"}


def pages(browser: Browser, site: str) -> None:
    page = browser.new_page(viewport={"width": 1200, "height": 760}, device_scale_factor=1.5)
    page.goto(site)
    page.screenshot(path=IMAGES / "home.png")
    page.get_by_role("link", name="Start writing").click()
    page.locator("textarea").fill(CASE)
    page.get_by_role("button", name="Prepare my report").click()
    line = page.locator("li[data-said]", has_text="The heating went out").first
    line.wait_for(timeout=60_000)
    line.get_by_role("link", name="From sentence").click()
    page.wait_for_timeout(400)
    page.evaluate("scrollTo(0, document.querySelector('.views').getBoundingClientRect().top + scrollY - 80)")
    page.screenshot(path=IMAGES / "report.png")
    phone = browser.new_page(viewport={"width": 390, "height": 760}, device_scale_factor=2, is_mobile=True)
    phone.goto(page.url)
    phone.screenshot(path=IMAGES / "phone.png")


def terminal(command: list[str], keys: bytes, seconds: float) -> pyte.Screen:
    """Run a program in a terminal of our own, press keys, and give what it shows after a while."""
    screen = pyte.Screen(COLUMNS, ROWS)
    stream = pyte.ByteStream(screen)
    child, tty = pty.fork()
    if child == 0:
        os.environ["TERM"] = "linux"
        os.execv(command[0], command)  # noqa: S606
    fcntl.ioctl(tty, termios.TIOCSWINSZ, struct.pack("HHHH", ROWS, COLUMNS, 0, 0))
    os.write(tty, keys)
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if select.select([tty], [], [], 0.05)[0]:
            stream.feed(os.read(tty, 65536))
    os.write(tty, b"q")
    os.waitpid(child, 0)
    os.close(tty)
    return screen


def drawn(screen: pyte.Screen) -> str:
    lines = []
    for y in range(ROWS):
        line = ""
        for x in range(COLUMNS):
            cell: Any = screen.buffer[y][x]
            front, back = COLORS.get(cell.fg, COLORS["default"]), "transparent"
            if cell.reverse:
                front, back = "#10202b", front
            style = f"color:{front};background:{back}" + (";font-weight:700" if cell.bold else "") + (
                ";text-decoration:underline" if cell.underscore else "")
            line += f'<span style="{style}">{html.escape(cell.data)}</span>'
        lines.append(line)
    return ("<body style='margin:0;background:#10202b'><pre id='t' style='display:inline-block;margin:0;padding:18px;"
            "font:14px/1.35 \"DejaVu Sans Mono\",monospace'>" + "\n".join(lines) + "</pre>")


def main() -> int:
    if not REDIS:
        print("Set REDIS_URL, for example redis://127.0.0.1:6379/8", file=sys.stderr)
        return 2
    IMAGES.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as name, sync_playwright() as p:
        folder = Path(name)
        browser = p.chromium.launch(executable_path=os.environ.get("BROWSER_PATH"))
        with real_daemon(folder) as api, serving(create_app(Config(data_dir=folder / "web"), api)) as port:
            pages(browser, f"http://127.0.0.1:{port}")
            for times in (1, 1, 30, 1, 1):  # A long one, so that there is something to see
                api.submit("\n\n".join([CASE] * times), "inline")
                time.sleep(0.6)
            fr = str(Path(sys.executable).parent / "fr")
            screen = terminal([fr, "--config", str(folder / "config.toml"), "tui"], b"jj", 2.2)  # Down to the long one
        page = browser.new_page(device_scale_factor=1.5)
        page.set_content(drawn(screen))
        page.locator("#t").screenshot(path=IMAGES / "tui.png")
        browser.close()
    for image in sorted(IMAGES.iterdir()):
        print(f"{image.relative_to(ROOT)}  {image.stat().st_size // 1024} KB")
    return 0


if __name__ == "__main__":
    sys.exit(main())
