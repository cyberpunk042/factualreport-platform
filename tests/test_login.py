"""Signing in with a code (SDD-003 §5), and what it must never do (§5.4)."""

from __future__ import annotations

import logging
import re
import sqlite3
import threading
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import replace
from pathlib import Path

import pytest
from flask import Flask
from flask.testing import FlaskClient
from waitress.server import create_server
from werkzeug.test import TestResponse

from frplatform import signin as rules
from frplatform.app import create_app
from frplatform.cli import _proxy
from frplatform.config import Config, Mail
from frplatform.daemon import DaemonDown
from frplatform.mail import AddressRefused, MailDown
from frplatform.signin import SignIn, TooMany, Verdict, clean_address
from tests.conftest import StandIn
from tests.test_pages import words

TEXT = "\nHe grabbed <my> arm.\nThen he left."
ME = "ann@example.org"


class Clock:
    def __init__(self) -> None:
        self.time = 1_000_000.0

    def __call__(self) -> float:
        return self.time


class Post:
    """A mail server that keeps what it gets."""

    def __init__(self) -> None:
        self.sent: list[tuple[str | None, str]] = []
        self.problem: MailDown | None = None

    def send(self, to: str | None, code: str) -> None:
        if self.problem:
            raise self.problem
        self.sent.append((to, code))


@pytest.fixture()
def clock() -> Clock:
    return Clock()


@pytest.fixture()
def post() -> Post:
    return Post()


@pytest.fixture()
def config(tmp_path: Path) -> Config:
    return Config(data_dir=tmp_path, url="https://report.example.org",
                  email=Mail("mail.example.org", "no-reply@example.org"))


@pytest.fixture()
def site(config: Config, daemon: StandIn, post: Post, clock: Clock) -> Flask:
    return create_app(config, daemon, post, SignIn(config.data_dir, clock))


@pytest.fixture()
def browser(site: Flask) -> FlaskClient:
    return new_browser(site)


def new_browser(site: Flask, ip: str = "192.0.2.1") -> FlaskClient:
    client = site.test_client()
    client.environ_base.update({"wsgi.url_scheme": "https", "REMOTE_ADDR": ip})
    return client


def ask(browser: FlaskClient, email: str = ME) -> TestResponse:
    return browser.post("/code", data={"text": TEXT, "names": "separate", "email": email})


def enter(browser: FlaskClient, code: str) -> TestResponse:
    return browser.post("/sign-in", data={"text": TEXT, "names": "separate", "email": ME, "code": code})


def submit(browser: FlaskClient) -> TestResponse:
    return browser.post("/reports", data={"text": TEXT, "names": "separate"})


def wrong(code: str) -> str:
    return f"{(int(code) + 1) % 10**8:08}"


def keeps_the_text(answer: TestResponse) -> bool:
    page = answer.get_data(as_text=True)
    return "<textarea" in page and "\n\nHe grabbed &lt;my&gt; arm.\nThen he left.</textarea>" in page and (
        'name="names" value="separate"' in page)


# -- the way through ----------------------------------------------------------------


def test_the_wall_is_at_submitting_not_at_the_door(browser: FlaskClient, daemon: StandIn, post: Post) -> None:
    assert "mail you a code" in words(browser.get("/write"))
    wall = submit(browser)
    assert "Your email address" in words(wall) and keeps_the_text(wall)
    asked = ask(browser)
    assert "Type the code" in words(asked) and keeps_the_text(asked)
    assert daemon.sent == []
    [(to, code)] = post.sent
    assert to == ME and re.fullmatch(r"\d{8}", code)
    assert code not in asked.get_data(as_text=True)
    done = enter(browser, f" {code[:4]} {code[4:]} ")
    assert done.status_code == 303 and done.location.startswith("/r/")
    assert daemon.sent == [(TEXT, "separate")]
    # From now on there is no wall
    assert submit(browser).status_code == 303
    assert ME in words(browser.get("/"))


def test_the_cookies(browser: FlaskClient, post: Post) -> None:
    challenge = ask(browser).headers["Set-Cookie"]
    told, session, dropped = enter(browser, post.sent[0][1]).headers.getlist("Set-Cookie")
    assert challenge.startswith("__Host-challenge=") and session.startswith("__Host-session=")
    assert told.startswith("__Host-told=1;") and dropped.startswith("__Host-challenge=;")
    for cookie in (challenge, session, told):
        assert all(part in cookie for part in ("Secure", "HttpOnly", "SameSite=Strict", "Path=/"))
    for cookie in (session, told):
        assert "Max-Age" not in cookie and "Expires" not in cookie  # It ends with the browser


