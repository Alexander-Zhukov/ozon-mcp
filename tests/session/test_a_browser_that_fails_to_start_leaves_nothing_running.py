"""A browser that fails to launch — one not installed, say — stops Playwright too.

Left running, Playwright's sync API refuses every later start on the same
thread, so one missing browser would outlive the setting that named it.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any, Self

import pytest
from playwright.sync_api import Error as PlaywrightError

from ozon_mcp.session import transport
from ozon_mcp.session.transport import OzonSession
from ozon_mcp.settings import get_settings

if TYPE_CHECKING:
    from pathlib import Path


class _Page:
    def goto(self, *_: Any, **__: Any) -> None: ...

    def wait_for_timeout(self, _: int) -> None: ...

    def title(self) -> str:
        return "Ozon"


class _Context:
    pages = (_Page(),)

    def close(self) -> None: ...


class _Playwright:
    """Has no Edge installed, the way Playwright reports it."""

    def __init__(self) -> None:
        self.running = 0
        self.launched: list[str | None] = []
        self.chromium = self

    def start(self) -> Self:
        self.running += 1
        return self

    def stop(self) -> None:
        self.running -= 1

    def launch_persistent_context(self, **kwargs: Any) -> _Context:
        self.launched.append(kwargs["channel"])
        if kwargs["channel"] == "msedge":
            msg = "BrowserType.launch_persistent_context: Chromium distribution 'msedge' is not found"
            raise PlaywrightError(msg)
        return _Context()


def test_a_failed_launch_stops_playwright_and_the_next_start_works(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    playwright = _Playwright()
    monkeypatch.setattr(transport, "sync_playwright", lambda: playwright)
    monkeypatch.setattr(get_settings(), "browser_executable", None)
    monkeypatch.setattr(get_settings(), "browser_channel", "msedge")
    (tmp_path / "profile" / "Default").mkdir(parents=True)
    session = OzonSession(tmp_path / "profile")

    with pytest.raises(PlaywrightError, match="not found"):
        session._launch_browser()
    assert playwright.running == 0

    monkeypatch.setattr(get_settings(), "browser_channel", None)
    session._launch_browser()
    assert playwright.running == 1
    assert playwright.launched == ["msedge", None]

    session._close_browser()
    assert playwright.running == 0
