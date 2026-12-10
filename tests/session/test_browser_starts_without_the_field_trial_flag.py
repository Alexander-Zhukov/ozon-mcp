"""Ozon's challenge rejects a browser started with ``--disable-field-trial-config``.

Playwright adds the flag by default, and with it the challenge result is refused
for any Chromium build — the launch has to drop it.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any, Self

from ozon_mcp.session import transport
from ozon_mcp.session.transport import OzonSession

if TYPE_CHECKING:
    from pathlib import Path

    import pytest


class _Page:
    def goto(self, *_: Any, **__: Any) -> None: ...

    def wait_for_timeout(self, _: int) -> None: ...

    def title(self) -> str:
        return "Ozon"


class _Context:
    pages: tuple[_Page, ...] = (_Page(),)


class _Playwright:
    def __init__(self) -> None:
        self.launch_options: dict[str, Any] = {}
        self.chromium = self

    def start(self) -> Self:
        return self

    def launch_persistent_context(self, **options: Any) -> _Context:
        self.launch_options = options
        return _Context()


def test_the_flag_is_dropped_from_the_default_arguments(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    playwright = _Playwright()
    monkeypatch.setattr(transport, "sync_playwright", lambda: playwright)
    profile = tmp_path / "profile"
    (profile / "Default").mkdir(parents=True)

    OzonSession(profile)._launch_browser()

    assert playwright.launch_options["ignore_default_args"] == ["--disable-field-trial-config"]
