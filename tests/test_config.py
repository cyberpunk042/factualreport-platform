"""The settings file refuses what it does not understand."""

from __future__ import annotations

from pathlib import Path

import pytest

from frplatform.app import create_app
from frplatform.config import Config, ConfigError, Mail, Resend, load
from tests.conftest import StandIn

MAIL = '[auth.email]\nserver = "mail.example.org"\nfrom = "Site <no-reply@example.org>"\n'
SITE = '[server]\nurl = "https://report.example.org"\n'


def test_the_example_works() -> None:
    config = load(Path(__file__).parent.parent / "config.example.toml")
    assert config == Config()


@pytest.mark.parametrize("text", [
    '[server]\nhost = "0.0.0.0"', '[server]\nport = "80"', "[server]\nport = true", "[server]\nport = 0",
    '[server]\nhots = "localhost"', '[auth]\nemail = "x"', "port = 1", "[server", '[daemon]\nurl = "ftp://localhost"',
    '[daemon]\nurl = "http://example.org"',
    SITE,  # Everybody could reach it, without a login
    MAIL,  # Which address would the message name?
    "[auth]", SITE + MAIL + '[auth.sms]\nprovider = "x"', "auth = 1", "[auth]\nemail = true",
    SITE + '[auth.email]\nserver = "mail.example.org"', SITE + MAIL + 'user = "me"', SITE + MAIL + 'pasword = "x"',
    SITE + MAIL + 'security = "none"', SITE + MAIL + 'security = "ssl"',
    '[server]\nurl = "http://report.example.org"\n' + MAIL,
    '[server]\nurl = "http://localhost"\nhost = "0.0.0.0"\n' + MAIL,
    '[server]\nurl = "https://report.example.org/app"\n' + MAIL,
    SITE + '[auth.email]\nresend_key = "re_1"', SITE + '[auth.email]\nresend_key = "key"\nfrom = "a@example.org"',
    SITE + MAIL + 'resend_key = "re_1"',  # Which of the two?
    SITE + 'proxy = "*"\n' + MAIL,
    '[server]\nthrough = "Cloudflare"', SITE + 'through = " "\n' + MAIL,
])
def test_wrong_settings_are_refused(tmp_path: Path, text: str) -> None:
    file = tmp_path / "config.toml"
    file.write_text(text)
    with pytest.raises(ConfigError):
        load(file)


def test_a_named_file_must_exist(tmp_path: Path) -> None:
    with pytest.raises(ConfigError):
        load(tmp_path / "none.toml")


def test_a_site_with_login(tmp_path: Path) -> None:
    file = tmp_path / "config.toml"
    file.write_text(SITE + 'host = "0.0.0.0"\n' + MAIL + 'user = "me"\npassword = "secret-word"')
    config = load(file)
    assert config.email == Mail("mail.example.org", "Site <no-reply@example.org>", user="me", password="secret-word")
    assert config.behind_proxy
    assert "secret-word" not in repr(config)


def test_resend_needs_only_its_key(tmp_path: Path) -> None:
    file = tmp_path / "config.toml"
    file.write_text(SITE + '[auth.email]\nresend_key = "re_secret"\nfrom = "Site <no-reply@example.org>"\n')
    config = load(file)
    assert config.email == Resend("re_secret", "Site <no-reply@example.org>") and "re_secret" not in repr(config)


def test_the_page_says_who_sends_the_message(tmp_path: Path) -> None:
    for mail in (Resend("re_1", "no-reply@example.org"), Mail("mail.example.org", "no-reply@example.org")):
        app = create_app(Config(url="https://report.example.org", data_dir=tmp_path, email=mail), StandIn())
        page = app.test_client().get("/write", base_url="https://report.example.org").get_data(as_text=True)
        assert ("Resend sends the message for us" in page) is isinstance(mail, Resend) and "about a day" in page
