"""Pages the index sync reads, the way Ozon serves them, and a filled index.

Kept apart from ``support`` because only the index tests script a whole
account: lists, orders, order details and product cards in one session.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from ozon_mcp.models.catalog import Characteristic, Tile
from ozon_mcp.models.enums import IndexSource, OrderState
from ozon_mcp.models.orders import Order, OrderProduct
from ozon_mcp.services.index_store import FAVORITES_LIST_ID
from ozon_mcp.utils.serde import dumps
from support import page

if TYPE_CHECKING:
    from ozon_mcp.services.index_store import IndexStore
    from support import FakeSession

ACCOUNT = "44563249"
PURCHASES_LIST = "list=4294967294"


def override(session: FakeSession, pages: dict[str, Any]) -> None:
    """Change what the session answers, keeping which pattern wins.

    The session answers with the first pattern found in a path, so order is
    part of the script: a pattern already there is replaced where it stands,
    and a new one goes in front, ahead of the broader ones.
    """
    fresh = {pattern: answer for pattern, answer in pages.items() if pattern not in session.pages}
    session.pages = {**fresh, **{pattern: pages.get(pattern, answer) for pattern, answer in session.pages.items()}}


def tiles(*items: tuple[str, str, str], paginator: str | None = None) -> dict[str, Any]:
    """A tile grid of (sku, title, price)."""
    served = page(
        tileGridDesktop={
            "items": [
                {
                    "sku": sku,
                    "mainState": [
                        {"type": "priceV2", "priceV2": {"price": [{"text": price, "textStyle": "PRICE"}]}},
                        {"type": "textDS", "id": "name", "textDS": {"text": title}},
                    ],
                }
                for sku, title, price in items
            ]
        }
    )
    if paginator:
        served["widgetStates"]["paginator-1-default-1"] = dumps({"nextPage": paginator})
    return served


def order_row(number: str, status: str) -> dict[str, Any]:
    """One row of an order list; the number is carried by the item link, as on the site."""
    return {
        "common": {"action": {"link": f"v2/cacheOrderProducts?data={number}"}},
        "leftBlock": {"textIcon": {"text": {"text": status, "testInfo": {"automatizationId": "tileStatus"}}}},
        "rightBlock": {
            "products": {
                "products": [
                    {
                        "image": {
                            "productMedia": {
                                "common": {
                                    "action": {"link": f"/my/orderdetails/?order={ACCOUNT}-{number}&postingId=1"}
                                }
                            }
                        }
                    }
                ]
            }
        },
    }


def order_list(*rows: dict[str, Any], more: bool = False) -> dict[str, Any]:
    served = page(orderList={"ordersV2": list(rows)})
    if more:
        served["widgetStates"]["paginator-1-default-1"] = dumps({
            "nextPage": "/my/orderlist?selectedTab=archive&archiveOrdersStart=12345"
        })
    return served


def shipment(
    shipment_id: str,
    status: str,
    sku: str,
    title: str,
    price: str = "1 000 ₽",
    variant: str | None = None,
    *,
    tracked: tuple[str, ...] = (),
    ordered: int | None = None,
    handed_over: int | None = None,
) -> dict[str, Any]:
    """A parcel.

    ``tracked`` are its tracking stamps, ``ordered`` the unix moment the order
    was placed, ``handed_over`` the one in its «Оценить товары» action.
    """
    product: dict[str, Any] = {
        "title": {"name": {"text": title}, "common": {"action": {"id": sku, "link": f"/product/{sku}/"}}},
        "price": {"price": [{"text": price}]},
    }
    if variant:
        product["attributes"] = [{"text": variant}]
    status_line: dict[str, Any] = {"text": {"text": status, "testInfo": {"automatizationId": "shipment-status"}}}
    if tracked:
        status_line["timeline"] = {"steps": [{"title": {"text": "Событие"}, "subtitle": stamp} for stamp in tracked]}
    header: list[dict[str, Any]] = [{"type": "textIcon", "textIcon": status_line}]
    if ordered is not None:
        link = f"https://ozon.ru/my/chat/?context=order&order_date={ordered}&shipment={shipment_id}"
        header.append({"type": "buttons", "buttons": {"items": [{"common": {"action": {"link": link}}}]}})
    if handed_over is not None:
        rate = {"link": "/modal/create-new-review", "params": {"date": f"seconds:{handed_over} nanos:492387000"}}
        header.append({
            "type": "buttons",
            "buttons": {"items": [{"title": "Оценить товары", "common": {"action": rate}}]},
        })
    return {
        "shipmentId": shipment_id,
        "header": header,
        "items": [{"sellers": [{"name": "Продавец", "products": [product]}]}],
    }


def order_page(
    *shipments: dict[str, Any], title: str | None = None, repeat: dict[str, int] | None = None
) -> dict[str, Any]:
    """An order page: its parcels, its «Заказ от …» title, and what «Повторить заказ» would add."""
    served = page()
    for index, parcel in enumerate(shipments):
        served["widgetStates"][f"shipmentWidget-{index}-default-1"] = dumps(parcel)
    if title:
        served["widgetStates"]["titleWithTimer-1-default-1"] = dumps({"title": {"text": title}})
    if repeat:
        again = dumps({"products": [{"sku": sku, "quantity": quantity} for sku, quantity in repeat.items()]})
        served["widgetStates"]["buttonsGroup-1-default-1"] = dumps({
            "buttons": [{"title": "Повторить заказ", "common": {"action": {"params": {"data": again}}}}]
        })
    return served


def card(title: str | None, **characteristics: str) -> dict[str, Any]:
    """A product card; no title is what a card Ozon no longer serves looks like."""
    if title is None:
        return page()
    return page(
        webProductHeading={"title": title},
        webPrice={"price": "100 ₽", "isAvailable": True},
        webShortCharacteristics={
            "characteristics": [
                {"title": {"textRs": [{"content": name}]}, "values": [{"text": value}]}
                for name, value in characteristics.items()
            ]
        },
    )


def description(text: str) -> dict[str, Any]:
    return page(webDescription={"richAnnotation": text})


def wishlists(*lists: tuple[int, str]) -> dict[str, Any]:
    return page(
        cellList={
            "cells": [
                {
                    "type": "dsCell",
                    "dsCell": {
                        "centerBlock": {"title": {"text": name}, "subtitle": {"text": "2 товара"}},
                        "common": {"action": {"link": f"/my/favorites/list?list={list_id}"}},
                    },
                }
                for list_id, name in lists
            ]
        }
    )


def order(number: str, date: str | None, state: OrderState = OrderState.RECEIVED) -> Order:
    return Order(order_number=number, order_numbers=[number], state=state, date=date, status=str(state))


def line(
    sku: str,
    title: str,
    price: str,
    *,
    variant: str | None = None,
    seller: str | None = None,
    received: bool | None = True,
    shipment_id: str = "1",
    quantity: int | None = None,
    ordered_at: str | None = None,
    status_date: str | None = None,
) -> OrderProduct:
    status = {True: "Получен", False: "Отменён", None: "В пути"}[received]
    return OrderProduct(
        sku=sku,
        title=title,
        price=price,
        variant=variant,
        seller=seller,
        url=f"https://www.ozon.ru/product/{sku}/",
        shipment_id=shipment_id,
        shipment_status=status,
        received=received,
        quantity=quantity,
        ordered_at=ordered_at,
        status_date=status_date,
    )


def fill(store: IndexStore) -> None:
    """A small account: three orders, a purchase with no order, lists and cards."""
    store.put_order(
        "1-0003",
        order("1-0003", None, OrderState.ACTIVE),
        [line("300", "Кабель USB-C 2 м", "450 ₽", seller="Провода", received=None)],
        final=False,
    )
    store.put_order(
        "1-0002",
        order("1-0002", "2026-08-11"),
        [
            line("200", "Джоггеры FERRON", "4 020 ₽", variant="Размер: 50, чёрный", seller="FERRON"),
            line("201", "Джоггеры Armed Forces", "3 100 ₽", received=False, shipment_id="2"),
        ],
        final=True,
    )
    store.put_order(
        "1-0001",
        order("1-0001", "2024-07-02"),
        [line("100", "Кофемолка Bosch TSM6A013B", "2 152,50 ₽", seller="Ozon")],
        final=True,
    )
    store.replace_purchases([
        Tile(sku="100", title="Кофемолка Bosch TSM6A013B", price="2 990 ₽"),
        Tile(sku="900", title="Чехол для телефона 100%_прозрачный", price="199 ₽"),
    ])
    store.replace_list(
        IndexSource.FAVORITES,
        FAVORITES_LIST_ID,
        None,
        [Tile(sku="500", title="Ёлка искусственная 180 см", price="5 400 ₽", price_old="9 000 ₽")],
    )
    store.replace_list(
        IndexSource.WISHLIST, "77", "На дачу", [Tile(sku="501", title="Мангал складной", price="3 200 ₽")]
    )
    store.replace_list(
        IndexSource.SELECTION, "uuid-1", "Расходники", [Tile(sku="100", title="Кофемолка Bosch", price="2 990 ₽")]
    )
    store.put_product(
        "100",
        title="Кофемолка Bosch TSM6A013B",
        description="Ножи из нержавеющей стали, чаша на 75 г зёрен.",
        characteristics=[
            Characteristic(name="Мощность, Вт", value="180"),
            Characteristic(name="Страна", value="Словения"),
        ],
        available=True,
        found=True,
    )
    store.put_product(
        "501",
        title="Мангал складной",
        description="Толщина стенки 3 мм.",
        characteristics=[Characteristic(name="Материал", value="Сталь")],
        available=False,
        found=True,
    )
