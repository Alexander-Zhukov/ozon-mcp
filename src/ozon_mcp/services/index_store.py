"""The local index on disk: SQLite, and nothing but reads and writes.

What goes in and when is decided by ``index_sync``; what a search means, by
``index``. Every call opens its own connection, because the sync thread writes
while tool calls read from other threads, and a sqlite3 connection belongs to
the thread that opened it.
"""

import sqlite3
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path
from typing import Any, Final

from ozon_mcp.models.catalog import Characteristic, Tile
from ozon_mcp.models.enums import IndexSource
from ozon_mcp.models.orders import Order, OrderProduct
from ozon_mcp.utils.money import KOPECKS, to_kopecks
from ozon_mcp.utils.serde import dumps, loads

_SCHEMA: Final = """
CREATE TABLE IF NOT EXISTS orders (
    order_number TEXT PRIMARY KEY,
    ordered_at TEXT,
    date TEXT,
    state TEXT NOT NULL,
    status TEXT,
    detail_link TEXT,
    final INTEGER NOT NULL DEFAULT 0,
    synced_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS order_items (
    order_number TEXT NOT NULL REFERENCES orders(order_number) ON DELETE CASCADE,
    sku TEXT NOT NULL,
    shipment_id TEXT NOT NULL DEFAULT '',
    title TEXT,
    variant TEXT,
    seller TEXT,
    price_text TEXT,
    price_kopecks INTEGER,
    shipment_status TEXT,
    received INTEGER,
    quantity INTEGER,
    status_date TEXT,
    url TEXT,
    search_text TEXT NOT NULL DEFAULT '',
    PRIMARY KEY (order_number, sku, shipment_id)
);
CREATE INDEX IF NOT EXISTS order_items_sku ON order_items(sku);
CREATE TABLE IF NOT EXISTS purchases (
    sku TEXT PRIMARY KEY,
    title TEXT,
    url TEXT,
    price_text TEXT,
    search_text TEXT NOT NULL DEFAULT '',
    synced_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS lists (
    kind TEXT NOT NULL,
    list_id TEXT NOT NULL,
    name TEXT,
    synced_at TEXT NOT NULL,
    PRIMARY KEY (kind, list_id)
);
CREATE TABLE IF NOT EXISTS saved_items (
    kind TEXT NOT NULL,
    list_id TEXT NOT NULL,
    sku TEXT NOT NULL,
    title TEXT,
    url TEXT,
    price_text TEXT,
    price_kopecks INTEGER,
    price_regular TEXT,
    price_old TEXT,
    seller TEXT,
    search_text TEXT NOT NULL DEFAULT '',
    PRIMARY KEY (kind, list_id, sku),
    FOREIGN KEY (kind, list_id) REFERENCES lists(kind, list_id) ON DELETE CASCADE
);
CREATE TABLE IF NOT EXISTS products (
    sku TEXT PRIMARY KEY,
    title TEXT,
    description TEXT,
    characteristics TEXT NOT NULL DEFAULT '[]',
    available INTEGER,
    found INTEGER NOT NULL DEFAULT 0,
    attempts INTEGER NOT NULL DEFAULT 0,
    description_text TEXT NOT NULL DEFAULT '',
    characteristics_text TEXT NOT NULL DEFAULT '',
    synced_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS sync_state (
    source TEXT PRIMARY KEY,
    synced_at TEXT,
    complete INTEGER NOT NULL DEFAULT 0,
    error TEXT
);
"""

# The index is a copy, so a change of schema is not migrated: the tables are
# dropped and the next pass reads the account again.
_SCHEMA_VERSION: Final = 1
_TABLES: Final = ("order_items", "orders", "saved_items", "lists", "purchases", "products", "sync_state")
# When an order line happened, for filtering and ordering: the day the order was
# placed, else the day its parcel settled, else the status date of its row.
_BOUGHT_ON: Final = "COALESCE(o.ordered_at, i.status_date, o.date)"

