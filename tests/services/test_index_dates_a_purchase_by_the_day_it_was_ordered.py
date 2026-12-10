"""«When did I buy this» is the day the order was placed, and «how many» is on the order.

The order list knows a status date only — when a delivery was received — so the
index takes the day the order was placed from the order's own page, files and
filters by it, and falls back to the status date where Ozon states nothing else.
"""

from __future__ import annotations

import sqlite3

from index_pages import line, order
from ozon_mcp.dependencies import get_index_store
from ozon_mcp.models.enums import OrderState
from ozon_mcp.services import index
from ozon_mcp.services.index_store import IndexStore
from ozon_mcp.settings import get_settings


def _fill(store: IndexStore) -> None:
    store.put_order(
        "1-0003",
        order("1-0003", None, OrderState.ACTIVE),
        [line("300", "Кабель", "450 ₽", received=None, quantity=2, ordered_at="2026-12-08")],
        final=False,
    )
    store.put_order(
        "1-0002",
        order("1-0002", "2026-12-05"),
        [line("200", "Джоггеры", "4 020 ₽", quantity=1, ordered_at="2026-11-28", status_date="2026-12-04")],
        final=True,
    )
    store.put_order("1-0001", order("1-0001", "2024-07-02"), [line("100", "Кофемолка", "2 152 ₽")], final=True)


def test_a_hit_says_when_it_was_ordered_how_many_and_when_it_settled(index_store: IndexStore) -> None:
    _fill(index_store)
    hit = index.search_index("джоггеры").bought[0]
    assert (hit.ordered_at, hit.quantity, hit.status_date) == ("2026-11-28", 1, "2026-12-04")


def test_an_order_in_flight_is_dated_too(index_store: IndexStore) -> None:
    _fill(index_store)
    hit = index.search_index("кабель").bought[0]
    assert (hit.ordered_at, hit.quantity, hit.status_date, hit.received) == ("2026-12-08", 2, None, None)


def test_the_window_is_on_the_day_ordered_not_the_day_received(index_store: IndexStore) -> None:
    _fill(index_store)
    november = index.search_index(None, date_from="2026-11-01", date_to="2026-11-30").bought
    assert [hit.sku for hit in november] == ["200"]
    december = index.search_index(None, date_from="2026-12-01", date_to="2026-12-31").bought
    assert [hit.sku for hit in december] == ["300"]


def test_an_order_with_no_day_of_its_own_is_found_by_its_status_date(index_store: IndexStore) -> None:
    _fill(index_store)
    hits = index.search_index(None, date_from="2024-07-01", date_to="2024-07-31").bought
    assert [(hit.sku, hit.ordered_at, hit.status_date) for hit in hits] == [("100", None, "2024-07-02")]


def test_lines_come_newest_ordered_first(index_store: IndexStore) -> None:
    _fill(index_store)
    assert [hit.sku for hit in index.search_index(None, "bought").bought] == ["300", "200", "100"]


def test_the_reach_is_the_day_the_oldest_order_was_placed(index_store: IndexStore) -> None:
    _fill(index_store)
    assert index.index_status().orders_back_to == "2024-07-02"


def test_a_later_read_without_the_day_keeps_it(index_store: IndexStore) -> None:
    _fill(index_store)
    index_store.put_order("1-0002", order("1-0002", "2026-12-05"), [line("200", "Джоггеры", "4 020 ₽")], final=True)
    assert index.search_index("джоггеры").bought[0].ordered_at == "2026-11-28"


def test_an_index_of_another_schema_is_rebuilt_not_read(index_store: IndexStore) -> None:
    _fill(index_store)
    path = get_settings().index_path
    with sqlite3.connect(path) as db:
        db.execute("PRAGMA user_version = 0")
        db.execute("ALTER TABLE orders DROP COLUMN ordered_at")
    db.close()
    get_index_store.cache_clear()
    rebuilt = IndexStore(path)
    assert rebuilt.counts()["orders"] == 0
    _fill(rebuilt)
    assert index.search_index("джоггеры").bought[0].ordered_at == "2026-11-28"
