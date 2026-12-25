"""The settings file. An unknown key or a wrong value is an error, never a silent default."""

from __future__ import annotations

import ipaddress
import tomllib
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit


class ConfigError(ValueError):
    """The settings file says something the app does not understand."""


@dataclass(frozen=True)
class Config:
    """All settings, checked."""

    host: str = "127.0.0.1"
    port: int = 8080
    daemon_url: str = "http://127.0.0.1:8732"
    daemon_token: str = ""
    data_dir: Path = Path("~/.local/share/frplatform")

    def __post_init__(self) -> None:
        if not _is_loopback(self.host):
            # Remove this only together with P2: until then anybody who reaches the app may use it
            raise ConfigError(f"[server].host is {self.host!r}. Without a login the app serves this computer only")
        if not 0 < self.port < 65536:
            raise ConfigError(f"[server].port cannot be {self.port}")
        address = urlsplit(self.daemon_url)
        if address.scheme not in ("http", "https") or not address.hostname:
            raise ConfigError(f"[daemon].url is not an http address: {self.daemon_url!r}")
        if address.scheme == "http" and not _is_loopback(address.hostname):
            raise ConfigError("[daemon].url must be https on another computer: narratives travel over it")
        object.__setattr__(self, "data_dir", self.data_dir.expanduser())


# (section, key) -> (field, type)
_KEYS: dict[tuple[str, str], tuple[str, type]] = {
    ("server", "host"): ("host", str),
    ("server", "port"): ("port", int),
    ("daemon", "url"): ("daemon_url", str),
    ("daemon", "token"): ("daemon_token", str),
    ("store", "data_dir"): ("data_dir", str),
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
    for section, keys in data.items():
        if not isinstance(keys, dict):
            raise ConfigError(f"Unknown setting {section}")
        for key, value in keys.items():
            if (section, key) not in _KEYS:
                raise ConfigError(f"Unknown setting [{section}].{key}")
            field, kind = _KEYS[section, key]
            if type(value) is not kind:
                raise ConfigError(f"[{section}].{key} must be {kind.__name__}, not {type(value).__name__}")
            values[field] = Path(str(value)) if field == "data_dir" else value
    return Config(**values)


def _is_loopback(host: str) -> bool:
    if host == "localhost":
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False