def test_a_reference_needs_no_login(site: Flask, browser: FlaskClient, post: Post) -> None:
    ask(browser)
    address = enter(browser, post.sent[0][1]).location
    stranger = new_browser(site)
    page = stranger.get(address)
    assert "He grabbed Reporter." in words(page)
    assert f"https://report.example.org{address}" in words(page)
    assert ME not in page.get_data(as_text=True)


def test_a_revision_passes_the_wall_too(site: Flask, browser: FlaskClient, post: Post) -> None:
    ask(browser)
    address = enter(browser, post.sent[0][1]).location
    form = {"text": "He held my arm.", "names": "keep", "revises": address.removeprefix("/r/")}
    other = new_browser(site)
    wall = other.post("/reports", data=form)
    assert "Your email address" in words(wall)
    assert f'name="revises" value="{form["revises"]}"' in wall.get_data(as_text=True)
    asked = other.post("/code", data={**form, "email": ME})
    assert f'name="revises" value="{form["revises"]}"' in asked.get_data(as_text=True)
    assert other.post("/sign-in", data={**form, "code": post.sent[1][1]}).location == address
    assert "Version 2 of 2" in words(other.get(address))


def test_back_to_the_text(browser: FlaskClient) -> None:
    page = browser.post("/write", data={"text": TEXT, "names": "separate"}).get_data(as_text=True)
    assert "\n\nHe grabbed &lt;my&gt; arm." in page and 'name="names" value="separate"' in page


def test_the_text_survives_a_daemon_that_is_away(browser: FlaskClient, post: Post, daemon: StandIn) -> None:
    ask(browser)
    daemon.problem = DaemonDown("away")
    answer = enter(browser, post.sent[0][1])
    assert answer.status_code == 503
    assert "He grabbed &lt;my&gt; arm." in answer.get_data(as_text=True)
    assert ME in words(answer)
    daemon.problem = None
    assert submit(browser).status_code == 303  # Signed in all the same


def test_a_second_click_makes_no_trouble(browser: FlaskClient, post: Post) -> None:
    ask(browser)
    assert enter(browser, post.sent[0][1]).status_code == 303
    assert enter(browser, post.sent[0][1]).status_code == 303
    assert ask(browser).status_code == 303
    assert len(post.sent) == 1


# -- codes --------------------------------------------------------------------------


def test_a_code_works_once(site: Flask, browser: FlaskClient, post: Post) -> None:
    ask(browser)
    challenge = browser.get_cookie("__Host-challenge")
    assert challenge
    enter(browser, post.sent[0][1])
    other = new_browser(site)
    other.set_cookie("__Host-challenge", challenge.value, secure=True)
    assert "no longer be used" in words(enter(other, post.sent[0][1]))


def test_a_code_works_only_in_the_browser_that_asked(site: Flask, browser: FlaskClient, post: Post) -> None:
    ask(browser)
    other = new_browser(site)
    assert enter(other, post.sent[0][1]).status_code == 422
    ask(other, "eve@example.org")
    assert enter(other, post.sent[0][1]).status_code == 422
    assert enter(browser, post.sent[0][1]).status_code == 303


def test_a_code_ends_after_ten_minutes(browser: FlaskClient, post: Post, clock: Clock) -> None:
    ask(browser)
    clock.time += 10 * 60
    answer = enter(browser, post.sent[0][1])
    assert "no longer be used" in words(answer) and keeps_the_text(answer)


def test_five_tries(browser: FlaskClient, post: Post, daemon: StandIn) -> None:
    ask(browser)
    code = post.sent[0][1]
    for _ in range(4):
        answer = enter(browser, wrong(code))
        assert "not the code we sent" in words(answer) and keeps_the_text(answer)
    assert "no longer be used" in words(enter(browser, wrong(code)))
    assert "no longer be used" in words(enter(browser, code))
    assert daemon.sent == []


