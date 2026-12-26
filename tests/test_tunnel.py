"""Behind a Cloudflare tunnel: https, honesty about who passes the texts on, and no address in its log."""

from __future__ import annotations

import http.client
import re
import shutil
import subprocess
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from frplatform import check as checking
from frplatform.app import create_app
from frplatform.check import Failed, _site, _tunnel
from frplatform.cli import _proxy
from frplatform.config import Config, Mail, load
from frplatform.signin import SignIn
from tests.conftest import StandIn, serving

DEPLOY = Path(__file__).parent.parent / "deploy"
WHO = "passes through that company, which could read it"


@pytest.fixture()
def config(tmp_path: Path) -> Config:
    return Config(url="https://report.example.org", through="Cloudflare", data_dir=tmp_path,
                  email=Mail("mail.example.org", "Site <no-reply@example.org>"))


def ask(port: int, path: str, **headers: str) -> http.client.HTTPResponse:
    connection = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
    connection.request("GET", path, headers={k.replace("_", "-"): v for k, v in headers.items()})
    answer = connection.getresponse()
    answer.read()
    connection.close()
    return answer


def test_plain_http_leads_to_https(config: Config) -> None:
    """Through the real web server, with the headers that a tunnel sends."""
    with serving(create_app(config, StandIn(), signin=SignIn(config.data_dir)), **_proxy(config)) as port:
        plain = ask(port, "/r/abc?as=x", X_Forwarded_Proto="http", X_Forwarded_For="198.51.100.7")
        assert (plain.status, plain.getheader("Location")) == (301, "https://report.example.org/r/abc?as=x")
        assert ask(port, "/", X_Forwarded_Proto="http").getheader("Location") == "https://report.example.org/"
        assert ask(port, "/", X_Forwarded_Proto="https").status == 200
        assert ask(port, "/").status == 200  # An nginx site from before does not say


def test_nobody_is_sent_in_circles_without_a_proxy(tmp_path: Path) -> None:
    client = create_app(Config(data_dir=tmp_path), StandIn()).test_client()
    assert client.get("/", headers={"X-Forwarded-Proto": "http"}).status_code == 200


def test_people_are_told_who_passes_their_text_on(config: Config) -> None:
    for settings, times in ((config, 1), (replace(config, through=""), 0)):
        client = create_app(settings, StandIn(), signin=SignIn(config.data_dir)).test_client()
        for page in ("/", "/write"):
            text = client.get(page).text
            assert text.count(WHO) == times and text.count("reached through Cloudflare") == times


# --- the check ---


def answers(monkeypatch: pytest.MonkeyPatch, status: int = 200, cache: str = "no-store, no-transform",
            location: str | None = "https://report.example.org/") -> None:
    def get(connection: http.client.HTTPConnection) -> Any:
        secure = isinstance(connection, http.client.HTTPSConnection)
        headers = {"Cache-Control": cache} if secure else {"Location": location}
        return SimpleNamespace(status=status if secure else 301, getheader=headers.get)

    monkeypatch.setattr(checking, "_get", get)


def test_the_site_is_looked_at_from_outside(config: Config, monkeypatch: pytest.MonkeyPatch) -> None:
    answers(monkeypatch)
    assert "shows the app" in _site(config)
    for wrong, said in (({"status": 502}, "answers 502"), ({"cache": "private"}, "not this version"),
                        ({"location": None}, "does not lead to https")):
        answers(monkeypatch, **wrong)
        with pytest.raises(Failed, match=said):
            _site(config)


def test_a_site_that_cannot_be_reached(config: Config) -> None:
    with pytest.raises(Failed, match="cannot be reached"):
        _site(replace(config, url="https://127.0.0.1:1"))


@pytest.mark.parametrize(("said", "good"), [
    ("LoadState=loaded\nEnvironment=TUNNEL_LOGLEVEL=fatal\n", True),
    ("LoadState=loaded\nEnvironment=\n", False),
    ("LoadState=loaded\nEnvironment=TUNNEL_LOGLEVEL=info\n", False),
    ("LoadState=not-found\nEnvironment=\n", True),  # In a container, for example. It says to look oneself
])
def test_the_log_of_the_tunnel(monkeypatch: pytest.MonkeyPatch, said: str, good: bool) -> None:
    monkeypatch.setattr(shutil, "which", lambda _: "/usr/bin/systemctl")
    monkeypatch.setattr(subprocess, "run", lambda *_, **__: SimpleNamespace(stdout=said))
    if good:
        assert "yourself" in _tunnel() or "keeps" in _tunnel()
    else:
        with pytest.raises(Failed, match="TUNNEL_LOGLEVEL=fatal"):
            _tunnel()


@pytest.mark.parametrize(("url", "tunnel", "through", "key"), [
    ("https://report.example.org", 1, "Cloudflare", "re_1"), ("https://report.example.org", 0, "", ""),
    ("", 0, "", ""),
])
def test_the_installer_writes_settings_that_the_app_understands(
    tmp_path: Path, url: str, tunnel: int, through: str, key: str
) -> None:
    text = (DEPLOY / "install.sh").read_text()
    start = text.index("    {\n      printf '[server]")
    part = text[start:text.index('} > "$CONFIG_DST"', start)]
    script = (f'set -euo pipefail\nURL="{url}"; TUNNEL={tunnel}; PORT=8090; TOKEN=secret; KEY="{key}"\n'
              'FROM=a@example.org; DOMAIN="${URL#https://}"\n'
              f'{part}}}\n')
    made = subprocess.run(["bash", "-c", script], capture_output=True, text=True, check=True).stdout  # noqa: S603, S607
    settings = tmp_path / "config.toml"
    settings.write_text(re.sub(r"^# (?=\[|\w+ = )", "", made, flags=re.MULTILINE).replace('""', '"re_later"'))
    config = load(settings)
    assert (config.url, config.port, config.through, config.daemon_token) == (url, 8090, through, "secret")
    assert (config.email is not None) is bool(url)
