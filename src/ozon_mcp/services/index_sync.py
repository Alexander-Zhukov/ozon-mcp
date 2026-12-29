"""Keeping the local index in step with the account, in the background.

A pass reads the saved lists, the orders, «Купленные товары» and the product
cards the index still lacks. It is incremental by construction: an order whose
outcome is settled is never opened twice and a product card is read once, so
the first pass is the long one and every later pass reads what changed.

Every request goes through the session's one worker thread as a job of its
own, with a pause before the next, so a tool call waits for one request at most.
A pass is also bounded: it makes a limited number of requests and leaves the
rest to the next one, and passes that fail move further apart. The sync shares
the session with the tools, and reading too eagerly costs both of them a captcha.
"""

import logging
import secrets
import threading
import time
from collections.abc import Callable, Iterator
from http import HTTPStatus
from itertools import islice
from typing import Final

from ozon_mcp.dependencies import get_executor, get_session
from ozon_mcp.errors import CaptchaRequiredError, OzonError, SessionExpiredError
from ozon_mcp.models.catalog import Tile
from ozon_mcp.models.enums import IndexSource, OrderState
from ozon_mcp.models.orders import Order
from ozon_mcp.services import catalog, favorites, orders, selections
from ozon_mcp.services.index_store import FAVORITES_LIST_ID, IndexStore
from ozon_mcp.settings import get_settings
from ozon_mcp.utils.observability import INDEX_LAST_RUN_SUCCESS, INDEX_LAST_SUCCESS, INDEX_ROWS

logger = logging.getLogger("ozon_mcp")

SOURCE_SAVED: Final = "saved"
SOURCE_ORDERS: Final = "orders"
SOURCE_PURCHASES: Final = "purchases"
SOURCE_PRODUCTS: Final = "products"

# A card Ozon no longer serves is asked for this many times, then left alone.
_PRODUCT_ATTEMPTS: Final = 3
# This many cards failing in a row is Ozon refusing, not the cards being gone.
_PRODUCT_FAILURES_IN_A_ROW: Final = 5
_GONE_STATUSES: Final = frozenset({HTTPStatus.NOT_FOUND, HTTPStatus.GONE})
_WISHLIST_PATH: Final = "/my/favorites/list?list={list_id}"
_COUNTED_TABLES: Final = ("orders", "order_items", "purchases", "saved_items", "products")


class _StoppedError(Exception):
    """The server is shutting down; the pass ends where it stands."""


class _PassSpentError(Exception):
    """The pass has made all the requests it may; the next one goes on."""


