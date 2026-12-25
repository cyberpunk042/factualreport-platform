"""Codes and sessions (SDD-003 §5).

A code proves that a person reads the mail of an address. It opens submitting and nothing else:
a report is opened by its reference alone.

The browser that asks for a code gets a random challenge. The code counts only together with it, so
a code from one browser is worthless in another. Neither challenges, codes nor session tokens are
stored, only what is needed to recognise them.
"""

from __future__ import annotations

import hashlib
import hmac
import ipaddress
import re
import secrets
import sqlite3
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from enum import Enum
from pathlib import Path

CODE_SECONDS = 10 * 60
TRIES = 5
IDLE_SECONDS = 30 * 60
SESSION_SECONDS = 12 * 3600

HOUR, DAY = 3600, 86400
PER_ADDRESS_HOUR = 5
PER_ADDRESS_DAY = 10
PER_CLIENT_HOUR = 20
ALL_HOUR = 300

_ADDRESS = re.compile(r"[A-Za-z0-9.!#$%&'*+/=?^_`{|}~-]{1,64}@(?:[A-Za-z0-9-]{1,63}\.)*[A-Za-z0-9-]{1,63}")


class Verdict(Enum):
    """What became of a typed code."""

    RIGHT = "right"
    WRONG = "wrong"
    OVER = "over"  # Used, too old, tried too often, or asked for in another browser


class TooMany(RuntimeError):
    """No more codes for now."""

    def __init__(self, *, client: bool) -> None:
        super().__init__("client" if client else "all")
        self.client = client


@dataclass(frozen=True)
class Asked:
    """A new code."""

    challenge: str
    code: str
    send: bool  # False: the address has had enough. The person who asks is not told


def clean_address(text: str) -> str | None:
    """The address as it is sent to, or None if it cannot be one."""
    text = text.strip()
    return text if len(text) <= 254 and _ADDRESS.fullmatch(text) else None


