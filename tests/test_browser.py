"""What the scripts do, in a real browser. BROWSER names it: chromium, firefox or webkit."""

from __future__ import annotations

import json
import os
import threading
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from playwright.sync_api import Browser, Page, Route, expect, sync_playwright
from waitress.server import create_server

import frplatform
from frplatform.app import create_app
from frplatform.config import Config
from tests.conftest import StandIn

BROWSER = os.environ.get("BROWSER", "")
pytestmark = pytest.mark.skipif(not BROWSER, reason="Set BROWSER to chromium, firefox or webkit")

LEAVE = "https://weather.example/"
TEXT = "The heating went out. He never showed up."


@pytest.fixture(scope="module")
def browser() -> Iterator[Browser]:
    with sync_playwright() as p:
        running = getattr(p, BROWSER).launch(executable_path=os.environ.get("BROWSER_PATH"))
        yield running
        running.close()


@pytest.fixture()
def site(daemon: StandIn, tmp_path: Path) -> Iterator[str]:
    example = Path(frplatform.__file__).with_name("example.json")
    daemon.data = json.loads(example.read_text(encoding="utf-8"))["report"]
    server: Any = create_server(create_app(Config(data_dir=tmp_path, leave_to=LEAVE), daemon), host="127.0.0.1", port=0)
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    yield f"http://127.0.0.1:{server.effective_port}"
    server.close()


def open_page(browser: Browser, site: str, problems: list[str], width: int = 1300) -> Page:
    page = browser.new_context(viewport={"width": width, "height": 850}, base_url=site).new_page()
    page.set_default_timeout(10_000)

    def outside(route: Route) -> None:
        """Nothing may be asked of another site, except to leave for it."""
        if not route.request.is_navigation_request():
            problems.append(route.request.url)
        route.fulfill(body="an everyday page", content_type="text/html")

    page.context.route(lambda url: not url.startswith(site), outside)
    page.on("pageerror", lambda e: problems.append(str(e)))
    # Firefox complains when a page is left before its fonts are there: 2152398850 is "aborted"
    page.on("console", lambda m: problems.append(m.text) if m.type == "error" and not (
        "downloadable font" in m.text and "status=2152398850" in m.text) else None)
    return page


@pytest.fixture()
def page(browser: Browser, site: str) -> Iterator[Page]:
    problems: list[str] = []
    page = open_page(browser, site, problems)
    yield page
    page.context.close()
    assert problems == []


def stored(page: Page) -> dict[str, Any]:
    found: dict[str, Any] = json.loads(page.evaluate("localStorage.getItem('factualreport')") or "{}")
    return found


def write(page: Page, text: str = TEXT, remember: bool = False) -> None:
    page.goto("/write")
    if remember:
        page.check("#remember input")
    page.fill("#text", text)


def send(page: Page, text: str = TEXT, remember: bool = False) -> str:
    write(page, text, remember)
    page.click("text=Prepare my report")
    page.wait_for_url("**/r/*")
    return page.url


# -- the report --------------------------------------------------------------------


def test_a_line_marks_its_sentences_and_back(page: Page) -> None:
    page.goto("/example")
    line, sentence = page.locator("#observed_events-1"), page.locator("#a3")
    line.click()
    expect(page.locator(".on")).to_have_count(2)
    expect(line).to_have_class("on")
    expect(sentence).to_have_class("on")
    assert page.url.endswith("/example")  # Without a new page
    line.click()
    expect(page.locator(".on")).to_have_count(0)
    page.locator("#a9").click()
    expect(page.locator("article .on:visible")).to_have_count(3)  # The sentence, what was said in it, and its quotation
    page.locator("#observed_events-2 .from").focus()
    page.keyboard.press("Enter")
    expect(page.locator("#a4")).to_have_class("on")


def test_a_choice_that_came_with_the_page_can_be_undone(page: Page) -> None:
    page.goto("/example?line=observed_events-1#observed_events-1")
    expect(page.locator(".on")).to_have_count(2)
    page.locator("#observed_events-1").click()
    expect(page.locator(".on, article .here")).to_have_count(0)


def test_the_marked_sentence_comes_into_sight(page: Page) -> None:
    page.goto("/example")
    page.locator("#denials-2").click()  # From the last sentence of the account
    expect(page.locator("#a14")).to_be_in_viewport()


def test_on_a_phone_the_sentence_opens_under_the_line(browser: Browser, site: str) -> None:
    problems: list[str] = []
    page = open_page(browser, site, problems, 390)
    page.goto("/example")
    expect(page.locator(".beside")).to_be_hidden()
    page.locator("#observed_events-1").click()
    expect(page.locator("#observed_events-1 .here")).to_be_visible()
    expect(page.locator("#observed_events-1 .here")).to_contain_text("the heating completely went out")
    page.goto("/example?show=account")
    expect(page.locator(".tabs [aria-current]")).to_be_in_viewport(ratio=1)
    page.evaluate("document.fonts.ready")
    expect(page.locator(".tabs [aria-current]")).to_be_in_viewport(ratio=1)
    page.locator(".said").nth(3).click()
    expect(page.locator(".account .here")).to_contain_text("I called him")
    for path in ("/", "/write", "/example", "/example?show=details", "/reports"):
        page.goto(path)
        assert page.evaluate("document.documentElement.scrollWidth") <= 390, path
    page.context.close()
    assert problems == []


