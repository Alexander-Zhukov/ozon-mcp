"""A page can be looked at raw, and only when the operator allowed it.

When Ozon renames a widget or a field, the tool reading it answers with nothing
and nothing says why. Looking at what the page holds — from the running server,
with its session — is how the change is found.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

import pytest

from ozon_mcp.errors import DebugDisabledError
from ozon_mcp.services import debug
from ozon_mcp.settings import get_settings
from support import page

if TYPE_CHECKING:
    from support import FakeSession

PAGE = page(
    orderList={"ordersV2": [{"link": "/my/orderdetails/?orderNumber=44563249-0835"}]},
    paginator={"nextPage": "/my/orderlist?selectedTab=archive&page_key=ABC"},
)


@pytest.fixture
def allowed(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(get_settings(), "enable_debug", True)


def test_it_is_refused_unless_the_operator_allowed_it(session: FakeSession) -> None:
    with pytest.raises(DebugDisabledError, match=r"\[debug_disabled\]"):
        debug.inspect_page("/my/orderlist")
    assert session.fetched == []


def test_the_widgets_are_listed_with_their_sizes(session: FakeSession, allowed: None) -> None:
    session.pages = {"/my/orderlist": PAGE}
    listed = {info.key.split("-")[0]: info.size for info in debug.inspect_page("/my/orderlist").widgets}
    assert set(listed) == {"orderList", "paginator"}
    assert all(size > 0 for size in listed.values())


def test_a_text_is_found_with_the_widget_it_sits_in(session: FakeSession, allowed: None) -> None:
    session.pages = {"/my/orderlist": PAGE}
    found = debug.inspect_page("/my/orderlist", find="SELECTEDTAB").matches
    assert [(match.widget.split("-")[0], match.value) for match in found] == [
        ("paginator", "/my/orderlist?selectedTab=archive&page_key=ABC")
    ]


def test_a_key_is_found_as_well_as_a_value(session: FakeSession, allowed: None) -> None:
    session.pages = {"/my/orderlist": PAGE}
    assert [match.value for match in debug.inspect_page("/my/orderlist", find="nextpage").matches] == ["nextPage"]


def test_one_widget_is_returned_parsed(session: FakeSession, allowed: None) -> None:
    session.pages = {"/my/orderlist": PAGE}
    inspection = debug.inspect_page("/my/orderlist", widget="paginator")
    assert inspection.state == {"nextPage": "/my/orderlist?selectedTab=archive&page_key=ABC"}
    assert inspection.truncated is False


def test_a_large_widget_is_cut_and_says_so(session: FakeSession, allowed: None) -> None:
    session.pages = {"/my/orderlist": page(orderList={"ordersV2": ["x" * 50] * 100})}
    inspection = debug.inspect_page("/my/orderlist", widget="orderList", max_chars=300)
    assert inspection.truncated is True
    assert len(inspection.state) == 300


def test_a_widget_the_page_lacks_is_no_state(session: FakeSession, allowed: None) -> None:
    session.pages = {"/my/orderlist": PAGE}
    assert debug.inspect_page("/my/orderlist", widget="noSuchWidget").state is None


def test_what_the_answer_holds_beside_its_widgets_is_shown_and_searched(session: FakeSession, allowed: None) -> None:
    # A list's cursor is as often a field of the answer as a widget of the page.
    session.pages = {"/selections/view": {**PAGE, "nextPage": "/selections/view/x?page_changed=true&cursor=ABC"}}
    inspection = debug.inspect_page("/selections/view/x", find="cursor")
    assert inspection.page == {"nextPage": '"/selections/view/x?page_changed=true&cursor=ABC"'}
    assert [(match.widget, match.value) for match in inspection.matches] == [
        ("(page)", "/selections/view/x?page_changed=true&cursor=ABC")
    ]
