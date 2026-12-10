"""One source failing does not cost the others, and the index says what failed.

Ozon refusing the favorites page says nothing about the orders, so a pass goes
on past a failed source and reports it. A signed-out session is the exception:
nothing will answer, so the pass stops and waits for a login.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any, NoReturn

from index_pages import ACCOUNT, PURCHASES_LIST, card, order_list, order_page, order_row, override, shipment, tiles
from ozon_mcp.errors import SessionExpiredError, UpstreamError
from ozon_mcp.services import index
from ozon_mcp.services.index_sync import IndexSync
from ozon_mcp.utils.observability import INDEX_LAST_RUN_SUCCESS, INDEX_ROWS

if TYPE_CHECKING:
    from ozon_mcp.services.index_store import IndexStore
    from support import FakeSession

ORDER = f"{ACCOUNT}-0902"


def _unavailable() -> NoReturn:
    raise UpstreamError(502)


def _gone() -> NoReturn:
    raise UpstreamError(404)


def _signed_out() -> NoReturn:
    raise SessionExpiredError


def _account(session: FakeSession, **overrides: Any) -> None:
    session.pages = {
        PURCHASES_LIST: tiles(("200", "Джоггеры", "4 500 ₽")),
        "/my/favorites": tiles(("500", "Ёлка", "5 400 ₽")),
        "selectedTab=archive": order_list(order_row("0902", "Получен 11 августа")),
        f"order={ORDER}": order_page(shipment("2", "Получен", "200", "Джоггеры", "4 020 ₽")),
        "/product/": card("Карточка"),
    }
    override(session, overrides)


def _states() -> dict[str, tuple[bool, bool]]:
    return {state.source: (state.complete, state.error is not None) for state in index.index_status().sources}


def test_the_other_sources_are_still_read(session: FakeSession, index_store: IndexStore) -> None:
    _account(session, **{"/my/favorites": _unavailable})
    assert IndexSync(index_store).run_pass() is False
    assert _states() == {
        "saved": (False, True),
        "orders": (True, False),
        "purchases": (True, False),
        "products": (True, False),
    }
    assert index.search_index("джоггеры").bought[0].order_number == ORDER


def test_the_failure_is_named_with_its_code(session: FakeSession, index_store: IndexStore) -> None:
    _account(session, **{"/my/favorites": _unavailable})
    IndexSync(index_store).run_pass()
    saved = next(state for state in index.index_status().sources if state.source == "saved")
    assert saved.error is not None
    assert saved.error.startswith("[upstream_unavailable]")
    assert saved.synced_at is None


def test_the_next_pass_recovers_and_clears_the_error(session: FakeSession, index_store: IndexStore) -> None:
    _account(session, **{"/my/favorites": _unavailable})
    sync = IndexSync(index_store)
    sync.run_pass()
    _account(session)
    assert sync.run_pass() is True
    assert _states()["saved"] == (True, False)
    assert [hit.sku for hit in index.search_index("ёлка").saved] == ["500"]


def test_a_failed_list_keeps_what_the_last_good_read_brought(session: FakeSession, index_store: IndexStore) -> None:
    _account(session)
    sync = IndexSync(index_store)
    sync.run_pass()
    _account(session, **{"/my/favorites": _unavailable})
    sync.run_pass()
    assert [hit.sku for hit in index.search_index("ёлка").saved] == ["500"]


def test_a_signed_out_session_stops_the_pass(session: FakeSession, index_store: IndexStore) -> None:
    _account(session, **{"/my/favorites": _signed_out})
    assert IndexSync(index_store).run_pass() is False
    assert not any("orderlist" in path for path in session.fetched), "the pass went on with nobody signed in"
    assert _states() == {"saved": (False, True)}


def test_cards_failing_in_a_row_end_the_card_run(session: FakeSession, index_store: IndexStore) -> None:
    many = [(str(1000 + number), f"Товар {number}", "100 ₽") for number in range(12)]
    _account(session, **{"/product/": _unavailable})
    override(session, {"/my/favorites": tiles(*many)})
    assert IndexSync(index_store).run_pass() is False
    # Five refusals in a row is Ozon refusing, not five missing cards.
    assert len([path for path in session.fetched if "/product/" in path]) == 5
    assert _states()["products"] == (False, True)


def test_a_single_failing_card_does_not_end_the_run(session: FakeSession, index_store: IndexStore) -> None:
    _account(session, **{"/product/200/": _unavailable})
    assert IndexSync(index_store).run_pass() is True
    assert index.indexed_product("500") is not None
    assert index.indexed_product("200") is None
    assert index.index_status().products_pending == 0


def test_the_outcome_of_a_pass_is_exported(session: FakeSession, index_store: IndexStore) -> None:
    _account(session)
    IndexSync(index_store).run_pass()
    assert INDEX_LAST_RUN_SUCCESS._value.get() == 1
    assert INDEX_ROWS.labels(table="order_items")._value.get() == 1
    _account(session, **{"/my/favorites": _unavailable})
    IndexSync(index_store).run_pass()
    assert INDEX_LAST_RUN_SUCCESS._value.get() == 0


def test_a_pass_stays_out_of_the_way_of_a_login(session: FakeSession, index_store: IndexStore) -> None:
    # The browser holds the form the one-time code goes into; a pass would ask its pages as a guest.
    _account(session)
    session.logging_in = True
    assert IndexSync(index_store).run_pass() is False
    assert session.fetched == []
    session.logging_in = False
    assert IndexSync(index_store).run_pass() is True


def test_a_run_of_removed_cards_is_not_ozon_refusing(session: FakeSession, index_store: IndexStore) -> None:
    # An old account has dozens of products Ozon has since removed, and they come in runs.
    many = [(str(1000 + number), f"Товар {number}", "100 ₽") for number in range(12)]
    _account(session, **{"/product/": _gone})
    override(session, {"/my/favorites": tiles(*many)})
    IndexSync(index_store).run_pass()
    assert len([path for path in session.fetched if "/product/" in path]) == 13
    assert _states()["products"][1] is False
