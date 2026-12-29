"""The sync runs in the background and never holds the session for long.

The session has one worker thread, shared with every tool call. A pass that
took it for its whole length would freeze the server for the hour the first
pass lasts — so each request is a job of its own, a page is fetched only when
the walk asks for it, and a search does not touch the session at all.
"""

from __future__ import annotations

import asyncio
import threading
import time
from typing import TYPE_CHECKING

import pytest

from index_pages import PURCHASES_LIST, fill, order_list, order_row, tiles
from ozon_mcp.dependencies import get_executor, get_index_sync
from ozon_mcp.services import catalog, index, orders, session as session_service
from ozon_mcp.services.index_sync import IndexSync
from ozon_mcp.settings import get_settings
from ozon_mcp.tools import index as index_tools

if TYPE_CHECKING:
    from collections.abc import Callable

    from ozon_mcp.services.index_store import IndexStore
    from support import FakeSession

_PATIENCE_SECONDS = 5.0


def _eventually(condition: Callable[[], bool]) -> bool:
    deadline = time.monotonic() + _PATIENCE_SECONDS
    while time.monotonic() < deadline:
        if condition():
            return True
        time.sleep(0.01)
    return condition()


def _account(session: FakeSession) -> None:
    session.pages = {
        PURCHASES_LIST: tiles(("200", "Джоггеры", "4 500 ₽")),
        "/my/favorites": tiles(("500", "Ёлка", "5 400 ₽")),
    }


def test_a_tile_page_is_fetched_only_when_asked_for(session: FakeSession) -> None:
    session.pages = {
        "layout_page_index=2": tiles(("2", "Второй", "1 ₽")),
        "/my/favorites": tiles(("1", "Первый", "1 ₽"), paginator="/my/favorites?layout_page_index=2"),
    }
    walk = catalog.walk_tiles("/my/favorites")
    assert session.fetched == []
    first, _ = next(walk)
    assert ([tile.sku for tile in first], len(session.fetched)) == (["1"], 1)
    second, _ = next(walk)
    assert ([tile.sku for tile in second], len(session.fetched)) == (["2"], 2)


def test_an_archive_page_is_fetched_only_when_asked_for(session: FakeSession) -> None:
    session.pages = {
        "archiveOrdersStart": order_list(order_row("0901", "Получен 2 июля 2024")),
        "selectedTab=archive": order_list(order_row("0902", "Получен 11 августа"), more=True),
    }
    walk = orders.walk_archive()
    assert session.fetched == []
    next(walk)
    assert len(session.fetched) == 1
    assert [len(page) for page in walk] == [1]
    assert len(session.fetched) == 2


def test_every_request_of_a_pass_is_a_job_of_its_own(
    session: FakeSession, index_store: IndexStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    _account(session)
    sync = IndexSync(index_store)
    longest = 0
    call = sync._call

    def counted[T](work: Callable[[], T]) -> T:
        nonlocal longest
        before = len(session.fetched)
        result = call(work)
        longest = max(longest, len(session.fetched) - before)
        return result

    monkeypatch.setattr(sync, "_call", counted)
    sync.run_pass()
    assert len(session.fetched) > 5
    assert longest == 1


async def test_a_search_answers_while_the_session_is_busy(index_store: IndexStore) -> None:
    fill(index_store)
    release = threading.Event()
    busy = get_executor().submit(release.wait, _PATIENCE_SECONDS)
    try:
        answer = await asyncio.wait_for(index_tools.search_index("кофемолка"), timeout=_PATIENCE_SECONDS)
        product = await asyncio.wait_for(index_tools.indexed_product("100"), timeout=_PATIENCE_SECONDS)
        status = await asyncio.wait_for(index_tools.index_status(), timeout=_PATIENCE_SECONDS)
    finally:
        release.set()
        busy.result()
    assert [hit.sku for hit in answer.bought] == ["100"]
    assert product is not None
    assert status.orders == 3


def test_a_started_sync_passes_once_and_again_when_asked(session: FakeSession, index_store: IndexStore) -> None:
    _account(session)
    sync = get_index_sync()
    sync.start()
    try:
        assert _eventually(lambda: index.index_status().purchases == 1 and not sync.running)
        first = len(session.fetched)
        # The refresh interval is hours away; only a request brings the next pass.
        time.sleep(0.05)
        assert len(session.fetched) == first
        index.sync_index()
        assert _eventually(lambda: len(session.fetched) > first)
    finally:
        sync.stop()


def test_starting_twice_runs_one_thread(session: FakeSession, index_store: IndexStore) -> None:
    _account(session)
    sync = get_index_sync()
    before = {thread.name for thread in threading.enumerate()}
    sync.start()
    sync.start()
    try:
        started = [thread for thread in threading.enumerate() if thread.name == "ozon-index"]
        assert len(started) == 1 + ("ozon-index" in before)
    finally:
        sync.stop()


def test_a_stopped_sync_reads_nothing(session: FakeSession, index_store: IndexStore) -> None:
    _account(session)
    sync = IndexSync(index_store)
    sync.stop()
    assert sync.run_pass() is False
    assert session.fetched == []
    assert index.index_status().sources == []


def test_the_pause_separates_the_requests(
    session: FakeSession, index_store: IndexStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    _account(session)
    monkeypatch.setattr(get_settings(), "index_pause_seconds", 0.02)
    started = time.monotonic()
    IndexSync(index_store).run_pass()
    # Each wait is at least half of the average asked for.
    assert time.monotonic() - started >= 0.01 * len(session.fetched)


@pytest.mark.parametrize("enabled", [True, False])
def test_the_session_status_says_whether_the_index_is_on(
    session: FakeSession, monkeypatch: pytest.MonkeyPatch, *, enabled: bool
) -> None:
    monkeypatch.setattr(get_settings(), "index_enabled", enabled)
    assert session_service.session_status().index_enabled is enabled
