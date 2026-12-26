"""The codes travel over Resend's web API. A server of our own stands in for it, and answers as it does."""

from __future__ import annotations

import http.client
import json
import logging
import threading
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

import pytest

from frplatform import check as checking
from frplatform.check import Failed, _mail
from frplatform.config import Config, Resend
from frplatform.mail import AddressRefused, MailDown, ResendMailer, mailer_for

SITE = "https://report.example.org"
RESEND = Resend("re_secret", "Site <no-reply@example.org>")


class Api:
    """What the stand-in got, and what it shall answer."""

    def __init__(self) -> None:
        self.got: list[tuple[str, dict[str, str], dict[str, Any]]] = []
        self.answer: tuple[int, bytes] | None = None
        self.port = 0

    def reply(self, body: dict[str, Any]) -> tuple[int, bytes]:
        if self.answer:
            return self.answer
        if not body["to"] or "@" not in body["to"][0]:
            return 422, json.dumps({"statusCode": 422, "name": "validation_error",
                                    "message": f"Invalid `to` field: {body['to']}"}).encode()
        return 200, b'{"id": "49a3999c-0ce1-4ea6-ab68-afcd6dc2e794"}'

    def mailer(self) -> ResendMailer:
        return ResendMailer(RESEND, SITE, lambda: http.client.HTTPConnection("127.0.0.1", self.port, timeout=5))


@pytest.fixture()
def api() -> Iterator[Api]:
    state = Api()

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self) -> None:  # noqa: N802
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            state.got.append((self.path, dict(self.headers), body))
            status, answer = state.reply(body)
            self.send_response(status)
            self.send_header("Content-Length", str(len(answer)))
            self.end_headers()
            self.wfile.write(answer)

        def log_message(self, *_: Any) -> None: ...

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    state.port = server.server_port
    thread = threading.Thread(target=server.serve_forever)
    thread.start()
    yield state
    server.shutdown()
    thread.join()
    server.server_close()


def test_a_code_is_sent(api: Api) -> None:
    api.mailer().send("me@example.org", "12345678")
    [(path, headers, body)] = api.got
    assert path == "/emails" and headers["Authorization"] == "Bearer re_secret" and headers["User-Agent"]
    assert body["to"] == ["me@example.org"] and body["from"] == RESEND.sender and "1234 5678" in body["text"]
    assert "html" not in body and "12345678" not in body["subject"]


def test_nobody_gets_nothing_but_the_same_way(api: Api) -> None:
    api.mailer().send(None, "12345678")
    assert api.got[0][2]["to"] == []


def test_a_wrong_address_is_told_and_not_logged(api: Api, caplog: pytest.LogCaptureFixture) -> None:
    with caplog.at_level(logging.INFO), pytest.raises(AddressRefused):
        api.mailer().send("me-at-example", "12345678")
    assert "422 validation_error" in caplog.text and "me-at" not in caplog.text


@pytest.mark.parametrize(("status", "body"), [
    (403, b'{"name": "validation_error", "message": "The example.org domain is not verified."}'),
    (422, b'{"name": "validation_error", "message": "Invalid `from` field."}'),  # Our fault, not the visitor's
    (429, b'{"name": "daily_quota_exceeded", "message": "x"}'), (500, b"<html>"), (403, b"[]"), (301, b""),
])
@pytest.mark.parametrize("to", ["me@example.org", None])
def test_anything_else_is_our_problem(api: Api, status: int, body: bytes, to: str | None) -> None:
    api.answer = status, body
    if to is None and status == 422:
        return
    with pytest.raises(MailDown) as caught:
        api.mailer().send(to, "12345678")
    assert not isinstance(caught.value, AddressRefused)


def test_no_connection(api: Api) -> None:
    mailer = ResendMailer(RESEND, SITE, lambda: http.client.HTTPConnection("127.0.0.1", 1, timeout=1))
    with pytest.raises(MailDown):
        mailer.send("me@example.org", "12345678")


def test_the_check_says_what_resend_says(api: Api, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(checking, "mailer_for", lambda *_: api.mailer())
    config = Config(url=SITE, email=RESEND)
    assert _mail(config, "me@example.org").startswith("Resend took a message")
    api.answer = 403, b'{"name": "validation_error", "message": "The example.org domain is not verified."}'
    with pytest.raises(Failed, match="domain is not verified"):
        _mail(config, "me@example.org")


def test_the_settings_choose(api: Api) -> None:
    mailer = mailer_for(RESEND, SITE)
    assert isinstance(mailer, ResendMailer)
    connection = mailer._connect()
    assert isinstance(connection, http.client.HTTPSConnection) and connection.host == "api.resend.com"
