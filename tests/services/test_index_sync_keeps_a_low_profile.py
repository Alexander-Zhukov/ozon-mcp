"""The sync reads little, slowly, and less often when it is refused.

It shares one session with the tools, so reading too eagerly costs both of them
a captcha. A pass is bounded and resumes, a list already read is read from its
new end only, and passes that fail move further apart.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, NoReturn

import pytest

from index_pages import PURCHASES_LIST, card, order_list, order_page, order_row, override, shipment, tiles
from ozon_mcp.errors import CaptchaRequiredError
from ozon_mcp.services import index
from ozon_mcp.services.index_sync import IndexSync
from ozon_mcp.settings import get_settings

if TYPE_CHECKING:
    from ozon_mcp.services.index_store import IndexStore
    from support import FakeSession

OLDER = f"{PURCHASES_LIST}&layout_page_index=2"


def _purchases(session: FakeSession, *newest: tuple[str, str, str]) -> None:
    session.pages = {
        "layout_page_index=2": tiles(("200", "Джоггеры", "4 500 ₽"), ("100", "Кофемолка", "2 990 ₽")),
        PURCHASES_LIST: tiles(*newest, paginator=f"/my/favorites/list?{OLDER}"),
        "/product/": card("Карточка"),
    }


def _captcha() -> NoReturn:
    raise CaptchaRequiredError


def test_a_pass_stops_at_its_limit_and_the_next_goes_on(
    session: FakeSession, index_store: IndexStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    numbers = [f"090{digit}" for digit in range(6)]
    session.pages = {
        "/my/orderdetails/": order_page(shipment("1", "Получен", "200", "Джоггеры")),
        "selectedTab=archive": order_list(*(order_row(number, "Получено 11 августа") for number in numbers)),
        "/product/": card("Карточка"),
    }
    monkeypatch.setattr(get_settings(), "index_pass_requests", 10)
    sync = IndexSync(index_store)
    reached = []
    for _ in range(4):
        session.fetched.clear()
        assert sync.run_pass() is True, "running out of requests is not a failure"
        assert len(session.fetched) <= 12
        reached.append(index.index_status().orders)
    assert reached[0] < len(numbers)
    assert reached[-1] == len(numbers)
    assert index.index_status().orders_complete is True


def test_purchases_are_read_from_the_new_end_once_known(session: FakeSession, index_store: IndexStore) -> None:
    _purchases(session, ("300", "Кабель", "450 ₽"))
    sync = IndexSync(index_store)
    sync.run_pass()
    assert index.index_status().purchases == 3

    session.fetched.clear()
    sync.run_pass()
    assert not any(OLDER in path for path in session.fetched), "the whole list was read again"

    override(session, {PURCHASES_LIST: tiles(("400", "Термос", "900 ₽"), ("300", "Кабель", "450 ₽"))})
    sync.run_pass()
    assert index.index_status().purchases == 4
    assert index.search_index("термос", "bought").bought[0].sku == "400"


def test_a_captcha_ends_the_pass_and_is_named(session: FakeSession, index_store: IndexStore) -> None:
    session.pages = {"/my/favorites": _captcha}
    assert IndexSync(index_store).run_pass() is False
    assert len(session.fetched) == 1
    error = index.index_status().sources[0].error
    assert error is not None
    assert error.startswith("[captcha_required]")


def test_a_waiting_captcha_is_not_asked_for_again(session: FakeSession, index_store: IndexStore) -> None:
    session.captcha.pending = True
    assert IndexSync(index_store).run_pass() is False
    assert session.fetched == []


@pytest.mark.parametrize(("failures", "hours"), [(0, 24), (1, 1), (2, 2), (3, 4), (5, 16), (6, 24), (500, 24)])
def test_failed_passes_move_further_apart(monkeypatch: pytest.MonkeyPatch, failures: int, hours: int) -> None:
    monkeypatch.setattr(get_settings(), "index_refresh_seconds", 24 * 3600.0)
    monkeypatch.setattr(get_settings(), "index_retry_seconds", 3600.0)
    assert IndexSync.next_wait(failures) == hours * 3600
