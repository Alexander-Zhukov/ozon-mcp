"""A challenge raised mid-session is passed in the browser that is already open.

A browser started again reads the session back from disk and meets the
challenge as a newcomer, so it is what happens when the open one cannot.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any, override

import pytest

from ozon_mcp.session.transport import OzonSession

if TYPE_CHECKING:
    from pathlib import Path


class _Page:
    def __init__(self, *, breaks: bool = False) -> None:
        self.visited: list[str] = []
        self._breaks = breaks

    def goto(self, url: str, **_: Any) -> None:
        if self._breaks:
            raise RuntimeError("page crashed")
        self.visited.append(url)

    def wait_for_timeout(self, _: int) -> None: ...


class _Session(OzonSession):
    def __init__(self, profile: Path, page: _Page | None, *, blocked: bool = False, signed_in: bool = True) -> None:
        super().__init__(profile)
        self._page = page
        self._blocked_title = "Похоже, нет соединения" if blocked else None
        self._signed_in = signed_in
        self.steps: list[str] = []

    @override
    def _await_challenge(self) -> str | None:
        return self._blocked_title

    @override
    def _browser_is_signed_in(self) -> bool:
        return self._signed_in

    @override
    def _harvest(self) -> None:
        self.steps.append("harvest")

    @override
    def _close_browser(self) -> None:
        self.steps.append("close")

    @override
    def _bootstrap(self, reason: str = "initial") -> None:
        self.steps.append(f"bootstrap {reason}")


def test_the_open_browser_is_kept(tmp_path: Path) -> None:
    page = _Page()
    session = _Session(tmp_path, page)
    session._rebootstrap()
    assert session.steps == ["harvest"]
    assert page.visited == ["https://www.ozon.ru/"]


@pytest.mark.parametrize(
    ("page", "options"),
    [(_Page(), {"blocked": True}), (_Page(), {"signed_in": False}), (_Page(breaks=True), {}), (None, {})],
    ids=["challenge not passed", "signed out", "page crashed", "no browser"],
)
def test_a_new_browser_is_the_fallback(tmp_path: Path, page: _Page | None, options: dict[str, bool]) -> None:
    session = _Session(tmp_path, page, **options)
    session._rebootstrap()
    assert session.steps == ["close", "bootstrap rechallenge"]