class IndexSync:
    """Runs sync passes on a thread of its own."""

    def __init__(self, store: IndexStore) -> None:
        self._store = store
        self._stop = threading.Event()
        self._wake = threading.Event()
        self._running = threading.Event()
        self._thread: threading.Thread | None = None
        self._requests = 0

    @property
    def running(self) -> bool:
        return self._running.is_set()

    def start(self) -> None:
        """Start syncing: one pass now, then one per refresh interval."""
        if self._thread is not None:
            return
        self._thread = threading.Thread(target=self._loop, name="ozon-index", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        self._wake.set()

    def request_pass(self) -> None:
        """Ask for a pass now instead of at the next interval."""
        self._wake.set()

    def _loop(self) -> None:
        failures = 0
        while not self._stop.is_set():
            self._wake.clear()
            failures = 0 if self.run_pass() else failures + 1
            self._wake.wait(self.next_wait(failures))

    @staticmethod
    def next_wait(failures: int) -> float:
        """Seconds until the next pass, longer with every failure in a row."""
        settings = get_settings()
        if not failures:
            return settings.index_refresh_seconds
        # The exponent is capped only to keep the number finite; the interval caps the wait.
        doubled = settings.index_retry_seconds * float(1 << min(failures - 1, 16))
        return min(doubled, settings.index_refresh_seconds)

    def run_pass(self) -> bool:
        """One pass over every source; True when none of them failed."""
        self._requests = 0
        if get_session().captcha.pending:
            # Asking again would only bring the owner another picture to solve.
            logger.info("index sync skipped: a captcha is waiting for a person")
            return False
        if get_session().logging_in:
            # The browser is holding a login form; anything the pass asked for
            # would be asked as a guest, and could cost the account owner a code.
            logger.info("index sync skipped: a login is waiting for its code")
            return False
        self._running.set()
        succeeded = False
        try:
            succeeded = self._sync_sources()
        except _StoppedError:
            pass
        finally:
            self._running.clear()
            self._report(succeeded=succeeded)
        return succeeded

    def _sync_sources(self) -> bool:
        succeeded = True
        for source, sync in (
            (SOURCE_SAVED, self._sync_saved),
            (SOURCE_ORDERS, self._sync_orders),
            (SOURCE_PURCHASES, self._sync_purchases),
            (SOURCE_PRODUCTS, self._sync_products),
        ):
            started = time.monotonic()
            try:
                complete = sync()
            except (SessionExpiredError, CaptchaRequiredError) as error:
                # Nothing else will answer either, until a person logs in or solves it.
                self._store.mark(source, complete=False, error=str(error))
                logger.warning("index sync stopped at %s: [%s]", source, error.code)
                return False
            except _PassSpentError:
                logger.info("index sync paused at %s after %d requests", source, self._requests)
                return succeeded
            except OzonError as error:
                self._store.mark(source, complete=False, error=str(error))
                logger.warning("index sync of %s failed", source, exc_info=True)
                succeeded = False
            else:
                self._store.mark(source, complete=complete)
                logger.info("index sync of %s took %.0f s", source, time.monotonic() - started)
        return succeeded

    def _report(self, *, succeeded: bool) -> None:
        INDEX_LAST_RUN_SUCCESS.set(int(succeeded))
        if succeeded:
            INDEX_LAST_SUCCESS.set(time.time())
        counts = self._store.counts()
        for table in _COUNTED_TABLES:
            INDEX_ROWS.labels(table=table).set(counts[table])
        logger.info(
            "index sync %s: %d orders, %d order items, %d purchases, %d saved, %d products, %d cards pending",
            "finished" if succeeded else "incomplete",
            counts["orders"],
            counts["order_items"],
            counts["purchases"],
            counts["saved_items"],
            counts["products"],
            counts["products_pending"],
        )

    # -- one request at a time ----------------------------------------------
    def _call[T](self, work: Callable[[], T]) -> T:
        """Run one request on the session thread, then pause."""
        settings = get_settings()
        if self._stop.is_set():
            raise _StoppedError
        if self._requests >= settings.index_pass_requests:
            raise _PassSpentError
        self._requests += 1
        result = get_executor().submit(work).result()
        if self._stop.wait(settings.index_pause_seconds * (0.5 + secrets.randbelow(1001) / 1000)):
            raise _StoppedError
        return result

    def _pages[T](self, walk: Callable[[], Iterator[T]]) -> Iterator[T]:
        """A page-at-a-time walk, each page fetched as a request of its own."""
        pages = walk()
        while True:
            page = self._call(lambda: list(islice(pages, 1)))
            if not page:
                return
            yield page[0]

    def _tiles(self, path: str, counter: str | None = None) -> list[Tile]:
        tiles: list[Tile] = []
        for fresh, ceiling in self._pages(lambda: catalog.walk_tiles(path, counter=counter)):
            tiles += fresh
            if ceiling and len(tiles) >= ceiling:
                break
        return tiles

    # -- sources -------------------------------------------------------------
    def _sync_saved(self) -> bool:
        store = self._store
        store.replace_list(
            IndexSource.FAVORITES, FAVORITES_LIST_ID, None, self._tiles("/my/favorites", "favoriteCounter")
        )
        wishlists = [ref for ref in self._call(favorites.get_lists) if ref.list_id is not None]
        for ref in wishlists:
            tiles = self._tiles(_WISHLIST_PATH.format(list_id=ref.list_id))
            store.replace_list(IndexSource.WISHLIST, str(ref.list_id), ref.name, tiles)
        store.keep_lists(IndexSource.WISHLIST, [str(ref.list_id) for ref in wishlists])
        chosen = self._call(selections.list_selections)
        for selection in chosen:
            uuid = selection.uuid
            tiles = self._call(lambda uuid=uuid: selections.selection_products(uuid))
            store.replace_list(IndexSource.SELECTION, uuid, selection.name, tiles)
        store.keep_lists(IndexSource.SELECTION, [selection.uuid for selection in chosen])
        return True

    def _sync_orders(self) -> bool:
        """Read the orders that are new or still in flight.

        The current-orders page is read whole every pass. The archive is walked
        newest first and left at the first page that brings nothing new — once
        it has been read to its end; until then every pass walks all of it,
        skipping what it already holds, so an interrupted first pass resumes.
        """
        settled = self._store.final_orders()
        seen: set[str] = set()
        for row in self._call(orders.current_orders):
            active = row.state is OrderState.ACTIVE
            for number in _numbers(row):
                # An order in flight is read again: its parcels change status.
                if number not in seen and (active or number not in settled):
                    self._index_order(number, row)
                seen.add(number)
        caught_up = self._store.source_complete(SOURCE_ORDERS)
        for page in self._pages(orders.walk_archive):
            fresh = 0
            for row in page:
                for number in _numbers(row):
                    if number not in seen and number not in settled:
                        self._index_order(number, row)
                        fresh += 1
                    elif row.date:
                        self._store.date_order(number, row.date)
                    seen.add(number)
            if caught_up and not fresh:
                return True
        return True

    def _index_order(self, number: str, row: Order) -> None:
        """Read one order and store it, settled or not.

        An order is settled when every parcel of it is: a row is one delivery
        group, so «Получено» on a row says one parcel arrived while the rest of
        the same order may still be on its way. With no lines to judge by, the
        row's own word is taken.
        """
        items = self._call(lambda: catalog.order_products(number))
        final = all(item.received is not None for item in items) if items else row.state is not OrderState.ACTIVE
        self._store.put_order(number, row, items, final=final)

    def _sync_purchases(self) -> bool:
        """Read the new end of «Купленные товары», newest first.

        Once the list has been read to its end, a pass leaves it at the first
        page that names nothing new. The price kept with a row is therefore the
        one shown when the row was read.
        """
        known = self._store.known_purchases()
        caught_up = self._store.source_complete(SOURCE_PURCHASES)
        for fresh, _ in self._pages(lambda: catalog.walk_tiles(catalog.purchases_path())):
            self._store.add_purchases(fresh)
            if caught_up and all(tile.sku in known for tile in fresh):
                return True
        return True

    def _sync_products(self) -> bool:
        """Read the cards of products the index names but does not hold."""
        failures = 0
        for sku in self._store.pending_skus(_PRODUCT_ATTEMPTS):
            try:
                card = self._call(lambda sku=sku: catalog.product_details(sku))
                found = bool(card.title or card.characteristics)
                described = self._call(lambda sku=sku: catalog.get_description(sku)) if found else None
            except (SessionExpiredError, CaptchaRequiredError):
                raise
            except OzonError as error:
                # A card Ozon has removed answers 404; that is the card being
                # gone, not Ozon refusing, and an old account has runs of them.
                gone = getattr(error, "status", None) in _GONE_STATUSES
                failures = 0 if gone else failures + 1
                if failures >= _PRODUCT_FAILURES_IN_A_ROW:
                    raise
                self._store.put_product(
                    sku, title=None, description=None, characteristics=[], available=None, found=False
                )
                continue
            failures = 0
            self._store.put_product(
                sku,
                title=card.title,
                description=described.description if described else None,
                characteristics=card.characteristics,
                available=card.available,
                found=found,
            )
        return not self._store.pending_skus(_PRODUCT_ATTEMPTS)


def _numbers(row: Order) -> list[str]:
    """The orders a row is about.

    A row that names none is a page this server no longer reads correctly, and
    skipping it would end the pass with an index that looks complete and holds
    no orders — so it is an error, not an empty row.
    """
    numbers: list[str] = list(row.order_numbers)
    if not numbers and row.order_number:
        numbers = [row.order_number]
    if not numbers:
        msg = "an order row carries no order number — Ozon has changed the order list, and the orders were not indexed"
        raise OzonError(msg)
    return numbers
