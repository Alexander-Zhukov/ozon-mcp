"""The saved lists are mirrored, not accumulated.

A product taken out of favorites, or a wishlist deleted, has to leave the index
on the next pass — an index that only ever grows answers "it is in your
wishlist" about something removed a month ago.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from index_pages import PURCHASES_LIST, override, tiles, wishlists
from ozon_mcp.models.enums import IndexSource
from ozon_mcp.services import index
from ozon_mcp.services.index_sync import IndexSync
from support import page

if TYPE_CHECKING:
    from ozon_mcp.services.index_store import IndexStore
    from support import FakeSession

UUID = "01a05d2c-845c-7190-b203-a347bb6482e5"
OWNER = "0ad3ae61-5dfb-4064-9d4a-da8fb069b8c6"
SELECTIONS = page(
    cellList={
        "cells": [
            {
                "type": "dsCell",
                "dsCell": {
                    "centerBlock": {"title": {"text": "Расходники"}, "subtitle": {"text": "1 товар • Личная подборка"}},
                    "common": {"action": {"link": f"https://www.ozon.ru/selections/view/{UUID}?uId={OWNER}"}},
                },
            }
        ]
    }
)
SHELL = page(paginator={"nextPage": f"/selections/view/{UUID}?layout_page_index=2&start_page_id={'ab' * 16}"})


def _lists(session: FakeSession) -> None:
    session.pages = {
        "layout_container=selection_items_next_container": tiles(("700", "Фильтр для воды", "1 100 ₽")),
        "/selections/view": SHELL,
        "/selections/list": SELECTIONS,
        "/my/favorites/lists": wishlists((77, "На дачу"), (78, "Подарки")),
        PURCHASES_LIST: tiles(),
        "list=77": tiles(("501", "Мангал складной", "3 200 ₽")),
        "list=78": tiles(("502", "Плед", "1 900 ₽"), ("503", "Свеча", "400 ₽")),
        "/my/favorites": tiles(("500", "Ёлка", "5 400 ₽"), ("504", "Гирлянда", "700 ₽")),
    }


def _saved() -> set[tuple[IndexSource, str | None, str]]:
    return {(hit.source, hit.list_name, hit.sku) for hit in index.search_index(None, "saved").saved}


def test_every_kind_of_list_is_read(session: FakeSession, index_store: IndexStore) -> None:
    _lists(session)
    IndexSync(index_store).run_pass()
    assert _saved() == {
        (IndexSource.FAVORITES, None, "500"),
        (IndexSource.FAVORITES, None, "504"),
        (IndexSource.WISHLIST, "На дачу", "501"),
        (IndexSource.WISHLIST, "Подарки", "502"),
        (IndexSource.WISHLIST, "Подарки", "503"),
        (IndexSource.SELECTION, "Расходники", "700"),
    }


def test_a_wishlist_is_addressed_by_its_id(session: FakeSession, index_store: IndexStore) -> None:
    _lists(session)
    IndexSync(index_store).run_pass()
    hit = index.search_index("плед").saved[0]
    assert (hit.list_id, hit.price) == ("78", "1 900 ₽")
    assert index.search_index("ёлка").saved[0].list_id is None


def test_a_product_taken_out_of_a_list_leaves_the_index(session: FakeSession, index_store: IndexStore) -> None:
    _lists(session)
    sync = IndexSync(index_store)
    sync.run_pass()
    override(
        session,
        {"list=78": tiles(("502", "Плед", "1 900 ₽")), "/my/favorites": tiles(("500", "Ёлка", "4 900 ₽"))},
    )
    sync.run_pass()
    assert (IndexSource.WISHLIST, "Подарки", "503") not in _saved()
    assert (IndexSource.FAVORITES, None, "504") not in _saved()
    # And what stayed carries the price of this read, not of the first.
    assert index.search_index("ёлка").saved[0].price == "4 900 ₽"


def test_a_deleted_list_leaves_with_its_products(session: FakeSession, index_store: IndexStore) -> None:
    _lists(session)
    sync = IndexSync(index_store)
    sync.run_pass()
    override(session, {"/my/favorites/lists": wishlists((77, "На дачу")), "/selections/list": page()})
    sync.run_pass()
    assert {(source, name) for source, name, _ in _saved()} == {
        (IndexSource.FAVORITES, None),
        (IndexSource.WISHLIST, "На дачу"),
    }


def test_a_renamed_list_is_known_by_its_new_name(session: FakeSession, index_store: IndexStore) -> None:
    _lists(session)
    sync = IndexSync(index_store)
    sync.run_pass()
    override(session, {"/my/favorites/lists": wishlists((77, "Дача 2027"), (78, "Подарки"))})
    sync.run_pass()
    assert index.search_index("мангал").saved[0].list_name == "Дача 2027"
