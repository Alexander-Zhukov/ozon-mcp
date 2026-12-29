"""A list that serves its last page again and again is at its end.

Past the end some lists answer with the page already read, for as long as they
are asked. The walk took each for a continuation and stopped only at its cap of
two hundred pages — on every sync pass, day after day.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from index_pages import order_list, order_row, tiles
from ozon_mcp.services import catalog, orders

if TYPE_CHECKING:
    from support import FakeSession

NEXT = "/my/favorites?layout_page_index=2"


def test_a_repeated_page_of_products_ends_the_walk(session: FakeSession) -> None:
    session.pages = {
        "layout_page_index=2": tiles(("2", "Второй", "1 ₽"), paginator=NEXT),
        "/my/favorites": tiles(("1", "Первый", "1 ₽"), paginator=NEXT),
    }
    read = [tile.sku for fresh, _ in catalog.walk_tiles("/my/favorites") for tile in fresh]
    assert read == ["1", "2"]
    assert len(session.fetched) == 3


def test_a_page_that_brings_something_new_is_followed(session: FakeSession) -> None:
    session.pages = {
        "layout_page_index=3": tiles(("3", "Третий", "1 ₽")),
        "layout_page_index=2": tiles(("1", "Первый", "1 ₽"), ("2", "Второй", "1 ₽"), paginator=NEXT.replace("2", "3")),
        "/my/favorites": tiles(("1", "Первый", "1 ₽"), paginator=NEXT),
    }
    assert [tile.sku for fresh, _ in catalog.walk_tiles("/my/favorites") for tile in fresh] == ["1", "2", "3"]


def test_a_repeated_page_of_orders_ends_the_walk(session: FakeSession) -> None:
    session.pages = {"/my/orderlist": order_list(order_row("0902", "Получено 11 августа"), more=True)}
    assert len(list(orders.walk_archive())) == 1
    assert len(session.fetched) == 2
