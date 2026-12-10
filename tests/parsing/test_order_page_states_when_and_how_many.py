"""An order page says when the order was placed, how many of each item, and when each parcel settled.

The order list prints one date — the status date of a delivery — and no
quantity at all. "When did I buy this" and "how many" are on the order's own
page: the moment it was placed rides in the links of its parcels, the
quantities in the «Повторить заказ» action, and each parcel has a tracking
timeline.
"""

from __future__ import annotations

import datetime

from index_pages import order_page, shipment
from ozon_mcp.parsing.orders import parse_order_products

# 2026-11-28 12:24:44 UTC; the same calendar day in any zone the suite runs in.
PLACED = 1795868684
PLACED_DAY = datetime.datetime.fromtimestamp(PLACED, tz=datetime.UTC).astimezone().date().isoformat()


def test_the_day_the_order_was_placed_comes_from_the_stamp_in_its_links() -> None:
    served = order_page(shipment("1", "В пути", "300", "Кабель", ordered=PLACED), title="Заказ от 1 января")
    assert parse_order_products(served)[0].ordered_at == PLACED_DAY


def test_without_a_stamp_the_title_gives_the_day() -> None:
    served = order_page(shipment("1", "Получен", "300", "Кабель"), title="Заказ от 28 ноября 2024")
    assert parse_order_products(served)[0].ordered_at == "2024-11-28"


def test_a_title_dated_in_figures_is_read_as_well() -> None:
    served = order_page(shipment("1", "Получен", "300", "Кабель"), title="Заказ от 26.12.2025")
    assert parse_order_products(served)[0].ordered_at == "2025-12-26"


def test_every_line_of_the_order_carries_the_same_day() -> None:
    served = order_page(
        shipment("1", "Получен", "300", "Кабель", ordered=PLACED),
        shipment("2", "В пути", "301", "Адаптер"),
    )
    assert {item.ordered_at for item in parse_order_products(served)} == {PLACED_DAY}


def test_an_order_that_states_neither_has_no_day() -> None:
    assert parse_order_products(order_page(shipment("1", "Получен", "300", "Кабель")))[0].ordered_at is None


def test_the_quantity_comes_from_the_repeat_action() -> None:
    served = order_page(
        shipment("1", "Получен", "300", "Кабель"),
        shipment("2", "Получен", "301", "Адаптер"),
        repeat={"300": 3, "301": 1},
    )
    assert {item.sku: item.quantity for item in parse_order_products(served)} == {"300": 3, "301": 1}


def test_a_product_the_repeat_action_does_not_name_has_no_quantity() -> None:
    served = order_page(shipment("1", "Получен", "300", "Кабель"), repeat={"999": 2})
    assert parse_order_products(served)[0].quantity is None


def test_a_settled_parcel_is_dated_by_its_last_tracking_event() -> None:
    served = order_page(
        shipment("1", "Получен", "300", "Кабель", tracked=("30.11.2026 12:43", "03.12.2026 09:51", "05.12.2026 04:06")),
        shipment("2", "Отменён", "301", "Адаптер", tracked=("01.12.2026 15:23",)),
    )
    assert {item.sku: item.status_date for item in parse_order_products(served)} == {
        "300": "2026-12-05",
        "301": "2026-12-01",
    }


def test_a_parcel_still_moving_has_no_status_date() -> None:
    # Its latest event is where it is now, not an outcome.
    served = order_page(shipment("1", "В службе доставки", "300", "Кабель", tracked=("10.12.2026 09:38",)))
    assert parse_order_products(served)[0].status_date is None


def test_a_parcel_without_a_timeline_has_no_status_date() -> None:
    assert parse_order_products(order_page(shipment("1", "Получен", "300", "Кабель")))[0].status_date is None


def test_a_received_parcel_without_a_timeline_is_dated_by_its_handover() -> None:
    # Once received, the timeline is gone; the rate-it action keeps the moment.
    served = order_page(shipment("1", "Получен", "300", "Кабель", handed_over=PLACED))
    assert parse_order_products(served)[0].status_date == PLACED_DAY


def test_the_timeline_is_preferred_to_the_handover_stamp() -> None:
    served = order_page(
        shipment("1", "Получен", "300", "Кабель", tracked=("05.12.2026 04:06",), handed_over=PLACED),
    )
    assert parse_order_products(served)[0].status_date == "2026-12-05"
