***English** · [Русский](README.ru.md)*

# Ozon MCP

An [MCP](https://modelcontextprotocol.io/) server for one **ozon.ru buyer
account**. It reads orders, purchases, returns, the cart, favorites, wishlists,
«Подборки», product cards, catalog search, the Ozon Card balance and points —
and, when explicitly allowed, changes the cart and the lists and runs an order:
forming a checkout, placing it, paying, cancelling it item by item.

None of this has a public API. The server talks to the same internal
`composer-api` / `entrypoint-api` endpoints the site's own frontend uses, under
your authenticated session.

## Requirements

- **A Russian IP.** Ozon blocks datacenter and VPN egress.
- **A real Chromium.** Headless is detected; the image runs it under Xvfb.
  Playwright's own by default, or an installed Chrome, Edge or other
  Chromium-family browser — see [Choosing the browser](#choosing-the-browser).
- **One interactive login**, performed once against the profile directory.
- `--shm-size=1g`. Chromium crashes on Docker's default 64 MB.

## How it works

The Variti antibot blocks non-browser clients, but a browser only has to pass
the challenge once. A real Chromium starts, passes it, and hands over its
cookies and the exact client-hint header set; from then on every read and write
is a direct HTTP call through [`curl_cffi`](https://github.com/lexiforest/curl_cffi)
with Chrome's TLS fingerprint. No tool renders a page, which is why a call takes
about 0.2 s instead of 15. The browser stays only to own the profile, refresh
the session, and serve as the fallback for one reading — the delivery estimate.

The session lives in a **persistent Chromium profile**, not a cookie snapshot.
OzonID, the auth realm guarding checkout, keeps its state outside cookies and
localStorage, so a Playwright `storage_state` snapshot silently loses it and
checkout falls back to a login prompt. A profile directory keeps everything, so
one login stays valid and the server runs unattended.

Playwright's sync API cannot run inside a live event loop, and its objects
belong to the thread that created them, so tool calls are dispatched to a single
worker thread. They are therefore serialised, and a slow one — a bootstrap, a
login — makes the others wait.

## Tools

**Orders and returns**

| Tool | |
|---|---|
| `list_orders` | Orders (active / archive / all), each with its `order_number`, status, state, pickup point, slot, what is owed on collection and per-item payment state; optionally within an ISO date range |
| `order_products` | Items of one order: sku, title, price paid, quantity, variant, seller, the day it was ordered, and each item's parcel status with the day it settled |
| `purchases` | Everything ever **ordered**, as product tiles; with a query, Ozon's own search over the whole history |
| `bought_items` | What was actually received: the purchase list matched against the orders, with the coverage of the scan |
| `list_returns` | Returns: number, date, status, amount, the products going back |

**Catalog**

| Tool | |
|---|---|
| `search` | Storefront search by text and/or category slug, with sort, facet filters and a depth `limit` |
| `get_search_filters` | Facets available for a query, and the values `search` takes |
| `product_details` | Card: price, variants (each with its own sku), characteristics, photos; description and reviews on request |
| `get_reviews` | Rating, review count, the breakdown per star, and reviews to any depth (`sort="worst"` for the complaints) |
| `get_description` | Description text plus the images embedded in it |
| `delivery_estimate` | When a product would arrive, to which address, from which warehouse |
| `find_cheaper` | The cheapest lots of the same thing: Ozon's own other-seller offers plus a price-sorted search |

**Cart**

| Tool | |
|---|---|
| `get_cart` | The whole cart: items, quantities, ticks, group headings, and the size Ozon declares |
| `set_cart_quantity` | Set the quantity; 0 removes |
| `select_cart_items` | Tick what makes up the order — `only` / `add` / `remove` / `all` / `none` |

**Favorites and wishlists**

| Tool | |
|---|---|
| `list_favorites` | Favorites as product tiles |
| `set_favorite` | Add or remove |
| `get_lists` | Wishlists with their ids and sizes; with a sku, whether each holds it |
| `create_list` / `delete_list` | Make a wishlist, or delete one |
| `set_list_membership` | Put a product in a wishlist or take it out |
| `check_favorite_price_drops` | Price changes since the previous call |

**«Подборки»**

| Tool | |
|---|---|
| `list_selections` | Selections with size, status, ids and the share link |
| `get_selection` | One selection in full, including description and visibility |
| `selection_products` | What it holds: sku, title, price, card link |
| `create_selection` | Create one around a product; private by default |
| `add_to_selection` | Add products, keeping the ones already in it |
| `remove_from_selection` | Take products out, keeping the rest |
| `set_selection_items` | Replace the whole list of products |
| `edit_selection` | Rename it, replace its description |
| `set_selection_public` | Publish to the public profile, or unpublish |
| `delete_selection` | Delete it; the products stay |

**Checkout**

| Tool | |
|---|---|
| `get_checkout` | The order being formed: payment methods, pay-on-delivery, destinations, pickup points, shipments, points, totals |
| `configure_checkout` | Set payment, points, pay-on-delivery and pickup point in one call |
| `place_order` | **Spends money.** Submit, waiting until the order exists |
| `pay_order` | Charge an order left unpaid, and report what is left to do |
| `list_cancel_reasons` | Reasons Ozon accepts for cancelling |
| `cancel_order` | Cancel an order, or named items of it, returning them to the cart |

**Session and money**

| Tool | |
|---|---|
| `session_status` | Whether the session acts as the account, and which gates are open |
| `start_login` / `submit_login_code` | Restore a dead session with a one-time code |
| `get_finances` | Ozon Card balance and total points |
| `get_points` | Points by type, burning points, per-store seller bonuses |

**Local index** — off unless `OZON_INDEX_ENABLED=1`

| Tool | |
|---|---|
| `search_index` | Search what was bought and what is saved without asking Ozon: by words, price, the day ordered and outcome |
| `indexed_product` | A product's stored description and characteristics, kept even after it leaves the sale |
| `index_status` | What the index holds, how far back the orders reach, what is still to be read |
| `sync_index` | Start a sync pass now instead of at the next interval |

Changing the account is off by default. `OZON_ENABLE_WRITES=1` allows the cart,
favorites, lists and cancellations; `OZON_ENABLE_ORDERS=1` allows `place_order`
and is separate because it spends money. `session_status` reports both, so a
caller can plan around them instead of finding out halfway through. It reports
`index_enabled` the same way.

## What a caller needs to know

Some of Ozon's behaviour does not follow from a tool's name.

**The cart ticks are the order.** `get_checkout` reports nothing orderable until
something is ticked, and it orders exactly what is ticked — so "buy these two"
is `select_cart_items(skus, mode="only")`, whatever else the cart holds. Ozon's
checkout is a snapshot of those ticks taken when checkout is entered, and only an
entry replaces it: unticking an item afterwards changes the cart and not the
order. `get_checkout` and `place_order` therefore enter checkout before reading,
which keeps the options already chosen.

**Two money figures, never interchangeable.** `totals.total` is what Ozon charges
today; `totals.order_total` is what the order costs. On a pay-on-delivery order
today's charge is 0 ₽, so `order_total` is the figure to quote to a person.

**An order row has no total.** Ozon prints none on the order list, so a row
carries `amount_due_at_pickup` («К оплате при получении») and, per item, that
item's price and `paid`. The sum owed on collection is not any item's price, and
`paid` is `null` when Ozon says nothing — which is not unpaid.

**«Текущие заказы» is not a list of current orders.** Ozon keeps the recently
received and cancelled ones on that page. `scope="active"` leaves them out;
`state` says which of the three a row is.

**Pay-on-delivery is not all-or-nothing.** Ozon defers payment per shipment, so
an order can be part deferred and part prepaid — an imported item usually has to
be paid up front. `pay_after_receipt.scope` is `full`, `partial` or `none`; on a
partial order `pay_now_items` and `pay_on_receipt_items` name the lines on each
side, as Ozon splits them.

**«Купленные товары» is a list of products, not of outcomes.** It holds
everything ever ordered — including what was refused at the pickup point — and
states no order, no date and no status; its price is today's catalogue price, not
what was paid. On the account this was built against, 17 of 29 items matching one
query had been ordered and never taken home. The outcome lives in the orders: an
order is delivered in parcels with separate fates, so `order_products` reports
`shipment_status` and `received` per item, and `bought_items` matches the
list against the orders to fill them in, and its answer states how far it looked:
each order costs a request, so a bounded scan is partial and says so —
`unresolved` is "never seen in the orders scanned", `provisional` is "seen only
as cancelled, an older order may have been received".

**An order's dates are status dates.** The archive prints only «Получен 11
августа» / «Отменён 12 февраля 2021», so a date range filters on when an order
was received or cancelled — an order placed on 30 June and received on 2 July
lands in July. The archive is a newest-first cursor, so a window is walked down
to: the cost is the depth, not the width. A recent fortnight comes back in half a
second; a month two years back takes tens of seconds.

**A rating is a number Ozon states.** `product_details` carries `rating`,
`reviews_count` and `questions_count`; `get_reviews` adds the per-star breakdown
and walks pages to the depth asked for, reporting `count` (the product's total)
beside `fetched` (what came back) — they are different numbers. Ozon offers no
filter by star, so the one-star reviews are reached with `sort="worst"` and
depth. A card's reviews cover its variants, so each review names the size or
colour it is about, and «Достоинства» / «Недостатки» stay apart from the comment.

**Three prices, and only one of them is charged.** A card states `price` («С
банками» — what the account pays), `price_regular` («С другими банками») and
`price_old` (struck through). Comparing lots on anything but the first calls a
lot cheaper than it is, so `search(sort="cheap")` and `find_cheaper` rank on it.

**Ozon's text search is literal.** A lot whose own title omits the brand is not
returned for a query that includes it — and when nothing matches exactly Ozon
fills the page with "you might also like", which is dropped rather than passed
off as results. So search the model, not brand-plus-model, and confirm what a lot
is with `product_details`: a tile's title is the seller's wording and may name no
model at all. `limit` is depth — pages are walked until it is met, because the
cheapest lot is regularly not on the first one.

**Wishlists and «Подборки» are different things.** A wishlist has a numeric id
and holds anything. A selection has a uuid, a cover, a description and a
visibility; its products come from favorites only, and publishing puts it on the
account owner's public profile after review. Its products are a separate read —
the list states a count — and Ozon has no "add" of its own: the form submits the
whole list, which is what `add_to_selection` / `remove_from_selection` do around
the current contents.

**Cancelling works line by line.** `cancel_order(order, skus=[...])` drops those
items and leaves the rest of the order standing, in as many passes as it has
items.

**A card charge finishes on Ozon's bank domain**, which signs the account in to
the bank. `pay_order` drives the payment to that point and reports what remains:
the amount, how much to top the card up by, and the page to finish at.
Pay-on-delivery avoids the whole thing.

**An index answer is as complete as the index.** `search_index` returns its
`status` with every answer: `orders_complete` false means the order archive has
not been read to its end, and `orders_back_to` is how far it reaches — so
"not found" means "not found that far back". A product listed under source
`purchases` is a row of «Купленные товары» with no indexed order behind it: a
name and a catalogue price, not proof it was received. Prices of saved items are as
of the list's last sync.

**Errors carry a code as well as a sentence** — `[rate_limited]`,
`[captcha_required]`, `[session_expired]`, `[writes_disabled]`, `[orders_disabled]`,
`[index_disabled]`, `[total_mismatch]`, `[upstream_unavailable]`. Branch on the code; the sentence is
written to be relayed to a person. A failure never arrives as an empty result: a
502 or a timeout raises, because "no orders" and "Ozon did not answer" are
different answers.

## Local index

"Did I buy this, when, and what did I pay" is slow to ask Ozon: «Купленные
товары» has the names but no dates, prices paid or outcomes, and those live in
the orders, one request each. With `OZON_INDEX_ENABLED=1` the server keeps a
copy in SQLite and searches that instead.

| Table | Holds |
|---|---|
| `orders` | Order number, the day it was placed, status date, state |
| `order_items` | Per order line: sku, title, variant, seller, quantity, price paid, parcel, its outcome and the day it settled |
| `purchases` | «Купленные товары»: sku, title, catalogue price when read |
| `lists`, `saved_items` | Favorites, wishlists and selections with their products and listed prices |
| `products` | Per sku: title, description, characteristics, whether it was on sale |
| `sync_state` | Per source: last successful sync, whether it reached the end, the last error |

A query is split into words, and every word has to match as a substring,
ignoring case and «ё»/«е» — in the title, the variant and the seller, or in the
product's description and characteristics. A date window is on the day the
order was placed — taken from the order's own page, since the order list prints
a status date only.

A sync pass runs at start and then every `OZON_INDEX_REFRESH_SECONDS`. It reads
the saved lists, the orders, the new end of «Купленные товары» and the product
cards the index lacks. An order whose outcome is settled is opened once and a
product card is read once, so the first reading is the long one — a request per
order and two per product — and later passes read what changed: orders still in
flight, new archive rows down to the first known page, the lists, and the cards
of new products.

A pass makes at most `OZON_INDEX_PASS_REQUESTS` requests and the next one goes on
from what the index already holds, so the first reading of an old account takes
several days. Reading faster is what brings a captcha.

Every request of a pass is a job of its own on the session's worker thread,
`OZON_INDEX_PAUSE_SECONDS` apart, so a tool call waits for one request at most
while a pass is running. `search_index`, `indexed_product` and `index_status` do
not use that thread and answer during a pass.

The saved lists are mirrored: a product taken out of a list, or a list deleted,
leaves the index on the next pass. Order lines and product cards are kept.

The file holds orders, prices paid and wishlists in plain text. It is created
with mode `0600` beside the profile and is as private as the profile.

## Configuration

| Variable | Default | |
|---|---|---|
| `OZON_PROFILE_DIR` | `/data/profile` | Persistent Chromium profile holding the session |
| `OZON_PROFILE_BACKUP` | `/data/profile.backup` | Copy of a known-good profile, restored on a sign-out |
| `OZON_STATE_PATH` | `/data/state.json` | Legacy cookie snapshot, imported once to seed a new profile |
| `OZON_BROWSER_CHANNEL` | — | An installed browser to hold the session: `chrome`, `msedge`, or their `-beta` / `-dev` / `-canary` builds; unset is Playwright's Chromium |
| `OZON_BROWSER_EXECUTABLE` | — | A Chromium-family browser by path, for one without a channel; not together with `OZON_BROWSER_CHANNEL` |
| `OZON_BROWSER_HIDDEN` | `0` | On macOS, keep hiding the browser while it starts; best-effort |
| `OZON_IMPERSONATE` | `chrome124` | curl_cffi TLS-impersonation profile |
| `OZON_ENABLE_WRITES` | `0` | Allow cart / favorites / list / cancellation changes |
| `OZON_ENABLE_ORDERS` | `0` | Allow `place_order` — spends money |
| `OZON_MONITOR_STORE` | `/data/price_history.json` | Favorites price-history file |
| `OZON_ENABLE_DEBUG` | `0` | Allow `inspect_page` — raw widget states of any page of the account |
| `OZON_INDEX_ENABLED` | `0` | Keep the local index and sync it in the background |
| `OZON_INDEX_PATH` | `/data/index.sqlite` | SQLite file of the local index |
| `OZON_INDEX_REFRESH_SECONDS` | `86400` | Wait after a finished sync pass before the next |
| `OZON_INDEX_RETRY_SECONDS` | `3600` | Wait after a failed sync pass; doubled with every failure in a row, up to the refresh interval |
| `OZON_INDEX_PAUSE_SECONDS` | `5` | Average wait between two index requests to Ozon |
| `OZON_INDEX_PASS_REQUESTS` | `400` | Requests one sync pass may make; the rest waits for the next |
| `OZON_TELEGRAM_BOT_TOKEN` / `OZON_TELEGRAM_CHAT_ID` | — | Send a captcha to this chat and take the answer there; both or neither |
| `OZON_REQUEST_TIMEOUT` | `30` | Seconds for one HTTP call |
| `OZON_REQUEST_ATTEMPTS` | `3` | Attempts before a call is reported as failed |
| `OZON_RETRY_BACKOFF_SECONDS` | `1` | Base wait between attempts, doubled and jittered |
| `OZON_RETRY_CAP_SECONDS` | `20` | Longest wait, including a `Retry-After` Ozon asks for |
| `OZON_BROWSER_TIMEOUT` | `60` | Seconds for a browser navigation or a login step |
| `OZON_IDLE_SECONDS` | `600` | Close the idle browser; the HTTP session stays |
| `OZON_TRANSPORT` | `stdio` | `stdio` (client spawns the process), `http` (streamable HTTP at `/mcp`) or `sse` (deprecated, `/sse`) |
| `OZON_HOST` / `OZON_PORT` | `0.0.0.0` / `8084` | Bind for the HTTP transports; the same port serves `/metrics` |
| `OZON_ALLOWED_HOSTS` | `[]` | `Host` headers the HTTP transports (`http` and `sse`) accept; empty means any. Naming hosts turns on MCP's exact-match check |

See `env.example`.

## Running

```bash
docker build -t ozon-mcp .

# stdio: the client attaches to the container's stdin/stdout
docker run -i --rm --shm-size=1g -v /opt/ozon-mcp:/data ozon-mcp

# http: long-lived service on :8084 (/mcp + /metrics)
docker run -d --name ozon-mcp --shm-size=1g -v /opt/ozon-mcp:/data \
  -e OZON_TRANSPORT=http -p 8084:8084 ozon-mcp
```

`/data` has to be a bind mount. It holds the profile, and Ozon rotates the
session constantly: cookies rotated over HTTP are pushed back into the profile so
the refresh chain survives a restart. On an ephemeral directory the login is lost
on every container recreation.

> **The profile is a credential.** It grants full access to the account —
> orders, addresses, card balance, checkout. Never commit it; back it up
> encrypted.

Locally, with [uv](https://docs.astral.sh/uv/):

```bash
uv sync
uv run playwright install --with-deps chromium
uv run python -m ozon_mcp   # needs a display or Xvfb
```

Under `http` and `sse` the same port serves Prometheus metrics at `/metrics`: upstream
request outcomes and latency, antibot re-challenges, session bootstraps, browser
state, and for the local index the time and outcome of the last sync pass and
the rows per table.

## Choosing the browser

The session runs on the Chromium Playwright downloads unless told otherwise.
`OZON_BROWSER_CHANNEL` picks an installed Chrome or Edge; `OZON_BROWSER_EXECUTABLE`
takes any other Chromium-family browser by path — Brave, Yandex Browser, a
distribution's Chromium; a browser by path is best-effort, since it has to accept
Playwright's automation. One or the other: setting both stops the server at
start. Firefox and Safari are not an option, because the session is replayed over
HTTP with Chrome's TLS fingerprint and the browser's client hints, which only a
Chromium-family browser sends.

A profile belongs to the browser that wrote it. Another browser, or an older
version of the same one, may refuse it or open it signed out, and the server
does not check which browser wrote a profile. Changing the browser means a new
`OZON_PROFILE_DIR` and `OZON_PROFILE_BACKUP`, and a new login. Never point them
at the profile of a browser you use yourself: the server takes the profile over,
and Ozon's single-use tokens would sign one of you out.

The image ships Playwright's Chromium only. For Chrome or Edge in a container,
install the browser in an image built on this one — `uv run playwright install
--with-deps msedge`, where the vendor publishes a Linux build for the platform —
and set the channel.

On a Mac desktop the window would come up in front of whoever is working there.
`OZON_BROWSER_HIDDEN=1` asks macOS to hide the browser's application from the
moment its process exists until it has started, and a hidden application stays
hidden through navigation and new pages; its icon in the Dock still shows. It is
best-effort: macOS ignores the request while the application is registering, so
the window can show briefly — within a frame from a terminal, up to a second or
so under launchd. Ozon's antibot refuses headless browsers, and macOS puts an
off-screen window back on screen, so this is what is left. Elsewhere the setting
does nothing: the image already runs the browser on a virtual display.

## When Ozon changes a page

The parsers read a widget by name and a field by key, and Ozon renames both
without notice. Nothing fails when it does: the tool answers with nothing, or
with a field left empty. With `OZON_ENABLE_DEBUG=1` the server offers
`inspect_page(path, backend, widget, find)`, which returns a page before any
parser: the widgets it holds, the strings containing a given text with the
widget each sits in, and the raw state of one widget. It uses the session the
server already has, so nothing else has to touch the profile. Leave it off
otherwise — it reads whatever page the caller names.

## Session lifetime

A signed-out session looks exactly like an empty account — no orders, no
balances, no explanation — so every tool raises instead of answering,
`session_status` reports the state, and `start_login` / `submit_login_code`
restore it with a one-time code that only the account owner receives.

A profile known to be signed in is copied, and a sign-out is recovered from
that copy automatically, so in most cases nobody is asked for a code. The copy
is taken at login: Ozon's refresh tokens are single-use, so one that is weeks
old restores a session that is no longer valid.

**Let the server stop on its own.** The tokens Ozon rotates during a run reach
the disk when Chromium closes, and the server closes it once it is told to stop
— after up to five seconds for open connections and however long the browser
takes. A container killed sooner comes back signed out. Docker's default stop
timeout is ten seconds; give it more (`stop_grace_period: 60s`, or
`docker stop -t 60`).

## When Ozon asks for a captcha

Ozon can answer a session with a captcha instead of a page, most often after
many requests in a short time. The account owner has to solve it; the server
does not try, and no tool hands the picture to an agent. It answers every tool
with `[captcha_required]`, sends Ozon nothing until the captcha is solved, then
goes on by itself. `session_status().captcha_pending` and the metric
`ozon_mcp_captcha_pending` report it.

**On a desktop** the captcha opens in the server's browser window: move the
slider there. With `OZON_BROWSER_HIDDEN=1` bring the browser back from the Dock
first.

**On a server** it is sent to a Telegram chat. The picture carries a scale; the
owner replies with the number under the notch the piece belongs to, sees where
the piece landed, adjusts it with the buttons and lets it go.

1. Create a bot with [@BotFather](https://t.me/BotFather) and send it any
   message. It has to be a bot of its own: Telegram delivers a bot's messages to
   one reader only.
2. Set `OZON_TELEGRAM_BOT_TOKEN` and `OZON_TELEGRAM_CHAT_ID`, the id of your
   private chat with it. Answers are taken from that chat alone.

The chat is read only while a captcha waits. One left without an answer for half
an hour is asked for anew by the next tool call; the index sync never asks twice.

## Several agents at once

Multiple clients can connect over the HTTP transports, and each gets its own MCP session. They
share one Ozon account and one worker thread, which has two consequences.

Calls are serialised: a second agent waits out the first, including a
13-second browser bootstrap.

More importantly, **the account state is shared**. Cart ticks live on Ozon's
side, not in the MCP session, so two agents composing orders at once overwrite
each other's selection — and `place_order` buys whatever is ticked at that
moment, at a total the caller read a second earlier. Reads are safe for any
number of agents; writes are not. Keep one writer per account.

The endpoint has no authentication: whoever reaches the port has the account.

## Limitations

- Only saved addresses can be chosen. `configure_checkout` switches between the
  points in the account's address book; adding one from the map is not
  implemented.
- A selection's cover cannot be uploaded; that is a multipart upload and is not
  covered.
- Per-shipment destinations are handled but unverified against a live order Ozon
  actually split across addresses.
- `pay_order` cannot complete a card charge: that happens on Ozon's bank domain
  and needs banking credentials this server does not hold.
- A product card in the local index is read once and not refreshed.
- `quantity` is known only for products Ozon still offers to reorder: it is read
  from the order's «Повторить заказ» action, and a product no longer on sale is
  not in it.
- A selection can state more products than it serves — the count includes ones
  Ozon no longer shows.
- The index is filled from the pages the other tools read; a card Ozon no longer
  serves stays without a description, and its order line is still found by the
  order's own wording.
- Placing an order spends real money, and is gated separately from every other
  write.

## Development

```bash
make check-all   # ruff format --check, ruff check, ty, pytest with a coverage gate
```

`ty` runs with `all = "error"`, ruff with `select = ["ALL"]` and a curated ignore
list. Tests mirror `src/`; the service layer is driven through a stand-in for
`get_session()` and the transport through a stand-in for the HTTP session, so
nothing in the suite touches the network.

## Disclaimer

Scraping a personal account is against Ozon's Terms of Service. This project is
for personal, low-volume use, and you are responsible for how you use it.

## License

[MIT](LICENSE)
