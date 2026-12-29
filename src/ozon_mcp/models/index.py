"""DTOs of the local index: what was bought and what is saved, searchable offline."""

from pydantic import Field

from ozon_mcp.models.base import OzonModel
from ozon_mcp.models.catalog import Characteristic
from ozon_mcp.models.enums import IndexSource


class BoughtHit(OzonModel):
    """One line of one order, or a product Ozon lists as bought that no indexed order holds.

    ``source`` says which: "order" carries the order, the date, the price paid
    and the parcel's outcome; "purchases" is a row of «Купленные товары» alone —
    a name and today's price, with no order behind it yet.
    """

    sku: str
    title: str | None = None
    url: str | None = None
    source: IndexSource
    variant: str | None = Field(default=None, description="The chosen variant as Ozon prints it on the order.")
    seller: str | None = None
    order_number: str | None = None
    quantity: int | None = Field(default=None, description="How many of it the order holds, when Ozon states it.")
    ordered_at: str | None = Field(default=None, description="The day the order was placed, YYYY-MM-DD.")
    status_date: str | None = Field(
        default=None,
        description="The day the parcel was received or cancelled, YYYY-MM-DD. None while it is in flight.",
    )
    price_paid: str | None = Field(default=None, description="What was paid for this line, as Ozon renders it.")
    price_now: str | None = Field(
        default=None,
        description="Catalogue price in «Купленные товары» when the index read the row; not what was paid.",
    )
    shipment_status: str | None = Field(default=None, description='Ozon\'s word for the parcel: "Получен", "Отменён".')
    received: bool | None = Field(
        default=None,
        description="True when the parcel was «Получен», False when «Отменён», None while in flight or unknown.",
    )
    matched_in: str | None = Field(
        default=None,
        description='Where the query matched when not in the line itself: "description" or "characteristics".',
    )


class SavedHit(OzonModel):
    """A product kept in favorites, a wishlist or a selection."""

    sku: str
    title: str | None = None
    url: str | None = None
    source: IndexSource
    list_name: str | None = Field(default=None, description="The wishlist or selection it is in; None for favorites.")
    list_id: str | None = Field(default=None, description="A wishlist's numeric id or a selection's uuid.")
    price: str | None = Field(default=None, description="The price when the list was last read, not today's.")
    price_regular: str | None = None
    price_old: str | None = None
    seller: str | None = None
    synced_at: str | None = Field(default=None, description="When this list was last read, ISO 8601 with offset.")
    matched_in: str | None = Field(
        default=None,
        description='Where the query matched when not in the tile itself: "description" or "characteristics".',
    )


class SourceState(OzonModel):
    """How fresh one source of the index is."""

    source: str
    synced_at: str | None = Field(default=None, description="Last successful read, ISO 8601 with offset.")
    complete: bool = Field(default=False, description="Whether that read reached the end of the source.")
    error: str | None = Field(default=None, description="Why the last attempt stopped, when it did not finish.")


class IndexStatus(OzonModel):
    """What the index holds and how far back it reaches.

    Part of every search answer on purpose: "nothing found" from an index that
    has read the last three months of orders is a different answer from the same
    words out of one that has read all of them.
    """

    enabled: bool = Field(description="Whether the operator turned the index on. No tool can change that.")
    running: bool = Field(default=False, description="Whether a sync pass is in progress right now.")
    orders: int = 0
    order_items: int = 0
    orders_complete: bool = Field(
        default=False, description="Whether the whole order archive has been read at least once."
    )
    orders_back_to: str | None = Field(
        default=None, description="Day the oldest indexed order was placed; nothing older has been read yet."
    )
    purchases: int = Field(default=0, description="Rows of «Купленные товары».")
    saved_items: int = Field(default=0, description="Rows across favorites, wishlists and selections.")
    products: int = Field(default=0, description="Product cards stored with description and characteristics.")
    products_pending: int = Field(default=0, description="Products whose card has not been read yet.")
    sources: list[SourceState] = Field(default_factory=list)


class IndexSearch(OzonModel):
    bought: list[BoughtHit] = Field(default_factory=list)
    saved: list[SavedHit] = Field(default_factory=list)
    status: IndexStatus


class IndexedProduct(OzonModel):
    """A product card as it was when the index read it.

    Read once per product and kept, so it still answers for a product Ozon has
    since taken off sale — and does not reflect a card edited afterwards.
    """

    sku: str
    title: str | None = None
    description: str | None = None
    characteristics: list[Characteristic] = Field(default_factory=list)
    available: bool | None = Field(default=None, description="Whether Ozon offered it for sale when it was read.")
    synced_at: str | None = Field(default=None, description="When the card was read, ISO 8601 with offset.")
