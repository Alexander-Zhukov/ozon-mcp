"""While a login waits for its code, nothing takes the browser away from it.

A signed-out profile is normally put back from the kept copy, and restoring
closes the browser. Between start_login and submit_login_code the browser is
holding the form the code goes into — so any other call that arrived in that
window closed the form, and the code the owner had just been sent had nowhere
to go.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

import pytest

from ozon_mcp.errors import SessionExpiredError
from ozon_mcp.session.transport import OzonSession

if TYPE_CHECKING:
    from pathlib import Path


class _Page:
    def on(self, *_: Any) -> None: ...

    def evaluate(self, *_: Any) -> None: ...

    def wait_for_timeout(self, _: int) -> None: ...


class _Context:
    def cookies(self) -> list[dict[str, str]]:
        return []


class _SignedOut(OzonSession):
    """A session whose profile is signed out, recording whether it was restored."""

    def __init__(self, profile: Path) -> None:
        super().__init__(profile)
        self.restored = 0
        self._page = _Page()
        self._context = _Context()

    def _launch_browser(self) -> None: ...

    def restore_profile(self) -> bool:
        self.restored += 1
        return True


def test_a_signed_out_profile_is_restored_from_the_copy(tmp_path: Path) -> None:
    session = _SignedOut(tmp_path / "profile")
    with pytest.raises(SessionExpiredError):
        session._bootstrap()
    assert session.restored == 1


def test_it_is_left_alone_while_a_login_waits_for_its_code(tmp_path: Path) -> None:
    session = _SignedOut(tmp_path / "profile")
    session._logging_in = True
    session._bootstrap()
    assert session.restored == 0
    assert session.logging_in is True
