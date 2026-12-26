"""The settings file. An unknown key or a wrong value is an error, never a silent default."""

from __future__ import annotations

import ipaddress
import re
import tomllib
from dataclasses import dataclass, field
from email.utils import parseaddr
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit


class ConfigError(ValueError):
    """The settings file says something the app does not understand."""


@dataclass(frozen=True)
class Mail:
    """The mail server that sends the codes."""

    server: str = ""
    sender: str = ""
    port: int = 587
    security: str = "starttls"
    user: str = ""
    password: str = field(default="", repr=False)

    def __post_init__(self) -> None:
        if not self.server or not self.sender:
            raise ConfigError("[auth.email] needs both server and from")
        if "@" not in parseaddr(self.sender)[1] or not self.sender.isprintable():
            raise ConfigError(f"[auth.email].from is not an address: {self.sender!r}")
        if not 0 < self.port < 65536:
            raise ConfigError(f"[auth.email].port cannot be {self.port}")
        if self.security not in ("starttls", "tls", "none"):
            raise ConfigError("[auth.email].security must be starttls, tls or none")
        if self.security == "none" and not _is_loopback(self.server):
            raise ConfigError("[auth.email].security can be none only for a mail server on this computer")
        if bool(self.user) != bool(self.password):
            raise ConfigError("[auth.email] needs both user and password, or neither")


@dataclass(frozen=True)
class Resend:
    """The company Resend sends the codes, over its web API."""

    key: str = field(repr=False)
    sender: str

    def __post_init__(self) -> None:
        if not re.fullmatch(r"re_\w+", self.key, re.ASCII):
            raise ConfigError("[auth.email].resend_key is not an API key of Resend: those begin with re_")
        if "@" not in parseaddr(self.sender)[1] or not self.sender.isprintable():
            raise ConfigError(f"[auth.email].from is not an address: {self.sender!r}")


@dataclass(frozen=True)
class Config:
    """All settings, checked."""

    host: str = "127.0.0.1"
    port: int = 8080
    url: str = ""
    proxy: str = "127.0.0.1"
    through: str = ""
    leave_to: str = "https://www.wikipedia.org/"
    email: Mail | Resend | None = None
    daemon_url: str = "http://127.0.0.1:8732"
    daemon_token: str = ""
    data_dir: Path = Path("~/.local/share/frplatform")

    def __post_init__(self) -> None:
        object.__setattr__(self, "url", self.url.rstrip("/"))
        self._check_who_can_reach_it()
        if not 0 < self.port < 65536:
            raise ConfigError(f"[server].port cannot be {self.port}")
        if urlsplit(self.leave_to).scheme != "https" or not urlsplit(self.leave_to).hostname:
            raise ConfigError(f"[server].leave_to is not an https address: {self.leave_to!r}")
        address = urlsplit(self.daemon_url)
        if address.scheme not in ("http", "https") or not address.hostname:
            raise ConfigError(f"[daemon].url is not an http address: {self.daemon_url!r}")
        if address.scheme == "http" and not _is_loopback(address.hostname):
            raise ConfigError("[daemon].url must be https on another computer: narratives travel over it")
        object.__setattr__(self, "data_dir", self.data_dir.expanduser())

    def _check_who_can_reach_it(self) -> None:
        site = urlsplit(self.url)
        if self.url and (site.scheme not in ("http", "https") or not site.hostname
                         or self.url != f"{site.scheme}://{site.netloc}" or "@" in site.netloc):
            raise ConfigError(f"[server].url must look like https://report.example.org, not {self.url!r}")
        here = _is_loopback(site.hostname or "localhost")
        if self.email is None and not (here and _is_loopback(self.host)):
            raise ConfigError("Without a login the app serves this computer only. Set up [auth.email] first")
        if self.email and not self.url:
            raise ConfigError("[auth.email] needs [server].url: the message says where the code belongs")
        if self.url and site.scheme == "http" and not (here and _is_loopback(self.host)):
            raise ConfigError("[server].url must be https if other computers can reach the app")
        if self.through and not (self.behind_proxy and self.through.isprintable() and self.through.strip()):
            raise ConfigError("[server].through names the company between your visitors and this computer, such as "
                              "Cloudflare. It needs an https address in [server].url")
        try:
            ipaddress.ip_address(self.proxy)
        except ValueError:
            raise ConfigError(f"[server].proxy is not an IP address: {self.proxy!r}") from None

    @property
    def behind_proxy(self) -> bool:
        """The app itself speaks no https, so there is a proxy in front if its address is https."""
        return self.url.startswith("https:")


# (section, key) -> (field, type)
_KEYS: dict[tuple[str, str], tuple[str, type]] = {
    ("server", "host"): ("host", str),
    ("server", "port"): ("port", int),
    ("server", "url"): ("url", str),
    ("server", "proxy"): ("proxy", str),
    ("server", "through"): ("through", str),
    ("server", "leave_to"): ("leave_to", str),
    ("daemon", "url"): ("daemon_url", str),
    ("daemon", "token"): ("daemon_token", str),
    ("store", "data_dir"): ("data_dir", str),
    ("auth.email", "server"): ("server", str),
    ("auth.email", "from"): ("sender", str),
    ("auth.email", "port"): ("port", int),
    ("auth.email", "security"): ("security", str),
    ("auth.email", "user"): ("user", str),
    ("auth.email", "password"): ("password", str),
    ("auth.email", "resend_key"): ("resend_key", str),
}


def load(path: Path | None) -> Config:
    """Read the settings. Without a file the defaults apply; a named file must exist."""
    if path is None:
        return Config()
    try:
        data = tomllib.loads(path.read_text(encoding="utf-8"))
    except (OSError, tomllib.TOMLDecodeError) as e:
        raise ConfigError(f"Cannot read {path}: {e}") from e
    values: dict[str, Any] = {}
    mail: dict[str, Any] = {}
    if "auth" in data:
        auth = data.pop("auth")
        if not isinstance(auth, dict) or set(auth) != {"email"}:
            raise ConfigError("[auth] must have [auth.email] and nothing else. There is no login by SMS yet")
        data["auth.email"] = auth["email"]
    for section, keys in data.items():
        if not isinstance(keys, dict):
            raise ConfigError(f"Unknown setting {section}")
        for key, value in keys.items():
            if (section, key) not in _KEYS:
                raise ConfigError(f"Unknown setting [{section}].{key}")
            name, kind = _KEYS[section, key]
            if type(value) is not kind:
                raise ConfigError(f"[{section}].{key} must be {kind.__name__}, not {type(value).__name__}")
            target = mail if section == "auth.email" else values
            target[name] = Path(str(value)) if name == "data_dir" else value
    if "auth.email" in data:
        values["email"] = _resend(mail) if "resend_key" in mail else Mail(**mail)
    return Config(**values)


def _resend(mail: dict[str, Any]) -> Resend:
    if set(mail) - {"resend_key", "sender"}:
        raise ConfigError("[auth.email] with resend_key needs nothing else but from")
    return Resend(mail["resend_key"], mail.get("sender", ""))


def _is_loopback(host: str) -> bool:
    if host == "localhost":
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False