def test_tries_at_the_same_moment_all_count(tmp_path: Path) -> None:
    signin = SignIn(tmp_path)
    asked = signin.ask(ME, None)
    verdicts: list[Verdict] = []
    threads = [threading.Thread(target=lambda: verdicts.append(signin.check(asked.challenge, wrong(asked.code))[0]))
               for _ in range(20)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert verdicts.count(Verdict.WRONG) == 4 and verdicts.count(Verdict.OVER) == 16


# -- limits, and what they must not tell --------------------------------------------


def test_nobody_learns_that_an_address_had_enough_codes(site: Flask, post: Post, clock: Clock) -> None:
    """Else one could find out who uses this site."""
    answers = [ask(new_browser(site)) for _ in range(7)]
    assert [to for to, _ in post.sent] == [ME] * 5 + [None] * 2  # The server is asked, nothing is sent
    assert len({(a.status_code, a.get_data(as_text=True)) for a in answers}) == 1
    clock.time += 3600
    ask(new_browser(site))
    assert post.sent[-1][0] == ME


def test_ten_codes_a_day(tmp_path: Path, clock: Clock) -> None:
    signin = SignIn(tmp_path, clock)
    sent = 0
    for _ in range(20):
        sent += signin.ask(ME, None).send
        clock.time += 3600
    assert sent == 10


def test_spellings_of_one_mailbox_count_together(tmp_path: Path) -> None:
    signin = SignIn(tmp_path)
    sent = [signin.ask(a, None).send for a in (ME, "ANN@example.org", "ann+1@example.org", "ann+2@example.org", ME, ME)]
    assert sent == [True] * 5 + [False]


@pytest.mark.parametrize(("ips", "too_many"), [
    (["192.0.2.1"] * 20 + ["192.0.2.1"], True), (["192.0.2.1"] * 20 + ["192.0.2.2"], False),
    ([f"2001:db8::{i:x}" for i in range(21)], True),
])
def test_twenty_codes_for_one_connection(tmp_path: Path, ips: list[str], too_many: bool) -> None:
    signin = SignIn(tmp_path)
    for i, ip in enumerate(ips[:-1]):
        signin.ask(f"a{i}@example.org", ip)
    if too_many:
        with pytest.raises(TooMany):
            signin.ask("z@example.org", ips[-1])
    else:
        signin.ask("z@example.org", ips[-1])


def test_the_limits_are_told_plainly(site: Flask, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(rules, "PER_CLIENT_HOUR", 1)
    ask(new_browser(site))
    answer = ask(new_browser(site), "bob@example.org")
    assert answer.status_code == 429 and "try again in an hour" in words(answer) and keeps_the_text(answer)
    monkeypatch.setattr(rules, "ALL_HOUR", 1)
    answer = ask(new_browser(site, "192.0.2.9"), "bob@example.org")
    assert answer.status_code == 503 and "cannot send a code right now" in words(answer)


def test_only_the_proxy_says_who_asks(config: Config, daemon: StandIn, post: Post) -> None:
    """Through the real web server. Else a visitor could write a new address into each request."""

    def codes(settings: Config) -> list[int]:
        app = create_app(settings, daemon, post, SignIn(config.data_dir))
        server = create_server(app, host="127.0.0.1", port=0, **_proxy(settings))
        port = server.socket.getsockname()[1]  # type: ignore[union-attr]
        thread = threading.Thread(target=server.run, daemon=True)
        thread.start()
        statuses = []
        for i in range(21):
            data = urllib.parse.urlencode({"text": "x", "email": f"p{i}@example.org"}).encode()
            request = urllib.request.Request(f"http://127.0.0.1:{port}/code", data=data,
                                             headers={"X-Forwarded-For": f"203.0.113.{i}, 198.51.100.7"})
            try:
                with urllib.request.urlopen(request) as answer:
                    statuses.append(answer.status)
            except urllib.error.HTTPError as e:
                statuses.append(e.code)
        # Not close(): a worker that is still busy would write its wake-up byte into whichever file
        # got the number of the closed pipe, for example the database
        server.task_dispatcher.shutdown()
        return statuses

    assert codes(config) == [200] * 20 + [429]  # The proxy adds the last address. The first is the visitor's own claim
    with sqlite3.connect(config.data_dir / "signin.sqlite") as db:
        assert db.execute("SELECT DISTINCT client FROM codes").fetchall() == [("198.51.100.7",)]
        db.execute("DELETE FROM codes")
    codes(replace(config, proxy="192.0.2.50"))
    with sqlite3.connect(config.data_dir / "signin.sqlite") as db:
        assert db.execute("SELECT DISTINCT client FROM codes").fetchall() == [("127.0.0.1",)]


# -- mail ---------------------------------------------------------------------------


@pytest.mark.parametrize(("problem", "status", "said"), [
    (MailDown(), 503, "cannot send a code right now"), (AddressRefused(), 422, "cannot send to this address"),
])
def test_no_mail(browser: FlaskClient, post: Post, problem: MailDown, status: int, said: str) -> None:
    post.problem = problem
    for _ in range(6):  # A server that is down does not use up the address
        answer = ask(browser)
        assert answer.status_code == status and said in words(answer) and keeps_the_text(answer)
    post.problem = None
    ask(browser)
    assert post.sent[0][0] == ME


@pytest.mark.parametrize("text", ["", "ann", "ann@", "@x.org", "a@b@c.org", "a b@x.org", "a@x.org\nBcc: b@x.org",
                                  "a@x.org,b@x.org", "<a@x.org>", "a" * 65 + "@x.org", "a@" + "x." * 130 + "org"])
def test_not_an_address(browser: FlaskClient, post: Post, text: str) -> None:
    answer = ask(browser, text)
    assert answer.status_code == 422 and keeps_the_text(answer)
    assert post.sent == []


def test_addresses() -> None:
    assert clean_address(" Ann.O'Neil+x@mail.example.org ") == "Ann.O'Neil+x@mail.example.org"


# -- sessions -----------------------------------------------------------------------


@pytest.fixture()
def signed_in(browser: FlaskClient, post: Post) -> FlaskClient:
    ask(browser)
    assert enter(browser, post.sent[0][1]).status_code == 303
    return browser


def is_in(browser: FlaskClient) -> bool:
    return submit(browser).status_code == 303


def test_a_session_ends_after_thirty_quiet_minutes(signed_in: FlaskClient, clock: Clock) -> None:
    clock.time += 30 * 60
    answer = submit(signed_in)
    assert "Your email address" in words(answer) and keeps_the_text(answer)


def test_writing_keeps_a_session_but_not_for_ever(signed_in: FlaskClient, clock: Clock) -> None:
    for _ in range(28):
        clock.time += 25 * 60
        assert signed_in.post("/session").status_code == 204
    assert is_in(signed_in)
    clock.time += 21 * 60  # 12 hours and one minute
    assert not is_in(signed_in)


def test_the_waiting_page_alone_keeps_no_session(signed_in: FlaskClient, clock: Clock, daemon: StandIn) -> None:
    daemon.status = "running"
    address = submit(signed_in).location
    for _ in range(3):
        clock.time += 10 * 60
        assert signed_in.get(f"{address}/1/progress").status_code == 200
    assert not is_in(signed_in)


def test_signing_out_ends_the_session_for_the_server_too(site: Flask, signed_in: FlaskClient) -> None:
    session = signed_in.get_cookie("__Host-session")
    assert session
    assert signed_in.post("/sign-out").status_code == 303
    assert signed_in.get_cookie("__Host-session") is None
    thief = new_browser(site)
    thief.set_cookie("__Host-session", session.value, secure=True)
    assert not is_in(thief)


@pytest.mark.parametrize("path", ["/reports", "/code", "/sign-in", "/sign-out", "/session", "/"])
def test_no_other_site_can_send_a_form_here(signed_in: FlaskClient, daemon: StandIn, path: str) -> None:
    before = len(daemon.sent)
    for origin in ("cross-site", "same-site"):
        assert signed_in.post(path, data={"text": "x"}, headers={"Sec-Fetch-Site": origin}).status_code == 403
    assert len(daemon.sent) == before
    assert is_in(signed_in)


# -- what is kept -------------------------------------------------------------------


def test_no_secret_is_stored_or_logged(browser: FlaskClient, post: Post, tmp_path: Path,
                                       caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.DEBUG)
    ask(browser)
    code = post.sent[0][1]
    challenge = browser.get_cookie("__Host-challenge")
    reference = enter(browser, code).location.removeprefix("/r/")
    session = browser.get_cookie("__Host-session")
    assert challenge and session
    kept = b"".join(f.read_bytes() for f in tmp_path.iterdir())
    for secret in (code, challenge.value, session.value, reference, "grabbed"):
        assert secret.encode() not in kept and secret not in caplog.text
    assert ME not in caplog.text
    assert ME.encode() not in (tmp_path / "references.sqlite").read_bytes()


def test_addresses_are_forgotten_after_a_day(browser: FlaskClient, signed_in: FlaskClient, tmp_path: Path,
                                             clock: Clock) -> None:
    file = tmp_path / "signin.sqlite"
    assert b"example.org" in file.read_bytes()
    clock.time += 24 * 3600
    SignIn(tmp_path, clock)
    assert b"example.org" not in file.read_bytes()


def test_without_login_there_is_nothing_to_sign_in_to(client: FlaskClient) -> None:
    assert "without login" in words(client.get("/"))
    assert client.post("/code", data={"email": ME}).status_code == 404
    assert client.post("/sign-in", data={"code": "1"}).status_code == 404