class SignIn:
    """A small SQLite file. Deleting it, while the app is stopped, signs everybody out."""

    def __init__(self, data_dir: Path, now: Callable[[], float] = time.time) -> None:
        data_dir.mkdir(parents=True, exist_ok=True, mode=0o700)
        self._file = data_dir / "signin.sqlite"
        self._now = now
        with self._open() as db:
            db.execute(
                "CREATE TABLE IF NOT EXISTS codes (challenge TEXT PRIMARY KEY, proof TEXT NOT NULL, "
                "address TEXT NOT NULL, mailbox TEXT NOT NULL, client TEXT, asked_at REAL NOT NULL, "
                "sent INTEGER NOT NULL, tries INTEGER NOT NULL DEFAULT 0, used INTEGER NOT NULL DEFAULT 0)"
            )
            db.execute(
                "CREATE TABLE IF NOT EXISTS sessions (token TEXT PRIMARY KEY, address TEXT NOT NULL, "
                "began_at REAL NOT NULL, seen_at REAL NOT NULL)"
            )
        self.purge()

    @contextmanager
    def _open(self) -> Iterator[sqlite3.Connection]:
        db = sqlite3.connect(self._file, timeout=10, isolation_level=None)
        try:
            db.execute("PRAGMA secure_delete = ON")
            db.execute("BEGIN IMMEDIATE")  # Two requests at once must not both count the same try
            with db:
                yield db
        finally:
            db.close()

    def purge(self) -> None:
        """Forget what no longer counts, with the addresses in it."""
        now = self._now()
        with self._open() as db:
            db.execute("DELETE FROM codes WHERE asked_at <= ?", (now - DAY,))
            db.execute("DELETE FROM sessions WHERE seen_at <= ? OR began_at <= ?",
                       (now - IDLE_SECONDS, now - SESSION_SECONDS))

    # -- codes ----------------------------------------------------------------------

    def ask(self, address: str, client: str | None) -> Asked:
        """A new code for an address. ``client`` is None if it is not known who asks."""
        now, mailbox, network = self._now(), _mailbox(address), _network(client)

        with self._open() as db:
            def count(where: str, value: str | int | None, seconds: int) -> int:
                row = db.execute(f"SELECT COUNT(*) FROM codes WHERE {where} = ? AND asked_at > ?",  # noqa: S608
                                 (value, now - seconds)).fetchone()
                return int(row[0])

            if network is not None and count("client", network, HOUR) >= PER_CLIENT_HOUR:
                raise TooMany(client=True)
            if count("sent", 1, HOUR) >= ALL_HOUR:
                raise TooMany(client=False)
            send = (count("sent = 1 AND mailbox", mailbox, HOUR) < PER_ADDRESS_HOUR
                    and count("sent = 1 AND mailbox", mailbox, DAY) < PER_ADDRESS_DAY)
            asked = Asked(secrets.token_urlsafe(24), f"{secrets.randbelow(10**8):08}", send)
            db.execute(
                "INSERT INTO codes (challenge, proof, address, mailbox, client, asked_at, sent) "
                "VALUES (?, ?, ?, ?, ?, ?, ?)",
                (_fingerprint(asked.challenge), _proof(asked.challenge, asked.code), address, mailbox, network,
                 now, int(send)),
            )
        return asked

    def forget(self, challenge: str) -> None:
        """The code never left: it must not count against the address."""
        with self._open() as db:
            db.execute("DELETE FROM codes WHERE challenge = ?", (_fingerprint(challenge),))

    def check(self, challenge: str, typed: str) -> tuple[Verdict, str]:
        """Try a code. If it is right, the second value is the token of a new session."""
        code = re.sub(r"[^0-9]", "", typed)
        now, key = self._now(), _fingerprint(challenge)
        with self._open() as db:
            row = db.execute(
                "SELECT proof, address, tries FROM codes WHERE challenge = ? AND used = 0 AND tries < ? "
                "AND asked_at > ?", (key, TRIES, now - CODE_SECONDS)
            ).fetchone()
            if row is None:
                return Verdict.OVER, ""
            proof, address, tries = row
            if not hmac.compare_digest(proof, _proof(challenge, code)):
                db.execute("UPDATE codes SET tries = tries + 1 WHERE challenge = ?", (key,))
                return (Verdict.WRONG if tries + 1 < TRIES else Verdict.OVER), ""
            db.execute("UPDATE codes SET used = 1 WHERE challenge = ?", (key,))
            token = secrets.token_urlsafe(24)
            db.execute("INSERT INTO sessions VALUES (?, ?, ?, ?)", (_fingerprint(token), address, now, now))
        return Verdict.RIGHT, token

    # -- sessions -------------------------------------------------------------------

    def address(self, token: str, *, active: bool) -> str | None:
        """Whose session this is, or None. ``active`` keeps it going for another 30 minutes."""
        now, key = self._now(), _fingerprint(token)
        with self._open() as db:
            row = db.execute(
                "SELECT address FROM sessions WHERE token = ? AND seen_at > ? AND began_at > ?",
                (key, now - IDLE_SECONDS, now - SESSION_SECONDS),
            ).fetchone()
            if row and active:
                db.execute("UPDATE sessions SET seen_at = ? WHERE token = ?", (now, key))
        return str(row[0]) if row else None

    def end(self, token: str) -> None:
        """Sign out."""
        with self._open() as db:
            db.execute("DELETE FROM sessions WHERE token = ?", (_fingerprint(token),))


def _fingerprint(secret: str) -> str:
    return hashlib.sha256(secret.encode()).hexdigest()


def _proof(challenge: str, code: str) -> str:
    """Tied to the challenge, which is not stored: so the short code cannot be guessed from the file."""
    return hmac.new(challenge.encode(), code.encode(), hashlib.sha256).hexdigest()


def _mailbox(address: str) -> str:
    """For counting: a+1@ and A@ mostly reach the same person as a@."""
    name, _, domain = address.lower().rpartition("@")
    return f"{name.partition('+')[0] or name}@{domain}"


def _network(client: str | None) -> str | None:
    """For counting: one line of IPv6 usually has a whole /64."""
    if client is None:
        return None
    try:
        ip = ipaddress.ip_address(client)
    except ValueError:
        return client
    return str(ipaddress.ip_network((ip, 64), strict=False)) if ip.version == 6 else str(ip)
