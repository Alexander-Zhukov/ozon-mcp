"""A browser asked to stay hidden is hidden from before it launches until the challenge is passed.

macOS can ignore the first requests to hide an application that is still
starting, so the hiding has to span the whole start rather than follow it — and
it must end with the start, however the start ends.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any, Self

import pytest

from ozon_mcp.session import transport
from ozon_mcp.session.transport import OzonSession
from ozon_mcp.settings import get_settings

if TYPE_CHECKING:
    from pathlib import Path

_SWITCH = "--ozon-mcp-session=t0"


class _Start:
    """A browser start whose launch, page and hider write to one sequence of events."""

    def __init__(self, *, fail: bool = False) -> None:
        self.events: list[str] = []
        self.launched: dict[str, Any] = {}
        self.chromium = self
        self.pages = (self,)
        self.switch = _SWITCH
        self._fail = fail

    # -- Playwright ----------------------------------------------------------
    def start(self) -> Self:
        return self

    def stop(self) -> None: ...

    def close(self) -> None: ...

    def launch_persistent_context(self, **kwargs: Any) -> Self:
        self.events.append("launch")
        self.launched = kwargs
        if self._fail:
            msg = "Chromium distribution 'msedge' is not found"
            raise RuntimeError(msg)
        return self

    # -- the page ------------------------------------------------------------
    def goto(self, *_: Any, **__: Any) -> None:
        self.events.append("open Ozon")

    def wait_for_timeout(self, _: int) -> None: ...

    def title(self) -> str:
        self.events.append("challenge")
        return "Ozon"

    # -- the hider -----------------------------------------------------------
    def __enter__(self) -> Self:
        self.events.append("hide")
        return self

    def __exit__(self, *_: object) -> None:
        self.events.append("stop hiding")


def _launch(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, start: _Start, *, hidden: bool) -> None:
    settings = get_settings()
    monkeypatch.setattr(settings, "browser_channel", None)
    monkeypatch.setattr(settings, "browser_executable", None)
    monkeypatch.setattr(settings, "browser_hidden", hidden)
    monkeypatch.setattr(transport, "sync_playwright", lambda: start)
    monkeypatch.setattr(transport, "WindowHider", lambda: start)
    (tmp_path / "profile" / "Default").mkdir(parents=True)
    session = OzonSession(tmp_path / "profile")
    try:
        session._launch_browser()
    finally:
        session._close_browser()


def test_the_hiding_spans_the_launch_and_the_challenge(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    start = _Start()
    _launch(tmp_path, monkeypatch, start, hidden=True)
    assert start.events == ["hide", "launch", "open Ozon", "challenge", "stop hiding"]
    assert _SWITCH in start.launched["args"]


def test_a_failed_launch_stops_the_hiding_and_still_fails(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    start = _Start(fail=True)
    with pytest.raises(RuntimeError, match="not found"):
        _launch(tmp_path, monkeypatch, start, hidden=True)
    assert start.events == ["hide", "launch", "stop hiding"]


def test_unset_hides_nothing_and_adds_no_switch(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    start = _Start()
    _launch(tmp_path, monkeypatch, start, hidden=False)
    assert start.events == ["launch", "open Ozon", "challenge"]
    assert not any(arg.startswith("--ozon-mcp-session") for arg in start.launched["args"])
