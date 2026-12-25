"""The settings file refuses what it does not understand."""

from __future__ import annotations

from pathlib import Path

import pytest

from frplatform.config import Config, ConfigError, load


def test_the_example_works() -> None:
    config = load(Path(__file__).parent.parent / "config.example.toml")
    assert config == Config()


@pytest.mark.parametrize("text", [
    '[server]\nhost = "0.0.0.0"', '[server]\nport = "80"', "[server]\nport = true", "[server]\nport = 0",
    '[server]\nhots = "localhost"', '[auth]\nemail = "x"', "port = 1", "[server", '[daemon]\nurl = "ftp://localhost"',
    '[daemon]\nurl = "http://example.org"',
])
def test_wrong_settings_are_refused(tmp_path: Path, text: str) -> None:
    file = tmp_path / "config.toml"
    file.write_text(text)
    with pytest.raises(ConfigError):
        load(file)


def test_a_named_file_must_exist(tmp_path: Path) -> None:
    with pytest.raises(ConfigError):
        load(tmp_path / "none.toml")
