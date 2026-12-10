"""SIGTERM ends the server through its cleanup, not around it.

A container is stopped with SIGTERM, which by default ends a process where it
stands. uvicorn handles it while serving and raises it again once it has
returned — so the process died on the next line, and the session was never
closed. As an exit it unwinds, and the cleanup runs.
"""

from __future__ import annotations

import os
import signal

import pytest

from ozon_mcp import __main__ as entrypoint
from ozon_mcp.settings import get_settings


def test_a_sigterm_raised_after_serving_still_closes_the_session(monkeypatch: pytest.MonkeyPatch) -> None:
    done: list[str] = []

    def serve_then_be_told_to_stop() -> None:
        # What uvicorn does on its way out: hand the signal back to the process.
        os.kill(os.getpid(), signal.SIGTERM)
        done.append("returned past the signal")

    monkeypatch.setattr(get_settings(), "index_enabled", False)
    monkeypatch.setattr(entrypoint, "_serve", serve_then_be_told_to_stop)
    monkeypatch.setattr(entrypoint, "close_session", lambda: done.append("session closed"))
    previous = signal.getsignal(signal.SIGTERM)
    try:
        with pytest.raises(SystemExit) as stopped:
            entrypoint.main()
    finally:
        signal.signal(signal.SIGTERM, previous)

    assert stopped.value.code == 0
    assert done == ["session closed"]
