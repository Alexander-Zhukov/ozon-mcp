"""The session's browser is the one the settings name; unset, Playwright's own."""

from __future__ import annotations

from pathlib import Path
from typing import Any, Self

import pytest

from ozon_mcp.session import transport
from ozon_mcp.session.transport import OzonSession
from ozon_mcp.settings import get_settings


class _Page:
    def goto(self, *_: Any, **__: Any) -> None: ...

    def wait_for_timeout(self, _: int) -> None: ...

    def title(self) -> str:
        return "Ozon"


class _Context:
    pages = (_Page(),)

    def close(self) -> None: ...


class _Playwright:
    """Records what the browser was launched with."""

    def __init__(self) -> None:
        self.launched: dict[str, Any] = {}
        self.chromium = self

    def start(self) -> Self:
        return self

    def stop(self) -> None: ...

    def launch_persistent_context(self, **kwargs: Any) -> _Context:
        self.launched = kwargs
        return _Context()


@pytest.fixture
def playwright(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> _Playwright:
    fake = _Playwright()
    monkeypatch.setattr(transport, "sync_playwright", lambda: fake)
    # Whatever the environment running the suite names, these tests start unset.
    monkeypatch.setattr(get_settings(), "browser_channel", None)
    monkeypatch.setattr(get_settings(), "browser_executable", None)
    monkeypatch.setattr(get_settings(), "browser_hidden", False)
    (tmp_path / "profile" / "Default").mkdir(parents=True)
    return fake


def _start(tmp_path: Path) -> None:
    session = OzonSession(tmp_path / "profile")
    session._launch_browser()
    session._close_browser()


def test_unset_launches_playwrights_chromium(tmp_path: Path, playwright: _Playwright) -> None:
    _start(tmp_path)
    assert playwright.launched["channel"] is None
    assert playwright.launched["executable_path"] is None


def test_a_channel_launches_that_browser(
    tmp_path: Path, playwright: _Playwright, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(get_settings(), "browser_channel", "msedge")
    _start(tmp_path)
    assert playwright.launched["channel"] == "msedge"
    assert playwright.launched["executable_path"] is None


def test_a_path_launches_that_executable(
    tmp_path: Path, playwright: _Playwright, monkeypatch: pytest.MonkeyPatch
) -> None:
    brave = Path("/Applications/Brave Browser.app/Contents/MacOS/Brave Browser")
    monkeypatch.setattr(get_settings(), "browser_executable", brave)
    _start(tmp_path)
    assert playwright.launched["executable_path"] == brave
    assert playwright.launched["channel"] is None


@pytest.mark.usefixtures("playwright")
def test_the_log_names_the_browser(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    monkeypatch.setattr(get_settings(), "browser_channel", "chrome")
    with caplog.at_level("INFO", logger="ozon_mcp"):
        _start(tmp_path)
    assert "starting the browser: chrome" in caplog.text
