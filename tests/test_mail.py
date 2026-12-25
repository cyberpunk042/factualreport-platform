"""The codes travel over a real SMTP server, with TLS and a login."""

from __future__ import annotations

import logging
import socket
import ssl
from collections.abc import Iterator
from email import message_from_bytes
from email.message import Message
from pathlib import Path
from typing import Any

import pytest
import trustme
from aiosmtpd.controller import Controller
from aiosmtpd.smtp import AuthResult, Envelope, LoginPassword

from frplatform.config import Mail
from frplatform.mail import AddressRefused, MailDown, SmtpMailer

SITE = "https://report.example.org"


class Box:
    def __init__(self) -> None:
        self.mails: list[tuple[list[str], Message]] = []
        self.logins = 0

    async def handle_RCPT(self, _s: Any, _session: Any, envelope: Envelope, address: str, _o: Any) -> str:  # noqa: N802
        if address.startswith("nobody"):
            return "550 No such user"
        if address.startswith("later"):
            return "451 Try again later"
        envelope.rcpt_tos.append(address)
        return "250 OK"

    # In both ways the server takes nothing before TLS is up, so what arrives here was encrypted
    async def handle_DATA(self, _server: Any, _session: Any, envelope: Envelope) -> str:  # noqa: N802
        assert isinstance(envelope.content, bytes)
        self.mails.append((envelope.rcpt_tos, message_from_bytes(envelope.content)))
        return "250 OK"

    def login(self, _server: Any, _session: Any, _envelope: Any, _mechanism: str, data: Any) -> AuthResult:
        self.logins += 1
        assert isinstance(data, LoginPassword)
        right = data.login == b"site" and data.password == b"secret-word"
        return AuthResult(success=right, handled=right)  # Not handled: the server itself says 535


@pytest.fixture()
def authority(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> trustme.CA:
    ca = trustme.CA()
    ca.cert_pem.write_to_path(tmp_path / "ca.pem")
    monkeypatch.setenv("SSL_CERT_FILE", str(tmp_path / "ca.pem"))
    return ca


@pytest.fixture(params=["starttls", "tls"])
def server(request: pytest.FixtureRequest, authority: trustme.CA) -> Iterator[tuple[Box, Mail]]:
    context = ssl.create_default_context(ssl.Purpose.CLIENT_AUTH)
    authority.issue_cert("localhost").configure_cert(context)
    box = Box()
    kind: dict[str, Any] = {"ssl_context": context} if request.param == "tls" else {
        "tls_context": context, "require_starttls": True}
    with socket.create_server(("localhost", 0)) as free:
        port = free.getsockname()[1]
    controller = Controller(box, hostname="localhost", port=port, authenticator=box.login, auth_required=True,
                            auth_require_tls=request.param == "starttls", **kind)
    controller.start()
    yield box, Mail("localhost", "Site <no-reply@example.org>", port, request.param, "site", "secret-word")
    controller.stop()


def test_a_code_arrives(server: tuple[Box, Mail]) -> None:
    box, mail = server
    SmtpMailer(mail, SITE).send("ann@example.org", "01234567")
    [(to, message)] = box.mails
    assert to == ["ann@example.org"]
    assert message["From"] == "Site <no-reply@example.org>" and message["To"] == "ann@example.org"
    text = message.get_payload(decode=True)
    assert isinstance(text, bytes)
    assert b"0123 4567" in text and SITE.encode() in text
    assert "0123" not in message["Subject"]  # It would stand on a locked phone
    assert b"account" not in text and b"happened" not in text


def test_no_address_no_mail_but_the_same_way(server: tuple[Box, Mail]) -> None:
    box, mail = server
    SmtpMailer(mail, SITE).send(None, "01234567")
    assert box.logins == 1 and box.mails == []


def test_an_address_that_is_refused(server: tuple[Box, Mail], caplog: pytest.LogCaptureFixture) -> None:
    box, mail = server
    with pytest.raises(AddressRefused):
        SmtpMailer(mail, SITE).send("nobody@example.org", "01234567")
    with pytest.raises(MailDown) as later:
        SmtpMailer(mail, SITE).send("later@example.org", "01234567")
    assert not isinstance(later.value, AddressRefused)
    assert "example.org" not in caplog.text and "01234567" not in caplog.text
    assert "No code was sent" in caplog.text


def test_a_wrong_password(server: tuple[Box, Mail], caplog: pytest.LogCaptureFixture) -> None:
    box, mail = server
    caplog.set_level(logging.DEBUG, "frplatform")
    with pytest.raises(MailDown):
        SmtpMailer(Mail(mail.server, mail.sender, mail.port, mail.security, "site", "other-word"), SITE).send(
            "ann@example.org", "01234567")
    assert "SMTPAuthenticationError 535" in caplog.text and "other-word" not in caplog.text


def test_a_server_that_is_not_who_it_says(server: tuple[Box, Mail], monkeypatch: pytest.MonkeyPatch,
                                          tmp_path: Path) -> None:
    box, mail = server
    trustme.CA().cert_pem.write_to_path(tmp_path / "other.pem")
    monkeypatch.setenv("SSL_CERT_FILE", str(tmp_path / "other.pem"))
    with pytest.raises(MailDown):
        SmtpMailer(mail, SITE).send("ann@example.org", "01234567")
    assert box.logins == 0 and box.mails == []  # It learned neither the password nor the code


def test_no_server() -> None:
    with pytest.raises(MailDown):
        SmtpMailer(Mail("localhost", "no-reply@example.org", 1, "none"), SITE).send("ann@example.org", "01234567")
