"""Price, date and outcome narrow a search, and only where they have a meaning.

The price paid, the date and the outcome live on an order line. A row of
«Купленные товары» with no order behind it has none of them, and a saved item
has a listed price only — so a filter leaves out what cannot answer it instead
of letting it through unfiltered.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

import pytest

from index_pages import fill
from ozon_mcp.models.enums import IndexSource
from ozon_mcp.services import index

if TYPE_CHECKING:
    from ozon_mcp.services.index_store import IndexStore


@pytest.fixture
def filled(index_store: IndexStore) -> IndexStore:
    fill(index_store)
    return index_store


def test_orders_come_newest_first_with_those_in_flight_on_top(filled: IndexStore) -> None:
    hits = index.search_index(None, "bought").bought
    assert [(hit.order_number, hit.status_date) for hit in hits if hit.source is IndexSource.ORDER] == [
        ("1-0003", None),
        ("1-0002", "2026-08-11"),
        ("1-0002", "2026-08-11"),
        ("1-0001", "2024-07-02"),
    ]


@pytest.mark.parametrize(
    ("price_min", "price_max", "skus"),
    [
        (4000, None, ["200"]),
        (None, 500, ["300"]),
        (2152, 2153, ["100"]),
        (2153, 3000, []),
        (3100, 3100, ["201"]),
        (None, 0, []),
    ],
)
def test_the_price_filter_is_on_the_price_paid(
    filled: IndexStore, price_min: int | None, price_max: int | None, skus: list[str]
) -> None:
    hits = index.search_index(None, "bought", price_min=price_min, price_max=price_max).bought
    assert [hit.sku for hit in hits] == skus


def test_a_price_filter_leaves_out_purchases_priced_at_todays_price(filled: IndexStore) -> None:
    # The 199 ₽ case is today's catalogue price, not what was paid for it.
    assert index.search_index("чехол", "bought", price_max=1000).bought == []


def test_saved_items_are_filtered_on_their_listed_price(filled: IndexStore) -> None:
    hits = index.search_index(None, "saved", price_min=3000, price_max=4000).saved
    assert [hit.sku for hit in hits] == ["501"]


@pytest.mark.parametrize(
    ("date_from", "date_to", "orders"),
    [
        ("2026-01-01", None, ["1-0002", "1-0002"]),
        (None, "2025-12-31", ["1-0001"]),
        ("2024-07-02", "2024-07-02", ["1-0001"]),
        ("2024-07-03", "2026-08-10", []),
    ],
)
def test_without_an_order_date_the_window_falls_on_the_status_date(
    filled: IndexStore, date_from: str | None, date_to: str | None, orders: list[str]
) -> None:
    hits = index.search_index(None, date_from=date_from, date_to=date_to).bought
    assert [hit.order_number for hit in hits] == orders


def test_a_date_leaves_out_everything_that_has_none(filled: IndexStore) -> None:
    answer = index.search_index(None, date_from="2020-01-01")
    assert all(hit.source is IndexSource.ORDER and hit.status_date for hit in answer.bought)
    assert answer.saved == []


@pytest.mark.parametrize(("received", "skus"), [(True, ["200", "100"]), (False, ["201"])])
def test_the_outcome_is_the_parcels(filled: IndexStore, *, received: bool, skus: list[str]) -> None:
    answer = index.search_index(None, received=received)
    assert [hit.sku for hit in answer.bought] == skus
    assert answer.saved == []


def test_filters_combine(filled: IndexStore) -> None:
    hits = index.search_index("джоггеры", date_from="2026-08-01", received=True, price_min=4000).bought
    assert [(hit.sku, hit.price_paid, hit.variant) for hit in hits] == [("200", "4 020 ₽", "Размер: 50, чёрный")]


@pytest.mark.parametrize(("scope", "bought", "saved"), [("bought", 1, 0), ("saved", 0, 1), ("all", 1, 1)])
def test_the_scope_picks_the_side(filled: IndexStore, scope: str, bought: int, saved: int) -> None:
    answer = index.search_index("кофемолка", scope)
    assert (len(answer.bought), len(answer.saved)) == (bought, saved)
