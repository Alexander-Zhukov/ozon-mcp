"""Searching the local index: what was bought and what is saved, without asking Ozon.

Reads only. The index is filled by ``index_sync`` and lives in ``index_store``;
this is what a tool call sees of it.
"""

from typing import Any

from ozon_mcp.dependencies import get_index_store, get_index_sync
from ozon_mcp.errors import IndexDisabledError
from ozon_mcp.models.catalog import Characteristic
from ozon_mcp.models.enums import IndexSource
from ozon_mcp.models.index import BoughtHit, IndexedProduct, IndexSearch, IndexStatus, SavedHit, SourceState
from ozon_mcp.services.index_store import fold
from ozon_mcp.services.index_sync import SOURCE_ORDERS
from ozon_mcp.settings import get_settings


def _require_index() -> None:
    if not get_settings().index_enabled:
        raise IndexDisabledError


def index_status() -> IndexStatus:
    """What the index holds; answers "disabled" rather than raising."""
    if not get_settings().index_enabled:
        return IndexStatus(enabled=False)
    counts = get_index_store().counts()
    sources = [
        SourceState(
            source=row["source"], synced_at=row["synced_at"], complete=bool(row["complete"]), error=row["error"]
        )
        for row in counts["sources"]
    ]
    return IndexStatus(
        enabled=True,
        running=get_index_sync().running,
        orders=counts["orders"],
        order_items=counts["order_items"],
        orders_complete=any(state.complete for state in sources if state.source == SOURCE_ORDERS),
        orders_back_to=counts["orders_back_to"],
        purchases=counts["purchases"],
        saved_items=counts["saved_items"],
        products=counts["products"],
        products_pending=counts["products_pending"],
        sources=sources,
    )


def search_index(
    query: str | None = None,
    scope: str = "all",
    *,
    price_min: int | None = None,
    price_max: int | None = None,
    date_from: str | None = None,
    date_to: str | None = None,
    received: bool | None = None,
    limit: int = 50,
) -> IndexSearch:
    """Bought and saved products matching every word of the query.

    A word matches as a substring, in the row itself — title, variant, seller —
    or in the product's stored description and characteristics.

    The date window is on the day the order was placed — the day its parcel
    settled, where Ozon did not state the first.

    A date or an outcome exists only on an order line, so asking for either
    leaves out what cannot answer it: the saved lists, and the rows of
    «Купленные товары» with no indexed order behind them. Those rows are also
    left out of a price filter, since their price is today's, not the one paid.
    """
    _require_index()
    store = get_index_store()
    words = fold(query).split()
    by_order = date_from is not None or date_to is not None or received is not None
    bought: list[BoughtHit] = []
    saved: list[SavedHit] = []
    if scope in {"all", "bought"}:
        rows = store.search_bought(
            words,
            price_min=price_min,
            price_max=price_max,
            date_from=date_from,
            date_to=date_to,
            received=received,
            limit=limit,
        )
        bought = [_bought(row) for row in rows]
        if not by_order and price_min is None and price_max is None and len(bought) < limit:
            bought += [_purchase(row) for row in store.search_purchases_only(words, limit - len(bought))]
    if scope in {"all", "saved"} and not by_order:
        rows = store.search_saved(words, price_min=price_min, price_max=price_max, limit=limit)
        saved = [_saved(row) for row in rows]
    return IndexSearch(bought=bought, saved=saved, status=index_status())


def indexed_product(sku: str) -> IndexedProduct | None:
    """The stored card of a product, or None when the index holds none."""
    _require_index()
    row = get_index_store().product(sku)
    if row is None:
        return None
    return IndexedProduct(
        sku=row["sku"],
        title=row["title"],
        description=row["description"],
        characteristics=[Characteristic(**pair) for pair in row["characteristics"]],
        available=None if row["available"] is None else bool(row["available"]),
        synced_at=row["synced_at"],
    )


def sync_index() -> IndexStatus:
    """Ask for a sync pass now; it runs in the background."""
    _require_index()
    get_index_sync().request_pass()
    return index_status()


def _bought(row: dict[str, Any]) -> BoughtHit:
    return BoughtHit(
        sku=row["sku"],
        title=row["title"],
        url=row["url"],
        source=IndexSource.ORDER,
        variant=row["variant"],
        seller=row["seller"],
        order_number=row["order_number"],
        quantity=row["quantity"],
        ordered_at=row["ordered_at"],
        status_date=row["settled_on"],
        price_paid=row["price_text"],
        shipment_status=row["shipment_status"],
        received=None if row["received"] is None else bool(row["received"]),
        matched_in=row["matched_in"],
    )


def _purchase(row: dict[str, Any]) -> BoughtHit:
    return BoughtHit(
        sku=row["sku"],
        title=row["title"],
        url=row["url"],
        source=IndexSource.PURCHASES,
        price_now=row["price_text"],
        matched_in=row["matched_in"],
    )


def _saved(row: dict[str, Any]) -> SavedHit:
    return SavedHit(
        sku=row["sku"],
        title=row["title"],
        url=row["url"],
        source=IndexSource(row["kind"]),
        list_name=row["list_name"],
        list_id=row["list_id"] or None,
        price=row["price_text"],
        price_regular=row["price_regular"],
        price_old=row["price_old"],
        seller=row["seller"],
        synced_at=row["synced_at"],
        matched_in=row["matched_in"],
    )
