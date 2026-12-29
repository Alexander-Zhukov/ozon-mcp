"""A cookie rotated over HTTP goes back to the browser as the cookie it replaces.

Set by value alone it has no expiry, and Chromium does not write such a cookie
to the profile: the token would be gone the next time the browser starts.
"""

from __future__ import annotations

from types import SimpleNamespace
from typing import TYPE_CHECKING, Any

from ozon_mcp.session.transport import OzonSession

if TYPE_CHECKING:
    from pathlib import Path

HELD = {
    "name": "__Secure-refresh-token",
    "value": "old",
    "domain": ".ozon.ru",
    "path": "/",
    "expires": 1830000000,
    "httpOnly": True,
    "secure": True,
    "sameSite": "None",
}


class _Context:
    def __init__(self) -> None:
        self.added: list[dict[str, Any]] = []

    def cookies(self) -> list[dict[str, Any]]:
        return [dict(HELD)]

    def add_cookies(self, cookies: list[dict[str, Any]]) -> None:
        self.added += cookies


def _with(tmp_path: Path, jar: dict[str, str]) -> tuple[OzonSession, _Context]:
    session = OzonSession(tmp_path)
    context = _Context()
    session._context = context
    held = [SimpleNamespace(name=f"__Secure-{name}", value=value) for name, value in jar.items()]
    session._http = SimpleNamespace(cookies=SimpleNamespace(jar=held))
    session._synced = {"__Secure-refresh-token": "old"}
    return session, context


def test_the_new_value_keeps_the_expiry_and_the_flags(tmp_path: Path) -> None:
    session, context = _with(tmp_path, {"refresh-token": "new"})
    session.save_state()
    assert context.added == [{**HELD, "value": "new"}]


def test_a_cookie_that_did_not_change_is_left_alone(tmp_path: Path) -> None:
    session, context = _with(tmp_path, {"refresh-token": "old"})
    session.save_state()
    assert context.added == []


def test_a_guest_session_is_not_written_over_the_account(tmp_path: Path) -> None:
    session, context = _with(tmp_path, {"user-id": "0", "refresh-token": "guest"})
    session.save_state()
    assert context.added == []