# The one list favorites are filed under; wishlists and selections have ids.
FAVORITES_LIST_ID: Final = ""
_BUSY_TIMEOUT_SECONDS: Final = 10.0
_FILE_MODE: Final = 0o600
_LIKE_ESCAPE: Final = "\\"

_ALL_SKUS: Final = "SELECT sku FROM order_items UNION SELECT sku FROM purchases UNION SELECT sku FROM saved_items"


def now() -> str:
    """The current moment with its offset, the form every timestamp here takes."""
    return datetime.now().astimezone().isoformat(timespec="seconds")


def fold(*parts: str | None) -> str:
    """Text as the search compares it: case and «ё» folded, whitespace collapsed.

    SQLite's own case folding stops at ASCII, so the folded form is stored
    beside the original and a query is folded the same way.
    """
    joined = " ".join(part for part in parts if part)
    return " ".join(joined.casefold().replace("ё", "е").split())


def _like(word: str) -> str:
    escaped = word.replace(_LIKE_ESCAPE, _LIKE_ESCAPE * 2).replace("%", _LIKE_ESCAPE + "%")
    return "%" + escaped.replace("_", _LIKE_ESCAPE + "_") + "%"


class IndexStore:
    """Reads and writes of the index file."""

    def __init__(self, path: Path) -> None:
        self._path = path
        path.parent.mkdir(parents=True, exist_ok=True)
        with self._connect() as db:
            if db.execute("PRAGMA user_version").fetchone()[0] != _SCHEMA_VERSION:
                for table in _TABLES:
                    db.execute(f"DROP TABLE IF EXISTS {table}")
                db.executescript(_SCHEMA)
                db.execute(f"PRAGMA user_version = {_SCHEMA_VERSION}")
        # Orders, prices paid and wishlists: as private as the session itself.
        path.chmod(_FILE_MODE)

    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        db = sqlite3.connect(self._path, timeout=_BUSY_TIMEOUT_SECONDS)
        db.row_factory = sqlite3.Row
        try:
            db.execute("PRAGMA journal_mode=WAL")
            db.execute("PRAGMA foreign_keys=ON")
            with db:
                yield db
        finally:
            db.close()

    # -- writes --------------------------------------------------------------
    def put_order(self, number: str, row: Order, items: Sequence[OrderProduct], *, final: bool) -> None:
        """Store one order with its lines, replacing what was there.

        The lines are replaced rather than merged: a parcel's status changes
        between two reads, and a line that left the order has to leave here too.
        The dates are kept when the new read carries none — a current-orders row
        has no status date, the archive row of the same order does.
        """
        ordered_at = next((item.ordered_at for item in items if item.ordered_at), None)
        with self._connect() as db:
            db.execute(
                "INSERT INTO orders (order_number, ordered_at, date, state, status, detail_link, final, synced_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?) "
                "ON CONFLICT(order_number) DO UPDATE SET ordered_at = COALESCE(excluded.ordered_at, ordered_at), "
                "date = COALESCE(excluded.date, date), "
                "state = excluded.state, status = excluded.status, detail_link = excluded.detail_link, "
                "final = excluded.final, synced_at = excluded.synced_at",
                (number, ordered_at, row.date, str(row.state), row.status, row.detail_link, int(final), now()),
            )
            db.execute("DELETE FROM order_items WHERE order_number = ?", (number,))
            db.executemany(
                "INSERT OR REPLACE INTO order_items (order_number, sku, shipment_id, title, variant, seller, "
                "price_text, price_kopecks, shipment_status, received, quantity, status_date, url, search_text) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                [
                    (
                        number,
                        item.sku,
                        item.shipment_id or "",
                        item.title,
                        item.variant,
                        item.seller,
                        item.price,
                        to_kopecks(item.price),
                        item.shipment_status,
                        None if item.received is None else int(item.received),
                        item.quantity,
                        item.status_date,
                        item.url,
                        fold(item.title, item.variant, item.seller),
                    )
                    for item in items
                ],
            )

    def date_order(self, number: str, date: str) -> None:
        """Give a stored order the date of a finished delivery of it, keeping the latest.

        An order arriving in several deliveries is listed once per delivery; the
        row that was read first may be the one still on its way, with no date.
        """
        with self._connect() as db:
            db.execute(
                "UPDATE orders SET date = ? WHERE order_number = ? AND (date IS NULL OR date < ?)",
                (date, number, date),
            )

    def known_purchases(self) -> set[str]:
        with self._connect() as db:
            return {row["sku"] for row in db.execute("SELECT sku FROM purchases")}

    def add_purchases(self, tiles: Sequence[Tile]) -> None:
        """Add rows of «Купленные товары», refreshing the ones already held.

        Added rather than replaced: nothing leaves that list, and a pass reads
        only its new end.
        """
        stamp = now()
        with self._connect() as db:
            db.executemany(
                "INSERT OR REPLACE INTO purchases (sku, title, url, price_text, search_text, synced_at) "
                "VALUES (?, ?, ?, ?, ?, ?)",
                [(tile.sku, tile.title, tile.url, tile.price, fold(tile.title), stamp) for tile in tiles if tile.sku],
            )

    def replace_list(self, kind: IndexSource, list_id: str, name: str | None, tiles: Sequence[Tile]) -> None:
        """Store one list with its products, replacing what was there."""
        with self._connect() as db:
            db.execute("DELETE FROM lists WHERE kind = ? AND list_id = ?", (str(kind), list_id))
            db.execute(
                "INSERT INTO lists (kind, list_id, name, synced_at) VALUES (?, ?, ?, ?)",
                (str(kind), list_id, name, now()),
            )
            db.executemany(
                "INSERT OR REPLACE INTO saved_items (kind, list_id, sku, title, url, price_text, price_kopecks, "
                "price_regular, price_old, seller, search_text) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                [
                    (
                        str(kind),
                        list_id,
                        tile.sku,
                        tile.title,
                        tile.url,
                        tile.price,
                        to_kopecks(tile.price),
                        tile.price_regular,
                        tile.price_old,
                        tile.seller,
                        fold(tile.title, tile.seller),
                    )
                    for tile in tiles
                    if tile.sku
                ],
            )

    def keep_lists(self, kind: IndexSource, list_ids: Sequence[str]) -> None:
        """Drop the lists of a kind that the account no longer has."""
        marks = ", ".join("?" for _ in list_ids)
        with self._connect() as db:
            db.execute(f"DELETE FROM lists WHERE kind = ? AND list_id NOT IN ({marks})", (str(kind), *list_ids))

    def put_product(
        self,
        sku: str,
        *,
        title: str | None,
        description: str | None,
        characteristics: Sequence[Characteristic],
        available: bool | None,
        found: bool,
    ) -> None:
        """Store a product card, counting the attempt.

        ``found`` False records a card Ozon no longer serves, so that it is
        retried a few times and then left alone instead of asked for forever.
        """
        pairs = [item.model_dump() for item in characteristics]
        with self._connect() as db:
            db.execute(
                "INSERT INTO products (sku, title, description, characteristics, available, found, attempts, "
                "description_text, characteristics_text, synced_at) VALUES (?, ?, ?, ?, ?, ?, 1, ?, ?, ?) "
                "ON CONFLICT(sku) DO UPDATE SET title = excluded.title, description = excluded.description, "
                "characteristics = excluded.characteristics, available = excluded.available, "
                "found = excluded.found, attempts = attempts + 1, description_text = excluded.description_text, "
                "characteristics_text = excluded.characteristics_text, synced_at = excluded.synced_at",
                (
                    sku,
                    title,
                    description,
                    dumps(pairs),
                    None if available is None else int(available),
                    int(found),
                    fold(description),
                    fold(*(f"{item.name} {item.value}" for item in characteristics)),
                    now(),
                ),
            )

    def mark(self, source: str, *, complete: bool, error: str | None = None) -> None:
        """Record how a sync of one source ended.

        A failure keeps the time and the completeness of the last success: what
        the index holds is still what that read brought.
        """
        with self._connect() as db:
            if error is None:
                db.execute(
                    "INSERT INTO sync_state (source, synced_at, complete, error) VALUES (?, ?, ?, NULL) "
                    "ON CONFLICT(source) DO UPDATE SET synced_at = excluded.synced_at, "
                    "complete = MAX(complete, excluded.complete), error = NULL",
                    (source, now(), int(complete)),
                )
            else:
                db.execute(
                    "INSERT INTO sync_state (source, error) VALUES (?, ?) "
                    "ON CONFLICT(source) DO UPDATE SET error = excluded.error",
                    (source, error),
                )

    # -- reads ---------------------------------------------------------------
    def final_orders(self) -> set[str]:
        """Orders whose outcome is settled and need no second read."""
        with self._connect() as db:
            return {row["order_number"] for row in db.execute("SELECT order_number FROM orders WHERE final = 1")}

    def pending_skus(self, max_attempts: int) -> list[str]:
        """Products the index names but holds no card for, oldest gaps first."""
        with self._connect() as db:
            rows = db.execute(
                f"SELECT s.sku FROM ({_ALL_SKUS}) s LEFT JOIN products p ON p.sku = s.sku "
                "WHERE p.sku IS NULL OR (p.found = 0 AND p.attempts < ?) ORDER BY COALESCE(p.attempts, 0), s.sku",
                (max_attempts,),
            )
            return [row["sku"] for row in rows]

    def source_complete(self, source: str) -> bool:
        with self._connect() as db:
            row = db.execute("SELECT complete FROM sync_state WHERE source = ?", (source,)).fetchone()
            return bool(row and row["complete"])

    def counts(self) -> dict[str, Any]:
        with self._connect() as db:
            one = db.execute(
                "SELECT (SELECT COUNT(*) FROM orders) AS orders, (SELECT COUNT(*) FROM order_items) AS order_items, "
                "(SELECT MIN(COALESCE(ordered_at, date)) FROM orders) AS orders_back_to, "
                "(SELECT COUNT(*) FROM purchases) AS purchases, "
                "(SELECT COUNT(*) FROM saved_items) AS saved_items, "
                "(SELECT COUNT(*) FROM products WHERE found = 1) AS products, "
                f"(SELECT COUNT(*) FROM ({_ALL_SKUS}) s LEFT JOIN products p ON p.sku = s.sku "
                "WHERE p.sku IS NULL) AS products_pending"
            ).fetchone()
            sources = db.execute("SELECT source, synced_at, complete, error FROM sync_state ORDER BY source").fetchall()
        return {**dict(one), "sources": [dict(row) for row in sources]}

    def product(self, sku: str) -> dict[str, Any] | None:
        with self._connect() as db:
            row = db.execute("SELECT * FROM products WHERE sku = ? AND found = 1", (sku,)).fetchone()
        if row is None:
            return None
        return {**dict(row), "characteristics": loads(row["characteristics"])}

    def search_bought(
        self,
        words: Sequence[str],
        *,
        price_min: int | None,
        price_max: int | None,
        date_from: str | None,
        date_to: str | None,
        received: bool | None,
        limit: int,
    ) -> list[dict[str, Any]]:
        """Order lines matching every word, newest first, orders in flight on top."""
        where, values = _text_clauses(words, "i.search_text")
        for clause, value in (
            ("i.price_kopecks >= ?", None if price_min is None else price_min * KOPECKS),
            ("i.price_kopecks <= ?", None if price_max is None else price_max * KOPECKS),
            (f"{_BOUGHT_ON} >= ?", date_from),
            (f"{_BOUGHT_ON} <= ?", date_to),
            ("i.received = ?", None if received is None else int(received)),
        ):
            if value is not None:
                where.append(clause)
                values.append(value)
        sql = (
            "SELECT i.*, o.ordered_at, COALESCE(i.status_date, o.date) AS settled_on, "
            f"{_matched_in(words, 'i.search_text')} AS matched_in "
            "FROM order_items i JOIN orders o ON o.order_number = i.order_number "
            "LEFT JOIN products p ON p.sku = i.sku "
            f"WHERE {' AND '.join(where) or '1'} "
            f"ORDER BY {_BOUGHT_ON} IS NULL DESC, {_BOUGHT_ON} DESC, i.order_number DESC, i.sku LIMIT ?"
        )
        with self._connect() as db:
            return [dict(row) for row in db.execute(sql, (*_matched_values(words), *values, limit))]

    def search_purchases_only(self, words: Sequence[str], limit: int) -> list[dict[str, Any]]:
        """Rows of «Купленные товары» that no indexed order holds."""
        where, values = _text_clauses(words, "u.search_text")
        where.append("NOT EXISTS (SELECT 1 FROM order_items i WHERE i.sku = u.sku)")
        sql = (
            f"SELECT u.*, {_matched_in(words, 'u.search_text')} AS matched_in "
            "FROM purchases u LEFT JOIN products p ON p.sku = u.sku "
            f"WHERE {' AND '.join(where)} ORDER BY u.title LIMIT ?"
        )
        with self._connect() as db:
            return [dict(row) for row in db.execute(sql, (*_matched_values(words), *values, limit))]

    def search_saved(
        self, words: Sequence[str], *, price_min: int | None, price_max: int | None, limit: int
    ) -> list[dict[str, Any]]:
        where, values = _text_clauses(words, "s.search_text")
        for clause, value in (
            ("s.price_kopecks >= ?", None if price_min is None else price_min * KOPECKS),
            ("s.price_kopecks <= ?", None if price_max is None else price_max * KOPECKS),
        ):
            if value is not None:
                where.append(clause)
                values.append(value)
        sql = (
            "SELECT s.*, l.name AS list_name, l.synced_at, "
            f"{_matched_in(words, 's.search_text')} AS matched_in "
            "FROM saved_items s JOIN lists l ON l.kind = s.kind AND l.list_id = s.list_id "
            "LEFT JOIN products p ON p.sku = s.sku "
            f"WHERE {' AND '.join(where) or '1'} ORDER BY s.kind, l.name, s.title LIMIT ?"
        )
        with self._connect() as db:
            return [dict(row) for row in db.execute(sql, (*_matched_values(words), *values, limit))]