def test_without_scripts_the_links_do_it(browser: Browser, site: str) -> None:
    page = browser.new_context(java_script_enabled=False, base_url=site).new_page()
    page.goto("/example")
    page.click("#observed_events-1 .from")
    expect(page.locator("#a3")).to_have_class("on")
    page.goto("/write")
    expect(page.locator("#remember")).to_be_hidden()  # It would promise what only a script can do
    page.fill("#text", TEXT)
    page.click("text=Prepare my report")
    expect(page.locator("h1")).to_contain_text("Your report")
    page.context.close()


# -- what the browser remembers ----------------------------------------------------


def test_nothing_is_remembered_unless_asked(page: Page) -> None:
    write(page)
    page.wait_for_timeout(600)  # Longer than a draft takes
    page.goto("/write")
    expect(page.locator("#text")).to_have_value("")
    send(page)
    page.goto("/reports")
    expect(page.locator("#none")).to_be_visible()
    assert page.evaluate("localStorage.length") == 0


def test_a_draft_survives_a_closed_window(page: Page) -> None:
    write(page, remember=True)
    page.reload()  # At once: what was typed last must not be lost
    expect(page.locator("#text")).to_have_value(TEXT)
    expect(page.locator("#draft")).to_contain_text("This is your draft of")
    page.click("text=Delete the draft")
    page.goto("/write")
    expect(page.locator("#text")).to_have_value("")
    page.fill("#text", TEXT)
    page.uncheck("#remember input")
    page.wait_for_timeout(600)
    assert page.evaluate("localStorage.length") == 0


def test_a_report_is_listed_named_and_forgotten(page: Page) -> None:
    address = send(page, remember=True)
    assert stored(page)["drafts"] == {} and "sent" not in stored(page)
    page.goto("/reports")
    page.click("text=Name it")
    page.fill("#reports .field", "Heating <b>")
    page.keyboard.press("Enter")
    page.click("text=Open >> nth=0")
    expect(page.locator("#name")).to_have_text("Heating <b>")
    assert page.url == address
    page.goto(address + "/1/save")
    page.click("text=Take off the list")
    expect(page.locator("#listed button")).to_have_text("Remember it")
    page.click("text=Remember it")
    page.goto("/reports")
    page.on("dialog", lambda d: d.accept())
    page.click("text=Forget everything")
    expect(page.locator("#none")).to_be_visible()
    assert page.evaluate("localStorage.length") == 0


def test_changes_are_a_draft_of_their_own(page: Page) -> None:
    address = send(page, remember=True)
    page.goto(address + "/revise")
    expect(page.locator("#text")).to_have_value(TEXT)
    page.fill("#text", "He came late.")
    page.goto("/reports")
    expect(page.locator("#reports li")).to_have_count(2)
    page.goto("/write")
    expect(page.locator("#text")).to_have_value("")  # The draft belongs to the report, not to a new one
    page.goto(address + "/revise")
    expect(page.locator("#text")).to_have_value(TEXT)
    page.click("text=Go on with the draft")
    expect(page.locator("#text")).to_have_value("He came late.")
    page.click("text=Prepare a new version")
    page.wait_for_url(address)
    assert stored(page)["drafts"] == {} and len(stored(page)["reports"]) == 1


def test_a_deleted_report_leaves_the_list(page: Page, daemon: StandIn) -> None:
    address = send(page, remember=True)
    page.goto(address + "/delete")
    page.click("text=Delete everything now")
    page.wait_for_url("**/deleted")
    assert stored(page)["reports"] == []


def test_a_text_that_was_not_taken_lists_no_other_report(page: Page) -> None:
    other = send(page)
    write(page, " x", remember=True)
    page.evaluate("document.querySelector('#text').value = ' '")  # The server sends the form back
    form = page.content()
    page.route("**/reports", lambda route: route.fulfill(status=200, content_type="text/html", body=form))
    page.click("text=Prepare my report")
    page.wait_for_url("**/reports")
    page.goto(other)
    assert stored(page).get("reports", []) == []


# -- the rest ----------------------------------------------------------------------


def test_leaving_puts_another_page_in_place_of_this_one(page: Page) -> None:
    write(page)
    before = page.evaluate("history.length")
    page.click("#leave")
    page.wait_for_url(LEAVE)
    assert page.evaluate("history.length") == before
    assert page.text_content("body") == "an everyday page"


def test_the_waiting_page_moves_on_by_itself(page: Page, daemon: StandIn) -> None:
    daemon.status = "running"
    daemon.progress.update(stage_index=2, stage_total=31, stage_name="segment")
    send(page)
    expect(page.locator(".steps .Now")).to_contain_text("Reading what happened")
    daemon.progress.update(stage_index=13, stage_name="extract_events")
    expect(page.locator(".steps .Now")).to_contain_text("Finding people")
    daemon.status = "done"
    expect(page.locator("#name")).to_have_text("Your report")
