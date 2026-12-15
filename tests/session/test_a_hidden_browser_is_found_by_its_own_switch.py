"""A hidden browser is the one launched with this launch's switch, nothing else.

The same Edge or Chrome may be open on the desktop, another server may run a
profile whose path extends this one, and a failure to hide must not fail the
launch it was only meant to tidy up.
"""

from __future__ import annotations

from types import SimpleNamespace
from typing import TYPE_CHECKING, Any

from ozon_mcp.session import window
from ozon_mcp.session.window import WindowHider, browser_pid

if TYPE_CHECKING:
    import pytest

_LISTING = """\
  101 /Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge
  202 /Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge --user-data-dir=/data/p --ozon-mcp-session=ab12
  203 /Applications/Microsoft Edge.app/Contents/Frameworks/Helper --type=renderer --ozon-mcp-session=ab12
  304 /Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge --ozon-mcp-session=ab123
"""


def _ps(listing: str) -> Any:
    def run(*_: Any, **__: Any) -> SimpleNamespace:
        return SimpleNamespace(stdout=listing)

    return run


def test_the_browser_with_this_switch_is_found(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(window.subprocess, "run", _ps(_LISTING))
    assert browser_pid("ab12") == 202


def test_a_token_that_only_starts_the_same_is_not_this_browser(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(window.subprocess, "run", _ps(_LISTING.replace(" --ozon-mcp-session=ab12\n", "\n", 1)))
    assert browser_pid("ab12") is None


def test_each_launch_has_its_own_switch() -> None:
    assert WindowHider().switch != WindowHider().switch
    assert WindowHider().switch.startswith("--ozon-mcp-session=")


def test_off_macos_nothing_is_started(monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture) -> None:
    monkeypatch.setattr(window.sys, "platform", "linux")
    with caplog.at_level("INFO", logger="ozon_mcp"), WindowHider() as hider:
        assert hider._thread is None
    assert "macOS only" in caplog.text


class _AppKit:
    def __init__(self) -> None:
        self.hidden: list[int] = []

    def hide(self, pid: int) -> None:
        self.hidden.append(pid)


def test_a_browser_found_after_the_stop_is_left_alone(monkeypatch: pytest.MonkeyPatch) -> None:
    hider = WindowHider()

    def found_too_late(_: str) -> int:
        hider._stop.set()
        return 202

    monkeypatch.setattr(window, "browser_pid", found_too_late)
    monkeypatch.setattr(window, "_POLL_SECONDS", 0)
    appkit = _AppKit()
    hider._hide_until_stopped(appkit)  # type: ignore[arg-type]
    assert appkit.hidden == []


def test_a_failed_lookup_is_a_warning_not_a_failed_launch(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    def ps_fails(_: str) -> int:
        raise window.subprocess.TimeoutExpired(cmd="ps", timeout=2)

    monkeypatch.setattr(window, "browser_pid", ps_fails)
    monkeypatch.setattr(window, "_AppKit", _AppKit)
    monkeypatch.setattr(window, "_POLL_SECONDS", 0)
    hider = WindowHider()
    hider._watch()
    assert "could not hide the browser" in caplog.text
