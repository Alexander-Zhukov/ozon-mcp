"""The local index — what was bought and what is saved, searched without asking Ozon."""

import asyncio
from typing import Annotated

from pydantic import Field

from ozon_mcp.mcp_server import mcp
from ozon_mcp.models.index import IndexedProduct, IndexSearch, IndexStatus
from ozon_mcp.services import index
from ozon_mcp.utils.annotations import IndexScope, IsoDate, Limit, Sku


@mcp.tool()
async def search_index(  # ruff: ignore[too-many-positional-arguments] - MCP arguments are flat JSON
    query: Annotated[
        str | None,
        Field(
            description="Words to look for; every one has to match, each as a substring, case-insensitively. "
            "Omit to list by the filters alone."
        ),
    ] = None,
    scope: IndexScope = "all",
    price_min: Annotated[
        int | None,
        Field(
            ge=0, description="Lowest price in roubles: the price paid for a bought item, the listed one for a saved."
        ),
    ] = None,
    price_max: Annotated[int | None, Field(ge=0, description="Highest price in roubles, same figures.")] = None,
    date_from: IsoDate | None = None,
    date_to: IsoDate | None = None,
    received: Annotated[
        bool | None,
        Field(description="true: only what was «Получен»; false: only what was «Отменён». Omit for both."),
    ] = None,
    limit: Limit = 50,
) -> IndexSearch:
    """Search the purchase history and the saved lists in the local index:
    instant, and no request to Ozon. The first thing to call for "did I buy…",
    "what did I pay for…", "when did I order…", "is … in my wishlists".
    Needs the index turned on — session_status().index_enabled; otherwise this
    raises [index_disabled] and purchases() / bought_items() are the way.
    A word matches in the title, the variant and the seller of the row, and in
    the product's stored description and characteristics — `matched_in` says so
    when the match was only there.
    `bought` holds order lines (source "order": order number, the day it was
    ordered, quantity, price paid, the parcel's outcome and the day it settled)
    and, after them, products Ozon lists as bought that no indexed order holds
    yet (source "purchases": a name and today's price only — not proof of
    receipt). `saved` holds favorites, wishlists and
    selections with the price as of the list's last sync, not today's.
    date_from / date_to are on the day the order was placed. A date or `received`
    exists only on an order line, so giving either returns order lines alone; a
    price filter leaves out the "purchases" rows.
    The answer is only as complete as the index, and `status` says how complete:
    orders_complete false means older orders are not read yet (orders_back_to is
    how far it reaches), products_pending > 0 means some descriptions are not
    stored yet. Do not report "never bought" from an incomplete index — say how
    far it looked, or fall back to bought_items().
    """
    return await asyncio.to_thread(
        lambda: index.search_index(
            query,
            scope,
            price_min=price_min,
            price_max=price_max,
            date_from=date_from,
            date_to=date_to,
            received=received,
            limit=limit,
        )
    )


@mcp.tool()
async def indexed_product(sku: Sku) -> IndexedProduct | None:
    """The description and characteristics of a product as the local index
    stored them — no request to Ozon, and it still answers for a product that
    has since been taken off sale.
    Read once per product and not refreshed: for today's price, availability
    and reviews use product_details(). Returns null when the index holds no card
    for the sku, which happens while products_pending in index_status() is above
    zero or when Ozon no longer serves the card.
    """
    return await asyncio.to_thread(index.indexed_product, sku)


@mcp.tool()
async def index_status() -> IndexStatus:
    """What the local index holds and how fresh it is: row counts, whether the
    order archive has been read to its end and how far back it reaches, how
    many product cards are still to be read, and per source the time of the last
    sync and the error of the last attempt, if it failed.
    enabled false means the operator has not turned the index on.
    """
    return await asyncio.to_thread(index.index_status)


@mcp.tool()
async def sync_index() -> IndexStatus:
    """Start a sync pass of the local index now instead of waiting for the next
    scheduled one — after placing an order or changing a list, when the index
    should know about it.
    Returns at once with the current status; the pass runs in the background and
    index_status().running tells when it is over. A pass already running is not
    restarted.
    """
    return await asyncio.to_thread(index.sync_index)
