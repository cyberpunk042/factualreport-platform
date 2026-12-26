"""Send a code by email: with Resend, or over a mail server."""

from __future__ import annotations

import http.client
import json
import logging
import smtplib
import ssl
from collections.abc import Callable
from email.message import EmailMessage
from email.utils import formatdate, make_msgid, parseaddr
from typing import Protocol

from frplatform.config import Mail, Resend

log = logging.getLogger("frplatform")
SECONDS = 10


class MailDown(RuntimeError):
    """The mail server did not take the message."""


class AddressRefused(MailDown):
    """The mail server works, but does not take this address."""


class Mailer(Protocol):
    """What the app needs of whoever sends the mail."""

    def send(self, to: str | None, code: str) -> None: ...


def mailer_for(mail: Mail | Resend, site: str) -> SmtpMailer | ResendMailer:
    """The one that the settings name."""
    return ResendMailer(mail, site) if isinstance(mail, Resend) else SmtpMailer(mail, site)


def _code_text(code: str, site: str) -> str:
    """It says nothing of a report: others may see the mailbox."""
    return (
        f"Your code is {code[:4]} {code[4:]}\n\n"
        f"Type it on the page where you asked for it, at {site}\n"
        "It works once, for 10 minutes. We never ask for it in any other place, so give it to nobody.\n\n"
        "If you did not ask for a code, you can ignore this message.\n"
    )


CODE_SUBJECT = "Your sign-in code"
TEST_SUBJECT = "Test: FactualReport can send mail"


def _test_text(site: str) -> str:
    return f"This server sends the sign-in codes for {site}\n"


class ResendRefused(RuntimeError):
    """Resend took the request and said no."""

    def __init__(self, status: int, name: str, message: str) -> None:
        super().__init__(f"Resend says: {message or name or status}")
        self.status = status
        self.name = name
        self.message = message


class ResendMailer:
    """One request for each message, to https://api.resend.com/emails."""

    def __init__(self, resend: Resend, site: str, connect: Callable[[], http.client.HTTPConnection] | None = None
                 ) -> None:
        self._resend = resend
        self._site = site
        self._connect = connect or (lambda: http.client.HTTPSConnection("api.resend.com", timeout=SECONDS))

    def send(self, to: str | None, code: str) -> None:
        """Send the code. Without an address, ask all the same, for nobody: see `SmtpMailer.send`."""
        try:
            self._ask([to] if to else [], CODE_SUBJECT, _code_text(code, self._site))
        except ResendRefused as e:
            if to is None and e.status == 422:
                return  # It has read the request, and there was nobody to send it to
            # Never the message: it can hold the address
            log.error("No code was sent: Resend answers %d %s", e.status, e.name)
            if e.status == 422 and "`to`" in e.message:
                raise AddressRefused from None
            raise MailDown from None
        except (OSError, http.client.HTTPException) as e:
            log.error("No code was sent: %s", type(e).__name__)
            raise MailDown from None

    def try_out(self, to: str) -> None:
        """Send a test message. Unlike `send`, it lets the words of Resend through."""
        self._ask([to], TEST_SUBJECT, _test_text(self._site))

    def _ask(self, to: list[str], subject: str, text: str) -> None:
        connection = self._connect()
        try:
            connection.request("POST", "/emails", json.dumps({
                "from": self._resend.sender, "to": to, "subject": subject, "text": text,
                "headers": {"Auto-Submitted": "auto-generated"},
            }), {
                "Authorization": f"Bearer {self._resend.key}", "Content-Type": "application/json",
                "User-Agent": "FactualReport",  # Without one, Resend answers 403
            })
            answer = connection.getresponse()
            body = answer.read(100_000)
        finally:
            connection.close()
        if answer.status >= 300:
            try:
                said = json.loads(body)
            except ValueError:
                said = None
            said = said if isinstance(said, dict) else {}
            raise ResendRefused(answer.status, str(said.get("name", "")), str(said.get("message", "")))


class SmtpMailer:
    """One connection for each message: there are few, and none then dies unnoticed."""

    def __init__(self, mail: Mail, site: str) -> None:
        self._mail = mail
        self._site = site

    def send(self, to: str | None, code: str) -> None:
        """Send the code. Without an address, do all but that.

        The second case is for an address that has had enough codes. The person who asks must not
        see a difference, so the server is asked all the same.
        """
        try:
            with self._connect() as server:
                if self._mail.user:
                    server.login(self._mail.user, self._mail.password)
                if to is None:
                    server.noop()
                else:
                    server.send_message(self._message(to, code), parseaddr(self._mail.sender)[1], [to])
        except (OSError, smtplib.SMTPException) as e:
            # Never the text of the error: it can hold the address
            log.error("No code was sent: %s %s", type(e).__name__, getattr(e, "smtp_code", ""))
            if isinstance(e, smtplib.SMTPRecipientsRefused) and all(c >= 500 for c, _ in e.recipients.values()):
                raise AddressRefused from None
            raise MailDown from None

    def try_out(self, to: str) -> None:
        """Send a test message. Unlike `send`, it lets the mail server's own words through."""
        message = self._letter(to, TEST_SUBJECT)
        message.set_content(_test_text(self._site))
        with self._connect() as server:
            if self._mail.user:
                server.login(self._mail.user, self._mail.password)
            server.send_message(message, parseaddr(self._mail.sender)[1], [to])

    def _connect(self) -> smtplib.SMTP:
        mail = self._mail
        if mail.security == "tls":
            return smtplib.SMTP_SSL(mail.server, mail.port, timeout=SECONDS, context=ssl.create_default_context())
        server = smtplib.SMTP(mail.server, mail.port, timeout=SECONDS)
        if mail.security == "starttls":
            try:
                server.starttls(context=ssl.create_default_context())
            except BaseException:
                server.close()
                raise
        return server

    def _message(self, to: str, code: str) -> EmailMessage:
        message = self._letter(to, CODE_SUBJECT)
        message.set_content(_code_text(code, self._site))
        return message

    def _letter(self, to: str, subject: str) -> EmailMessage:
        message = EmailMessage()
        message["From"] = self._mail.sender
        message["To"] = to
        message["Subject"] = subject
        message["Date"] = formatdate()
        message["Message-ID"] = make_msgid(domain=parseaddr(self._mail.sender)[1].rpartition("@")[2])
        message["Auto-Submitted"] = "auto-generated"
        return message
