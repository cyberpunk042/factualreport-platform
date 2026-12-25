"""Send a code by email, over the operator's own mail server."""

from __future__ import annotations

import logging
import smtplib
import ssl
from email.message import EmailMessage
from email.utils import formatdate, make_msgid, parseaddr
from typing import Protocol

from frplatform.config import Mail

log = logging.getLogger("frplatform")
SECONDS = 10


class MailDown(RuntimeError):
    """The mail server did not take the message."""


class AddressRefused(MailDown):
    """The mail server works, but does not take this address."""


class Mailer(Protocol):
    """What the app needs of a mail server."""

    def send(self, to: str | None, code: str) -> None: ...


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
        """It says nothing of a report: others may see the mailbox."""
        message = EmailMessage()
        message["From"] = self._mail.sender
        message["To"] = to
        message["Subject"] = "Your sign-in code"
        message["Date"] = formatdate()
        message["Message-ID"] = make_msgid(domain=parseaddr(self._mail.sender)[1].rpartition("@")[2])
        message["Auto-Submitted"] = "auto-generated"
        message.set_content(
            f"Your code is {code[:4]} {code[4:]}\n\n"
            f"Type it on the page where you asked for it, at {self._site}\n"
            "It works once, for 10 minutes. We never ask for it in any other place, so give it to nobody.\n\n"
            "If you did not ask for a code, you can ignore this message.\n"
        )
        return message
