"""Stopping the server closes the session, on the thread that owns the browser.

Chromium writes its cookie jar out when it shuts down, and Playwright's objects
answer only to the thread that made them. Closed from anywhere else the browser
stays open and dies with the process, taking every token rotated since it last
closed — which is how a routine restart signed the account out.
"""

from __future__ import annotations

import threading
from typing import TYPE_CHECKING

from ozon_mcp import dependencies
from ozon_mcp.dependencies import close_session, get_executor

if TYPE_CHECKING:
    import pytest


class _Session:
    def __init__(self) -> None:
        self.closed_on: list[str] = []

    def close(self) -> None:
        self.closed_on.append(threading.current_thread().name)


class _Factory:
    """Stands in for the cached session factory."""

    def __init__(self, session: _Session | None) -> None:
        self._session = session
        self.built = 0

    def __call__(self) -> _Session:
        self.built += 1
        assert self._session is not None
        return self._session

    def cache_info(self) -> object:
        return type("Info", (), {"currsize": int(self._session is not None)})()


def test_the_session_is_closed_on_the_session_thread(monkeypatch: pytest.MonkeyPatch) -> None:
    session = _Session()
    monkeypatch.setattr(dependencies, "get_session", _Factory(session))
    worker = get_executor().submit(lambda: threading.current_thread().name).result()

    close_session()

    assert session.closed_on == [worker]
    assert worker != threading.current_thread().name


def test_a_session_that_was_never_opened_is_not_opened_to_be_closed(monkeypatch: pytest.MonkeyPatch) -> None:
    factory = _Factory(None)
    monkeypatch.setattr(dependencies, "get_session", factory)

    close_session()

    assert factory.built == 0


def test_a_failing_close_does_not_stop_the_shutdown(monkeypatch: pytest.MonkeyPatch) -> None:
    class _Broken(_Session):
        def close(self) -> None:
            raise RuntimeError("browser already gone")

    monkeypatch.setattr(dependencies, "get_session", _Factory(_Broken()))

    close_session()
