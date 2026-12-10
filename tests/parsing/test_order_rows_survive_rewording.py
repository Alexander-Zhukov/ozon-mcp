"""An order row is read by what it means, not by one spelling of it.

Ozon reworded the order list in place: the item link went from ``order=`` to
``orderNumber=`` and the status from «Получен» to «Получено». Nothing failed —
every row simply came back with no order number and as still in flight, so each
tool that takes an order number had nothing to be handed, and a finished order
was reported as active.
"""

from __future__ import annotations

from typing import Any

import pytest

from ozon_mcp.models.enums import OrderState
from ozon_mcp.parsing.orders import parse_order_products, parse_orders
from ozon_mcp.utils.serde import dumps
from support import page


def _row(link: str, status: str) -> dict[str, Any]:
    return {
        "common": {"action": {"link": "v2/cacheOrderProducts?data=X"}},
        "leftBlock": {"textIcon": {"text": {"text": status, "testInfo": {"automatizationId": "tileStatus"}}}},
        "rightBlock": {"products": {"products": [{"image": {"productMedia": {"common": {"action": {"link": link}}}}}]}},
    }


def _parsed(link: str, status: str) -> Any:
    return parse_orders(page(orderList={"ordersV2": [_row(link, status)]}))[0]


@pytest.mark.parametrize(
    "link",
    [
        "/my/orderdetails/?order=44563249-0835&postingId=1",
        "/my/orderdetails/?orderNumber=44563249-0835&postingId=1&selectedTab=archive",
        "/my/orderdetails/?selectedTab=archive&orderNumber=44563249-0835",
    ],
)
def test_the_order_number_is_read_from_either_link(link: str) -> None:
    order = _parsed(link, "Получено 9 декабря")
    assert order.order_number == "44563249-0835"
    assert order.order_numbers == ["44563249-0835"]
    assert order.products[0].order_number == "44563249-0835"


@pytest.mark.parametrize(
    ("status", "state"),
    [
        ("Получен 24 августа", OrderState.RECEIVED),
        ("Получено 9 декабря", OrderState.RECEIVED),
        ("Получены 9 декабря", OrderState.RECEIVED),
        ("Отменён 1 сентября", OrderState.CANCELLED),
        ("Отменено 9 декабря", OrderState.CANCELLED),
        ("Отменен", OrderState.CANCELLED),
        ("Можно забирать", OrderState.ACTIVE),
        ("В пути", OrderState.ACTIVE),
        ("Передаётся в доставку", OrderState.ACTIVE),
    ],
)
def test_the_state_is_read_from_the_stem_of_the_status(status: str, state: OrderState) -> None:
    assert _parsed("/my/orderdetails/?orderNumber=44563249-0835", status).state is state


def test_a_reworded_status_still_dates_the_order() -> None:
    order = _parsed("/my/orderdetails/?orderNumber=44563249-0835", "Отменено 9 декабря 2025")
    assert order.date == "2025-12-09"


@pytest.mark.parametrize(
    ("status", "received"),
    [("Получен", True), ("Получено", True), ("Отменён", False), ("Отменено", False), ("В службе доставки", None)],
)
def test_a_parcels_outcome_is_read_from_the_stem_too(status: str, *, received: bool | None) -> None:
    parcel = {
        "shipmentId": "1",
        "header": [{"textIcon": {"text": {"text": status, "testInfo": {"automatizationId": "shipment-status"}}}}],
        "items": [
            {
                "sellers": [
                    {"products": [{"title": {"name": {"text": "Пояс"}, "common": {"action": {"id": "3663300459"}}}}]}
                ]
            }
        ],
    }
    served = page()
    served["widgetStates"]["shipmentWidget-0-default-1"] = dumps(parcel)
    assert parse_order_products(served)[0].received is received


@pytest.mark.parametrize("status", ["Доставим 6\u202f–\u202f16\xa0декабря", "Доставим завтра", "Можно забирать"])
def test_an_order_in_flight_has_no_status_date(status: str) -> None:
    # A delivery window is not a date the order was received on; read as one it lands a year back.
    assert _parsed("/my/orderdetails/?orderNumber=44563249-0835", status).date is None
