"""Fixtures shared by the suite.

Each service module holds its own reference to ``get_session``, so the fixture
rebinds it there; patching the definition alone would leave every already
imported name pointing at the real thing.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

import pytest

from ozon_mcp.dependencies import get_index_store, get_index_sync
from ozon_mcp.services import (
    cart,
    catalog,
    checkout,
    debug,
    favorites,
    finance,
    index,
    index_sync,
    monitoring,
    orders,
    selections,
    session as session_service,
)
from ozon_mcp.settings import get_settings
from support import FakeSession

if TYPE_CHECKING:
    from collections.abc import Iterator
    from pathlib import Path

    from ozon_mcp.services.index_store import IndexStore

_SERVICE_MODULES = (
    cart,
    catalog,
    checkout,
    debug,
    favorites,
    finance,
    index,
    index_sync,
    monitoring,
    orders,
    selections,
    session_service,
)


@pytest.fixture
def session(monkeypatch: pytest.MonkeyPatch) -> FakeSession:
    fake = FakeSession()
    for module in _SERVICE_MODULES:
        if hasattr(module, "get_session"):
            monkeypatch.setattr(module, "get_session", lambda: fake)
    return fake


@pytest.fixture
def writes_on(monkeypatch: pytest.MonkeyPatch) -> None:
    """Open the mutation gates for a test that exercises a write."""
    settings = get_settings()
    monkeypatch.setattr(settings, "enable_writes", True)
    monkeypatch.setattr(settings, "enable_orders", True)


@pytest.fixture
def index_store(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[IndexStore]:
    """An empty index turned on, in a file of its own, synced without pauses."""
    settings = get_settings()
    monkeypatch.setattr(settings, "index_enabled", True)
    monkeypatch.setattr(settings, "index_path", tmp_path / "index.sqlite")
    monkeypatch.setattr(settings, "index_pause_seconds", 0.0)
    get_index_sync.cache_clear()
    get_index_store.cache_clear()
    yield get_index_store()
    get_index_sync.cache_clear()
    get_index_store.cache_clear()
