"""A sync pass reads what changed since the last one, not the account again.

The first pass is the long one: every order is opened and every product card
read. After it an order whose outcome is settled is never opened twice, a card
is read once, and the archive is left at the first page that brings nothing
new — which is what makes a pass at every start affordable.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

import pytest

from index_pages import (
    ACCOUNT,
    PURCHASES_LIST,
    card,
    description,
    order_list,
    order_page,
    order_row,
    override,
    shipment,
    tiles,
    wishlists,
)
from ozon_mcp.errors import UpstreamError
from ozon_mcp.services import index
from ozon_mcp.services.index_sync import IndexSync

if TYPE_CHECKING:
    from collections.abc import Iterator

    from ozon_mcp.services.index_store import IndexStore
    from support import FakeSession

IN_FLIGHT = f"{ACCOUNT}-0903"
RECEIVED = f"{ACCOUNT}-0902"
OLD = f"{ACCOUNT}-0901"


def _account(session: FakeSession) -> None:
    """One order in flight, two in the archive, a favorite, a wishlist, three cards."""
    session.pages = {
        "/my/favorites/lists": wishlists((77, "На дачу")),
        PURCHASES_LIST: tiles(("100", "Кофемолка", "2 990 ₽"), ("200", "Джоггеры", "4 500 ₽")),
        "list=77": tiles(("501", "Мангал складной", "3 200 ₽")),
        "/my/favorites": tiles(("500", "Ёлка искусственная", "5 400 ₽")),
        "archiveOrdersStart": order_list(order_row("0901", "Получен 2 июля 2024")),
        "selectedTab=archive": order_list(order_row("0902", "Получен 11 августа"), more=True),
        "/my/orderlist": order_list(order_row("0903", "В пути")),
        f"order={IN_FLIGHT}": order_page(shipment("3", "В пути", "300", "Кабель USB-C", "450 ₽")),
        f"order={RECEIVED}": order_page(shipment("2", "Получен", "200", "Джоггеры", "4 020 ₽", "Размер: 50")),
        f"order={OLD}": order_page(shipment("1", "Получен", "100", "Кофемолка", "2 152 ₽")),
        "layout_container=pdpPage2column": description("Описание товара."),
        "/product/": card("Карточка", Материал="Сталь"),
    }


def _asked(session: FakeSession, fragment: str) -> int:
    return len([path for path in session.fetched if fragment in path])


def test_the_first_pass_reads_the_whole_account(session: FakeSession, index_store: IndexStore) -> None:
    _account(session)
    assert IndexSync(index_store).run_pass() is True
    status = index.index_status()
    assert (status.orders, status.order_items, status.purchases, status.saved_items) == (3, 3, 2, 2)
    assert (status.products, status.products_pending) == (5, 0)
    assert status.orders_complete is True
    assert status.orders_back_to == "2024-07-02"
    assert {state.source: (state.complete, state.error) for state in status.sources} == {
        "orders": (True, None),
        "products": (True, None),
        "purchases": (True, None),
        "saved": (True, None),
    }


def test_what_was_read_is_searchable(session: FakeSession, index_store: IndexStore) -> None:
    _account(session)
    IndexSync(index_store).run_pass()
    hit = index.search_index("джоггеры", "bought").bought[0]
    assert (hit.order_number, hit.price_paid, hit.variant, hit.received) == (RECEIVED, "4 020 ₽", "Размер: 50", True)
    assert hit.status_date is not None
    assert hit.status_date.endswith("-08-11")
    assert [hit.list_name for hit in index.search_index("мангал").saved] == ["На дачу"]
    assert index.search_index("сталь", "bought").bought[0].matched_in == "characteristics"


def test_a_settled_order_is_not_opened_twice(session: FakeSession, index_store: IndexStore) -> None:
    _account(session)
    sync = IndexSync(index_store)
    sync.run_pass()
    session.fetched.clear()
    sync.run_pass()
    assert _asked(session, f"order={RECEIVED}") == 0
    assert _asked(session, f"order={OLD}") == 0


def test_an_order_in_flight_is_read_again_until_it_settles(session: FakeSession, index_store: IndexStore) -> None:
    _account(session)
    sync = IndexSync(index_store)
    sync.run_pass()
    assert index.search_index("кабель").bought[0].received is None

    override(
        session,
        {
            "/my/orderlist": order_list(order_row("0903", "Получен 9 декабря")),
            f"order={IN_FLIGHT}": order_page(shipment("3", "Получен", "300", "Кабель USB-C", "450 ₽")),
        },
    )
    session.fetched.clear()
    sync.run_pass()
    hit = index.search_index("кабель").bought[0]
    assert (hit.received, hit.shipment_status) == (True, "Получен")
    assert _asked(session, f"order={IN_FLIGHT}") == 1

    session.fetched.clear()
    sync.run_pass()
    assert _asked(session, f"order={IN_FLIGHT}") == 0


def test_an_order_is_settled_only_when_every_parcel_is(session: FakeSession, index_store: IndexStore) -> None:
    # The archive row says «Получено» about one delivery group; the other parcel of the order is still on its way.
    _account(session)
    split = order_page(
        shipment("2", "Получен", "200", "Джоггеры", "4 020 ₽"),
        shipment("5", "В службе доставки", "250", "Ремень", "700 ₽"),
    )
    override(session, {f"order={RECEIVED}": split})
    sync = IndexSync(index_store)
    sync.run_pass()
    assert {
        hit.sku: hit.received for hit in index.search_index(None, "bought").bought if hit.order_number == RECEIVED
    } == {
        "200": True,
        "250": None,
    }

    session.fetched.clear()
    sync.run_pass()
    assert _asked(session, f"order={RECEIVED}") == 1, "an order with a parcel in flight was not read again"
    assert _asked(session, f"order={OLD}") == 0

    override(
        session,
        {
            f"order={RECEIVED}": order_page(
                shipment("2", "Получен", "200", "Джоггеры", "4 020 ₽"),
                shipment("5", "Получен", "250", "Ремень", "700 ₽"),
            )
        },
    )
    sync.run_pass()
    session.fetched.clear()
    sync.run_pass()
    assert _asked(session, f"order={RECEIVED}") == 0
    assert index.search_index("ремень").bought[0].received is True


def test_an_order_part_delivered_is_dated_by_the_delivery_that_arrived(
    session: FakeSession, index_store: IndexStore
) -> None:
    # One order, two rows: still on its way among the current orders, and received in the archive.
    _account(session)
    override(
        session,
        {
            "/my/orderlist": order_list(order_row("0902", "В пути")),
            f"order={RECEIVED}": order_page(
                shipment("2", "Получен", "200", "Джоггеры", "4 020 ₽"),
                shipment("5", "В пути", "250", "Ремень", "700 ₽"),
            ),
        },
    )
    IndexSync(index_store).run_pass()
    lines = {hit.sku: hit for hit in index.search_index(None, "bought").bought if hit.order_number == RECEIVED}
    assert lines["200"].status_date is not None
    assert lines["200"].status_date.endswith("-08-11")
    assert (lines["200"].received, lines["250"].received) == (True, None)


def test_an_order_without_lines_goes_by_the_rows_word(session: FakeSession, index_store: IndexStore) -> None:
    _account(session)
    override(session, {f"order={OLD}": order_page()})
    sync = IndexSync(index_store)
    sync.run_pass()
    session.fetched.clear()
    sync.run_pass()
    assert _asked(session, f"order={OLD}") == 0
    assert index.index_status().orders == 3


def test_rows_without_an_order_number_are_an_error_not_an_empty_archive(
    session: FakeSession, index_store: IndexStore
) -> None:
    _account(session)
    unreadable = order_row("0902", "Получено 11 августа")
    unreadable["rightBlock"] = {"products": {"products": []}}
    override(session, {"selectedTab=archive": order_list(unreadable)})
    assert IndexSync(index_store).run_pass() is False
    status = index.index_status()
    assert status.orders_complete is False
    orders_state = next(state for state in status.sources if state.source == "orders")
    assert orders_state.error is not None
    assert "no order number" in orders_state.error


def test_a_caught_up_archive_is_left_at_the_first_known_page(session: FakeSession, index_store: IndexStore) -> None:
    _account(session)
    sync = IndexSync(index_store)
    sync.run_pass()
    session.fetched.clear()
    sync.run_pass()
    assert _asked(session, "selectedTab=archive") == 1
    assert _asked(session, "archiveOrdersStart") == 0


def test_a_new_order_in_the_archive_is_picked_up(session: FakeSession, index_store: IndexStore) -> None:
    _account(session)
    sync = IndexSync(index_store)
    sync.run_pass()
    fresh = f"{ACCOUNT}-0904"
    override(
        session,
        {
            f"order={fresh}": order_page(shipment("4", "Отменён", "400", "Термос", "900 ₽")),
            "selectedTab=archive": order_list(
                order_row("0904", "Отменён 9 декабря"), order_row("0902", "Получен 11 августа"), more=True
            ),
        },
    )
    sync.run_pass()
    hit = index.search_index("термос").bought[0]
    assert (hit.order_number, hit.received) == (fresh, False)
    assert index.index_status().orders == 4


def test_an_interrupted_first_pass_resumes_where_the_index_ends(session: FakeSession, index_store: IndexStore) -> None:
    _account(session)
    answers: Iterator[Any] = iter([UpstreamError(502)])

    def older() -> dict[str, Any]:
        answer = next(answers, order_list(order_row("0901", "Получен 2 июля 2024")))
        if isinstance(answer, Exception):
            raise answer
        return answer

    override(session, {"archiveOrdersStart": older})
    sync = IndexSync(index_store)
    assert sync.run_pass() is False
    status = index.index_status()
    # The second archive page failed: the oldest order is not in, and the index knows it is short.
    assert (status.orders, status.orders_complete) == (2, False)

    session.fetched.clear()
    assert sync.run_pass() is True
    status = index.index_status()
    assert (status.orders, status.orders_complete) == (3, True)
    assert _asked(session, f"order={RECEIVED}") == 0
    assert _asked(session, f"order={OLD}") == 1


def test_a_product_card_is_read_once(session: FakeSession, index_store: IndexStore) -> None:
    _account(session)
    sync = IndexSync(index_store)
    sync.run_pass()
    assert _asked(session, "/product/") == 10  # five products, a card and a description each
    session.fetched.clear()
    sync.run_pass()
    assert _asked(session, "/product/") == 0


def test_a_product_that_appears_later_gets_its_card(session: FakeSession, index_store: IndexStore) -> None:
    _account(session)
    sync = IndexSync(index_store)
    sync.run_pass()
    override(session, {"/my/favorites": tiles(("500", "Ёлка искусственная", "5 400 ₽"), ("600", "Гирлянда", "700 ₽"))})
    session.fetched.clear()
    sync.run_pass()
    assert [path for path in session.fetched if "/product/" in path and "600" not in path] == []
    assert index.indexed_product("600") is not None


@pytest.mark.parametrize("passes", [1, 3, 5])
def test_a_card_ozon_no_longer_serves_is_asked_for_three_times(
    session: FakeSession, index_store: IndexStore, passes: int
) -> None:
    _account(session)
    override(session, {"/product/100/": card(None)})
    sync = IndexSync(index_store)
    for _ in range(passes):
        sync.run_pass()
    assert _asked(session, "/product/100/") == min(passes, 3)
    assert index.indexed_product("100") is None
    # The order line is still found by what the order says about it.
    assert index.search_index("кофемолка", "bought").bought[0].sku == "100"
