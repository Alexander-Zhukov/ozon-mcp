"""The browser holding the session is named once: a channel or a path, not both.

Both at once would leave the choice to Playwright's precedence, and a channel
outside the Chromium family would start a browser the HTTP side cannot pass for.
"""

from pathlib import Path

import pytest
from pydantic import ValidationError

from ozon_mcp.settings import OzonSettings


def test_unset_means_playwrights_chromium(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("OZON_BROWSER_CHANNEL", raising=False)
    monkeypatch.delenv("OZON_BROWSER_EXECUTABLE", raising=False)
    settings = OzonSettings()
    assert settings.browser_channel is None
    assert settings.browser_executable is None


@pytest.mark.parametrize("blank", ["", "  "])
def test_blank_values_are_unset(monkeypatch: pytest.MonkeyPatch, blank: str) -> None:
    # What an env file's "OZON_BROWSER_EXECUTABLE=" gives; not Path(".").
    monkeypatch.setenv("OZON_BROWSER_CHANNEL", blank)
    monkeypatch.setenv("OZON_BROWSER_EXECUTABLE", blank)
    settings = OzonSettings()
    assert settings.browser_channel is None
    assert settings.browser_executable is None


def test_a_channel_is_read_from_the_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("OZON_BROWSER_EXECUTABLE", raising=False)
    monkeypatch.setenv("OZON_BROWSER_CHANNEL", "msedge")
    assert OzonSettings().browser_channel == "msedge"


def test_a_path_is_read_from_the_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("OZON_BROWSER_CHANNEL", raising=False)
    monkeypatch.setenv("OZON_BROWSER_EXECUTABLE", "/usr/bin/chromium")
    assert OzonSettings().browser_executable == Path("/usr/bin/chromium")


def test_a_channel_and_a_path_together_are_refused(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("OZON_BROWSER_CHANNEL", "chrome")
    monkeypatch.setenv("OZON_BROWSER_EXECUTABLE", "/usr/bin/chromium")
    with pytest.raises(ValidationError, match="not both"):
        OzonSettings()


def test_a_browser_outside_the_chromium_family_is_refused(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("OZON_BROWSER_EXECUTABLE", raising=False)
    monkeypatch.setenv("OZON_BROWSER_CHANNEL", "firefox")
    with pytest.raises(ValidationError):
        OzonSettings()
