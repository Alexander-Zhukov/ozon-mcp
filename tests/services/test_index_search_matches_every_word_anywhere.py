"""A query matches word by word, as substrings, wherever the product is described.

People remember a purchase by a fragment — half a model number, a material, the
seller — and not in Ozon's spelling, so the words are folded for case and «ё»,
matched anywhere in the row, and looked for in the stored card as well.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

import pytest

from index_pages import fill
from ozon_mcp.models.enums import IndexSource
from ozon_mcp.services import index
from ozon_mcp.services.index_store import fold

if TYPE_CHECKING:
    from ozon_mcp.services.index_store import IndexStore


@pytest.fixture
def filled(index_store: IndexStore) -> IndexStore:
    fill(index_store)
    return index_store


def _bought(query: str) -> list[str]:
    return [hit.sku for hit in index.search_index(query, "bought").bought]


def _saved(query: str) -> list[str]:
    return [hit.sku for hit in index.search_index(query, "saved").saved]


def test_text_is_folded_for_case_yo_and_spacing() -> None:
    assert fold("  Ёлка   ИСКУССТВЕННАЯ ", None, "180 см") == "елка искусственная 180 см"


@pytest.mark.parametrize(
    ("query", "skus"),
    [
        ("джоггеры", ["200", "201"]),
        ("ДЖОГГЕРЫ", ["200", "201"]),
        ("жогг", ["200", "201"]),
        ("TSM6A", ["100"]),
        ("bosch кофемолка", ["100"]),
        ("кофемолка джоггеры", []),
        ("чёрный", ["200"]),
        ("черный 50", ["200"]),
        ("провода", ["300"]),
        ("", ["300", "200", "201", "100", "900"]),
    ],
)
def test_bought_matches_title_variant_and_seller(filled: IndexStore, query: str, skus: list[str]) -> None:
    assert _bought(query) == skus


@pytest.mark.parametrize(
    ("query", "skus"), [("елка", ["500"]), ("Ёлка", ["500"]), ("мангал", ["501"]), ("искусств", ["500"])]
)
def test_saved_matches_the_same_way(filled: IndexStore, query: str, skus: list[str]) -> None:
    assert _saved(query) == skus


def test_a_word_found_only_in_the_description_says_so(filled: IndexStore) -> None:
    hit = index.search_index("нержавеющей", "bought").bought[0]
    assert (hit.sku, hit.matched_in) == ("100", "description")


def test_a_word_found_only_in_the_characteristics_says_so(filled: IndexStore) -> None:
    hit = index.search_index("словения", "bought").bought[0]
    assert (hit.sku, hit.matched_in) == ("100", "characteristics")
    saved = index.search_index("сталь", "saved").saved[0]
    assert (saved.sku, saved.matched_in) == ("501", "characteristics")


def test_a_match_in_the_row_itself_names_no_other_place(filled: IndexStore) -> None:
    assert index.search_index("кофемолка", "bought").bought[0].matched_in is None


def test_words_may_be_split_between_the_row_and_the_card(filled: IndexStore) -> None:
    hit = index.search_index("bosch 180 словения", "bought").bought[0]
    assert hit.sku == "100"


def test_like_wildcards_in_a_query_are_literal(filled: IndexStore) -> None:
    # "%" and "_" mean "anything" to SQLite; typed by a person they are text.
    assert _bought("100%_прозрачный") == ["900"]
    assert _bought("%") == ["900"]
    assert _bought("_") == ["900"]


def test_a_purchase_without_an_indexed_order_is_named_as_such(filled: IndexStore) -> None:
    hit = index.search_index("чехол", "bought").bought[0]
    assert hit.source is IndexSource.PURCHASES
    assert hit.price_now == "199 ₽"
    assert hit.price_paid is None
    assert hit.received is None


def test_a_purchase_that_an_order_holds_is_listed_once(filled: IndexStore) -> None:
    hits = index.search_index("кофемолка", "bought").bought
    assert [(hit.sku, hit.source) for hit in hits] == [("100", IndexSource.ORDER)]


def test_one_product_in_two_places_is_reported_in_both(filled: IndexStore) -> None:
    answer = index.search_index("кофемолка")
    assert [hit.order_number for hit in answer.bought] == ["1-0001"]
    assert [(hit.source, hit.list_name) for hit in answer.saved] == [(IndexSource.SELECTION, "Расходники")]


def test_the_limit_bounds_each_side(filled: IndexStore) -> None:
    answer = index.search_index(None, limit=2)
    assert [hit.sku for hit in answer.bought] == ["300", "200"]
    assert len(answer.saved) == 2
