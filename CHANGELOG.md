# Changelog

Notable changes are documented here. The format follows
[Keep a Changelog](https://keepachangelog.com/); versions follow
[SemVer](https://semver.org/).

## [Unreleased]

### Added

- **The browser holding the session can be chosen.** `OZON_BROWSER_CHANNEL`
  runs an installed Chrome or Edge, `OZON_BROWSER_EXECUTABLE` any other
  Chromium-family browser by path; unset, Playwright's Chromium as before. Both
  at once, or a channel outside the Chromium family, stop the server at start.
  The log names the browser each time it starts.
- `OZON_BROWSER_HIDDEN=1` keeps asking macOS to hide the browser while it
  starts, so a desktop install does not leave a window in front of the user;
  best-effort, the window can still show briefly. No effect elsewhere.
- **A captcha is solved by the account owner.** Ozon's demand for one is told
  apart from the challenge a browser passes by itself: tools answer
  `[captcha_required]`, and nothing is sent to Ozon until it is solved.
  `session_status().captcha_pending` and the metric `ozon_mcp_captcha_pending`
  report it.
- `OZON_TELEGRAM_BOT_TOKEN`, `OZON_TELEGRAM_CHAT_ID`: the captcha is sent to the
  owner's Telegram chat, where they answer with a number. Unset, it waits in the
  browser's window.
- `OZON_INDEX_PASS_REQUESTS` (400): a sync pass makes a limited number of
  requests and leaves the rest to the next one.

### Changed

- The index sync is slower and reads less. Defaults: a pass a day instead of
  four, 5 s between requests on average instead of 1 s, an hour after a failed
  pass and twice as long after each further one. «Купленные товары» is read from
  its new end once it has been read whole, so `price_now` is the price at the
  time the row was read.
- A list ends at a page that repeats what was already read. Some lists serve
  their last page again past the end, and the walk followed it up to its limit
  of 200 pages.
- A challenge raised mid-session is passed in the browser that is already open;
  a new one is started only when that fails.
- A cookie rotated over HTTP keeps its expiry and flags when it is put back into
  the browser, so it is written to the profile.
- A browser that fails to launch — one not installed, say — stops Playwright as
  well, instead of leaving it to refuse every later start.

## [1.6.0] - 2026-12-10

### Added

- **A local index of the account**, off unless `OZON_INDEX_ENABLED=1`. Orders
  with their lines, «Купленные товары», favorites, wishlists, selections and
  product cards are copied into SQLite and searched there, without a request to
  Ozon. Answering "did I buy this, when and for how much" took a walk over the
  orders, one request each; it now takes a query.
- `search_index(query, scope, price_min, price_max, date_from, date_to,
  received, limit)`: every word has to match as a substring, ignoring case and
  «ё»/«е», in the title, the variant, the seller, or the product's description
  and characteristics. Order lines carry the order number, the day it was
  ordered, the quantity, the price paid, the parcel's outcome and the day it
  settled; the date window is on the day ordered; saved items carry the list and the listed
  price. Each answer includes `status` — how far back the orders reach and what
  is still unread.
- `indexed_product(sku)`: the stored description and characteristics, which
  outlive the product's card on Ozon.
- `index_status()` and `sync_index()`: what the index holds, and a sync pass on
  request.
- Background sync: a pass at start and every `OZON_INDEX_REFRESH_SECONDS`
  (`OZON_INDEX_RETRY_SECONDS` after a failed one). A settled order is opened
  once and a product card read once, so only the first pass reads the whole
  account. Each request is its own job on the session thread,
  `OZON_INDEX_PAUSE_SECONDS` apart, so tool calls are not held for the length of
  a pass.
- `order_products` states `quantity`, `ordered_at` — the day the order was
  placed — and per parcel `status_date`, the day it was received or cancelled.
  The order list prints none of the three; the order's own page does.
- `session_status().index_enabled`, and the `[index_disabled]` error code.
- `inspect_page(path, backend, widget, find)`, off unless `OZON_ENABLE_DEBUG=1`:
  a page as Ozon serves it, before any parser — its widgets, the strings holding
  a given text, the raw state of one widget. For finding what Ozon renamed when
  a tool starts answering with nothing.
- Metrics `ozon_mcp_index_last_success_timestamp_seconds`,
  `ozon_mcp_index_last_run_success` and `ozon_mcp_index_rows{table}`.

### Changed

- The session is closed when the server stops. Chromium writes its cookie jar
  out on exit, and the browser was being closed from a thread Playwright does
  not answer to, so it was killed with the process and every token rotated
  since it last closed was lost: a server that had been busy for hours came
  back from a restart signed out. Open connections now get five seconds to
  finish, then the browser is closed on its own thread.
- A login that is waiting for its code keeps its browser. A signed-out profile
  is put back from the kept copy, which closes the browser — and between
  `start_login` and `submit_login_code` the browser is holding the form the
  code goes into, so any call arriving in that window closed it. The copy is not
  restored while a login is under way, and the index sync skips its pass.
- The order list is read by meaning rather than by one spelling. Ozon moved the
  item link from `order=` to `orderNumber=` and the status from «Получен» /
  «Отменён» to «Получено» / «Отменено»; every row then came back with no
  `order_number` and as `active`, so `list_orders` handed out nothing the other
  order tools could take and `bought_items` matched nothing. Both link forms are
  accepted and the status is matched by its stem.
- The order archive is paged again. Its "load more" cursor was renamed from
  `archiveOrdersStart` to `archive_page_offset`, and with the old name alone
  the archive ended at its first page — 27 orders of several hundred.
- A selection longer than one page is read whole. Its product container is
  continued by a cursor on the last product served; asked for by page number
  alone it answers with the first page again, so `selection_products` stopped
  at ten.
- An order still in flight has no `date`. Its row prints a delivery window —
  «Доставим 6 – 16 декабря» — which was read as a status date and placed the
  order a year in the past.

## [1.5.2] - 2026-12-10

### Changed

- A browser start that fails Ozon's challenge is retried once, and the challenge
  is given up to half of `OZON_BROWSER_TIMEOUT` to clear instead of a fixed
  12 s. A single failed start no longer fails the tool call.
- A failed start is logged with the title of the page it stopped on.
- The browser is started with Playwright's default arguments again: the 1.5.1
  change did not affect the challenge.

## [1.5.1] - 2026-12-10

### Changed

- The browser starts without `--disable-field-trial-config`. Reverted in 1.5.2.

## [1.5.0] - 2026-09-02

### Fixed

- **The rating was empty and the review count was wrong.** `score` was "the first
  three strings in the score widget" and came back as an empty list, while
  `count` was the number of reviews on the page — so a product with 155 847
  reviews reported 30. Both now come from the fields Ozon states: `totalScore`
  and `reviewsCount`.
- `get_reviews` fetched the first page twice.

### Added

- `get_reviews(limit=…, sort="useful"|"best"|"worst")`: pages are walked to the
  depth asked for, and the answer reports `count` (the product's total) beside
  `fetched` (what came back). Ozon has no filter by star, so the complaints are
  reached with "worst" plus depth.
- `Reviews.distribution` — reviews per star, as Ozon breaks it down.
- A review now carries «Достоинства» and «Недостатки» apart from the comment, its
  useful votes, its reply count, whether Ozon marks the author as having bought
  it, its date as YYYY-MM-DD rather than a unix stamp, and **the variant it is
  about**: a card's reviews cover its sizes and colours.
- `ProductCard.rating`, `reviews_count` and `questions_count`, read from the card
  itself — no extra request to know how a product is rated.

## [1.4.1] - 2026-09-02

### Fixed

- The instructions a client is handed on connect said nothing about the purchase
  history, the three prices or how Ozon's text search behaves — all of it lived
  only in the tool descriptions and the README, and an agent that had read the
  instructions still got each of them wrong in turn. They now carry: what
  «Купленные товары» is and is not, the bought_items loop with its coverage
  fields, that «С банками» is the charged price, that search's limit is depth and
  its matching is literal about brand words, and that order dates are status
  dates.

## [1.4.0] - 2026-09-02

### Changed

- `purchases(with_status=…)` is replaced by **`bought_items`**, because the
  answer has to carry its own coverage. Resolving a purchase against the orders
  costs a request per order, so any bounded scan is partial — and a plain list
  cannot say how far it looked, which is how a client timed out on a full sweep
  and then reported one confirmed item as if that were the finding.
  `bought_items` returns the items plus `scanned_orders`, `scanned_back_to`,
  `complete`, `unresolved` and `provisional`.
- `bought_items(skus=[…])` asks about named products only, skipping the purchase
  index — the cheap way to continue further back. Continuing by repeating the
  query with `scan_before` alone does not work and is documented as such: the
  items already placed live in newer orders, so they come back unresolved.

### Fixed

- «Отменён» was treated as final. The scan stopped at the first order holding a
  sku, so a jogger refused in August was reported as never received although an
  order from February had it as «Получен». Only a receipt settles a sku now;
  cancelled-only ones come back as `provisional`, and a stepwise walk reproduces
  the exhaustive one exactly (11 received, 17 refused, 1 absent from 870 orders).

## [1.3.0] - 2026-09-02

### Fixed

- **A date window deep in the archive answered "nothing".** The archive is a
  newest-first cursor, so a window has to be walked down to — but the limit
  counted every row scanned, not the rows inside the window, so asking for July
  2024 with a limit of 500 stopped somewhere in 2025 and reported an empty month
  that in fact held eleven orders. The limit now counts matches, and paging ends
  once a page is wholly older than the window.

### Changed

- `order_products` reports each item's parcel: `shipment_status`
  («Получен» / «Отменён»), `received` and the order number. An order is delivered
  in parcels with separate fates — refusing something at the pickup point cancels
  its parcel while the rest of the order is received — and flattening them lost
  that, so a sku appearing in two parcels is now kept once per parcel.
- `purchases` returns `Purchase` rather than `Tile`, and its docstring says what
  the list is: everything ever **ordered**, refusals included, with no status and
  a catalogue price rather than the price paid.

### Added

- `purchases(with_status=true)` fills in each item's outcome from the orders —
  `order_number`, `order_status`, `received` — with `scan_orders` bounding how
  deep it looks. `received` null means "not found among the orders scanned".
  Measured on the account it was built against: 870 orders reaching back to 2020,
  0.16 s each, so a full sweep is about two and a half minutes; Ozon has no
  search over orders, which is why the purchases list is used as the index.

## [1.2.1] - 2026-09-02

### Fixed

- Search phrases were escaped twice, so any query with non-ASCII characters
  reached Ozon as nonsense — "тунец" as `%25D1%2582…` — and Ozon answered it with
  whatever it liked: car accessories, for canned tuna. 1.2.0 added the escaping
  in the service without noticing that the transport escapes the path as well.
  The transport now leaves `%` alone, and the phrase is escaped once, at the one
  place that knows it is a value.
- `get_search_filters` and the purchase-history search did not escape the phrase
  at all: one holding `&` detached into a parameter of its own.

## [1.2.0] - 2026-09-02

### Fixed

- **A widget name is now matched whole.** Names were matched by prefix, so asking
  a product card for `webPrice` could return `webPriceDecreasedCompact` instead —
  whichever Ozon served first. The same card therefore answered with its price or
  with «Стало дешевле» at random, which is how `find_cheaper` came to report
  "nothing is cheaper" for a product it had failed to price.
- **`search` walks the results.** It read one page and stopped, and a page is not
  the results: some queries put no tiles in the page at all and serve them only
  through its paginator, which was never followed because that widget is named
  `infiniteVirtualPaginator`. `limit` is now depth, and pages are walked to meet
  it.
- **A query with no exact match no longer answers with unrelated products.** Ozon
  marks that continuation `non_found=1` and fills it with "you might also like";
  those pages are dropped, so such a query returns nothing instead of ranking car
  cloths as the cheapest mouse.
- **`find_cheaper` raises when it cannot read the base price**, instead of
  answering with an empty list that reads as "nothing is cheaper".
- The card's sku came back as «Артикул: 3662719065», label and all, breaking every
  URL built from it.
- `start_login` reported "a code was sent" without checking that Ozon had moved on
  to asking for one. An address Ozon does not know, or a form that wanted a phone,
  therefore became "waiting for a code that never arrives" — now it says what the
  form said.
- `entrypoint.sh` clears a stale X lock and fails loudly if the display does not
  come up. A container that was stopped and started rather than recreated kept its
  `/tmp`, Xvfb refused the display, and the server ran with /metrics answering and
  every tool failing.

### Changed

- Prices are read from the fields Ozon names: `price` is «С банками» — what is
  actually charged — with `price_regular` and `price_old` beside it, on both cards
  and tiles. `ProductCard.price_list` is gone; it was the first money-looking
  strings in the widget, in payload order.
- `search(sort="cheap"/"expensive")` ranks on the payable price rather than
  trusting Ozon's own order, which goes by a different figure.
- `find_cheaper` merges two sources into one ranking: Ozon's «Есть дешевле или
  быстрее» offers for this exact product, and a price-sorted search by the card's
  title, filtered to lots whose titles actually resemble it. Offers carry
  `seller` and `delivery`.

### Added

- `ProductCard.available`, and `cheaper_offers` / `cheaper_from` — Ozon's own count
  of other offers and the lowest price among them.

## [1.1.1] - 2026-09-01

### Fixed

- The checkout could describe an order the caller had not composed. Ozon's
  checkout is a snapshot of the cart's ticks taken when checkout is entered, and
  only an entry replaces it — the cart reported one item and 649 ₽ while the
  checkout kept two and 768 ₽, in the site's own browser as well. `get_checkout`
  and `place_order` now enter checkout the way the cart's «Перейти к оформлению»
  button does, which keeps the options already chosen. The `initCheckoutState`
  action this used to rely on answers 503 and never rebuilt anything.

## [1.1.0] - 2026-09-01

### Added

- **A selection's products can be read**: `selection_products` lists what a
  «Подборка» holds. Neither the list nor the edit form carries them — the list
  states a count, the form only the text fields — so they come from the
  selection page's own container, named explicitly because the page's paginator
  points at recommendations instead.
- `add_to_selection` / `remove_from_selection`. Ozon has no "add": the form
  always submits the whole list, so sending only the additions replaced the
  selection with them. These read the current products first.
  `set_selection_items` stays as the way to set the whole list at once.
- `create_selection` now returns the selection's link.

### Fixed

- `delete_selection` reported a refusal as a success. Ozon answers one with
  HTTP 200, empty error fields and the reason in a notification bar, so the
  outcome is now decided by re-reading the list — and the selection has to exist
  first, because a uuid that was never there is absent from the list too.

## [1.0.0] - 2026-09-01

First stable release. 39 tools over one ozon.ru buyer account.

### Reading

- **Orders** — active, archive or both, each with its order number, status,
  state, pickup point, slot and ETA; optionally within a date range. Money as
  Ozon states it: «К оплате при получении» per delivery group, price and payment
  state per item, no invented order total. Items of one order with sku, title,
  price paid, chosen variant and seller.
- **Purchase history** — the whole list, or Ozon's own server-side search over it.
- **Returns** — number, application date, status, amount and the products going
  back.
- **Catalog** — storefront search by text and/or category with sort and facet
  filters; product cards with variants, characteristics and gallery; descriptions;
  reviews; delivery estimates; "find the same thing cheaper".
- **Cart** — items, quantities, ticks, Ozon's group headings, and the size Ozon
  itself declares.
- **Favorites, wishlists and «Подборки»** — contents, sizes, membership,
  visibility.
- **Money** — Ozon Card balance, points by type, burning points, per-store seller
  bonuses, and a price watch over favorites.

### Changing (behind `OZON_ENABLE_WRITES`)

- Cart quantities and the ticks that decide what an order contains.
- Favorites; wishlists created, filled and deleted; selections created, filled,
  renamed, published and deleted.
- Order cancellation, whole or item by item, returning the items to the cart.

### Ordering (behind `OZON_ENABLE_ORDERS`)

- Forming a checkout from the ticked cart items, reading everything it offers —
  payment methods, pay-on-delivery with its scope, destinations, pickup points,
  shipments, points, totals — and setting any of it in one call.
- Placing the order against a total the caller confirms, and reporting what a
  card payment still needs.

### Operational

- One browser bootstrap per session, then direct HTTP with Chrome's TLS
  fingerprint; no tool renders a page.
- Persistent Chromium profile as the session's home, backed up and restored
  around a sign-out; interactive recovery by one-time code.
- Retries with a cap and jitter, `Retry-After` honoured, upstream failures raised
  rather than returned as empty results.
- Errors carry a machine-readable code beside a sentence written to be relayed.
- Prometheus metrics at `/metrics`; `stdio` and `sse` transports.
