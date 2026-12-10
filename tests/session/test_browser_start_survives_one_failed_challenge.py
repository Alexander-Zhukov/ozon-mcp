"""One browser start in a while fails Ozon's challenge; the next one passes.

A single failed start used to fail the tool call and left nothing in the log.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any, Self

import pytest

from ozon_mcp.session import transport
from ozon_mcp.session.transport import OzonSession

if TYPE_CHECKING:
    from pathlib import Path

_BLOCKED = "Похоже, нет соединения"
_HOME = "Ozon"


class _Page:
    def __init__(self, titles: list[str]) -> None:
        self._titles = titles

    def goto(self, *_: Any, **__: Any) -> None: ...

    def wait_for_timeout(self, _: int) -> None: ...

    def title(self) -> str:
        return self._titles.pop(0) if len(self._titles) > 1 else self._titles[0]


class _Context:
    def __init__(self, page: _Page) -> None:
        self.pages = (page,)

    def close(self) -> None: ...


class _Playwright:
    """Hands out one scripted page per browser start."""

    def __init__(self, *starts: list[str]) -> None:
        self._starts = list(starts)
        self.launches = 0
        self.chromium = self

    def start(self) -> Self:
        return self

    def stop(self) -> None: ...

    def launch_persistent_context(self, **_: Any) -> _Context:
        self.launches += 1
        return _Context(_Page(self._starts.pop(0)))


def _session(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, playwright: _Playwright) -> OzonSession:
    monkeypatch.setattr(transport, "sync_playwright", lambda: playwright)
    monkeypatch.setattr(transport.time, "monotonic", iter(range(0, 10_000, 10)).__next__)
    profile = tmp_path / "profile"
    (profile / "Default").mkdir(parents=True)
    return OzonSession(profile)


def test_a_challenge_that_clears_late_is_waited_for(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    playwright = _Playwright([_BLOCKED, _BLOCKED, _HOME])

    _session(tmp_path, monkeypatch, playwright)._launch_browser()

    assert playwright.launches == 1


def test_a_failed_start_is_retried(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    playwright = _Playwright([_BLOCKED], [_HOME])

    _session(tmp_path, monkeypatch, playwright)._launch_browser()

    assert playwright.launches == 2


def test_two_failed_starts_are_an_error_with_the_page_in_the_log(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    playwright = _Playwright([_BLOCKED], [_BLOCKED])

    with pytest.raises(RuntimeError, match="antibot challenge not passed"):
        _session(tmp_path, monkeypatch, playwright)._launch_browser()

    assert playwright.launches == 2
    assert _BLOCKED in caplog.text
