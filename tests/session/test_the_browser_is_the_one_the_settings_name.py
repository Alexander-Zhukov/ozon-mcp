"""The session's browser is the one the settings name; unset, Playwright's own."""

from __future__ import annotations

from pathlib import Path
from typing import Any, ClassVar, Self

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


class _Recorder:
    """One sequence of what the launch, the page and the hider did."""

    events: ClassVar[list[str]] = []


class _Hider:
    switch = "--ozon-mcp-session=t0"

    def __enter__(self) -> Self:
        _Recorder.events.append("hide")
        return self

    def __exit__(self, *_: object) -> None:
        _Recorder.events.append("stop hiding")


class _RecordingPage(_Page):
    def goto(self, *_: Any, **__: Any) -> None:
        _Recorder.events.append("open Ozon")

    def title(self) -> str:
        _Recorder.events.append("challenge")
        return "Ozon"


class _RecordingPlaywright(_Playwright):
    def __init__(self, *, fail: bool = False) -> None:
        super().__init__()
        self._fail = fail

    def launch_persistent_context(self, **kwargs: Any) -> _Context:
        _Recorder.events.append("launch")
        self.launched = kwargs
        if self._fail:
            msg = "Chromium distribution 'msedge' is not found"
            raise RuntimeError(msg)
        context = _Context()
        context.pages = (_RecordingPage(),)
        return context


def _hidden(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, playwright: _Playwright) -> None:
    _Recorder.events = []
    monkeypatch.setattr(transport, "sync_playwright", lambda: playwright)
    monkeypatch.setattr(transport, "WindowHider", _Hider)
    monkeypatch.setattr(get_settings(), "browser_hidden", True)


@pytest.mark.usefixtures("playwright")
def test_a_hidden_browser_is_hidden_through_the_challenge(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    recording = _RecordingPlaywright()
    _hidden(tmp_path, monkeypatch, recording)
    _start(tmp_path)
    assert _Recorder.events == ["hide", "launch", "open Ozon", "challenge", "stop hiding"]
    assert _Hider.switch in recording.launched["args"]


@pytest.mark.usefixtures("playwright")
def test_a_failed_launch_stops_hiding_and_still_fails(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _hidden(tmp_path, monkeypatch, _RecordingPlaywright(fail=True))
    with pytest.raises(RuntimeError, match="not found"):
        _start(tmp_path)
    assert _Recorder.events == ["hide", "launch", "stop hiding"]


def test_unset_hides_nothing_and_adds_no_switch(tmp_path: Path, playwright: _Playwright) -> None:
    _start(tmp_path)
    assert not any(arg.startswith("--ozon-mcp-session") for arg in playwright.launched["args"])