def _text_clauses(words: Sequence[str], own: str) -> tuple[list[str], list[Any]]:
    """Every word has to appear somewhere: in the row itself or in its product card."""
    clauses: list[str] = []
    values: list[Any] = []
    for word in words:
        clauses.append(
            f"({own} LIKE ? ESCAPE '{_LIKE_ESCAPE}' OR p.description_text LIKE ? ESCAPE '{_LIKE_ESCAPE}' "
            f"OR p.characteristics_text LIKE ? ESCAPE '{_LIKE_ESCAPE}')"
        )
        values += [_like(word)] * 3
    return clauses, values


def _matched_in(words: Sequence[str], own: str) -> str:
    """SQL naming where the first word that is not in the row itself was found."""
    if not words:
        return "NULL"
    missing = " OR ".join(f"{own} NOT LIKE ? ESCAPE '{_LIKE_ESCAPE}'" for _ in words)
    in_description = " OR ".join(f"p.description_text LIKE ? ESCAPE '{_LIKE_ESCAPE}'" for _ in words)
    return f"CASE WHEN NOT ({missing}) THEN NULL WHEN {in_description} THEN 'description' ELSE 'characteristics' END"


def _matched_values(words: Sequence[str]) -> list[str]:
    return [_like(word) for word in words] * 2


__all__ = ["FAVORITES_LIST_ID", "IndexStore", "fold", "now"]
