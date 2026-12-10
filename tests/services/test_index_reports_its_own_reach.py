"""An answer from the index says how much of the account the index has read.

"Nothing found" out of an index that holds three months of orders is not the
answer it is out of one that holds all of them, and a caller cannot tell the
two apart unless the answer says which it is.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

import pytest

from index_pages import fill
from ozon_mcp.errors import IndexDisabledError
from ozon_mcp.services import index
from ozon_mcp.services.index_sync import SOURCE_ORDERS, SOURCE_PRODUCTS
from ozon_mcp.settings import get_settings

if TYPE_CHECKING:
    from ozon_mcp.services.index_store import IndexStore


def test_a_disabled_index_says_so_and_refuses_to_search(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(get_settings(), "index_enabled", False)
    assert index.index_status().enabled is False
    for call in (index.search_index, index.sync_index, lambda: index.indexed_product("100")):
        with pytest.raises(IndexDisabledError, match=r"\[index_disabled\]"):
            call()


def test_an_empty_index_is_enabled_and_empty(index_store: IndexStore) -> None:
    status = index.index_status()
    assert status.enabled is True
    assert (status.orders, status.purchases, status.saved_items, status.products) == (0, 0, 0, 0)
    assert status.orders_complete is False
    assert status.orders_back_to is None
    assert status.sources == []
    assert index.search_index("что угодно").bought == []


def test_the_counts_and_the_reach_are_reported(index_store: IndexStore) -> None:
    fill(index_store)
    status = index.index_status()
    assert (status.orders, status.order_items, status.purchases, status.saved_items) == (3, 4, 2, 3)
    assert status.orders_back_to == "2024-07-02"
    # Cards stored for 100 and 501; 200, 201, 300, 500 and 900 are still to read.
    assert (status.products, status.products_pending) == (2, 5)


def test_the_archive_is_complete_only_once_it_was_read_to_its_end(index_store: IndexStore) -> None:
    index_store.mark(SOURCE_ORDERS, complete=False)
    assert index.index_status().orders_complete is False
    index_store.mark(SOURCE_ORDERS, complete=True)
    assert index.index_status().orders_complete is True
    # A later pass that stopped early does not unread what was read.
    index_store.mark(SOURCE_ORDERS, complete=False)
    assert index.index_status().orders_complete is True


def test_a_failed_source_keeps_its_last_success_and_names_the_failure(index_store: IndexStore) -> None:
    index_store.mark(SOURCE_PRODUCTS, complete=True)
    succeeded_at = index.index_status().sources[0].synced_at
    index_store.mark(SOURCE_PRODUCTS, complete=False, error="[rate_limited] slow down")
    state = index.index_status().sources[0]
    assert (state.synced_at, state.complete, state.error) == (succeeded_at, True, "[rate_limited] slow down")
    index_store.mark(SOURCE_PRODUCTS, complete=True)
    assert index.index_status().sources[0].error is None


def test_every_search_answer_carries_the_status(index_store: IndexStore) -> None:
    fill(index_store)
    status = index.search_index("кофемолка").status
    assert (status.enabled, status.orders, status.products_pending) == (True, 3, 5)


def test_a_stored_card_is_returned_as_it_was_read(index_store: IndexStore) -> None:
    fill(index_store)
    product = index.indexed_product("501")
    assert product is not None
    assert product.description == "Толщина стенки 3 мм."
    assert [(item.name, item.value) for item in product.characteristics] == [("Материал", "Сталь")]
    assert product.available is False
    assert product.synced_at


def test_a_product_without_a_card_is_none_not_an_empty_card(index_store: IndexStore) -> None:
    fill(index_store)
    assert index.indexed_product("200") is None
    assert index.indexed_product("no-such-sku") is None


def test_the_index_file_is_private(index_store: IndexStore) -> None:
    assert get_settings().index_path.stat().st_mode & 0o777 == 0o600
