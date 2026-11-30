# Offline Data Sync: Investigation and Refactoring Plan

**Status:** Proposed. Nothing in this document is implemented.
**Scope:** how the POS loads, stores, searches and synchronises master data (items, prices, stock, customers and the small configuration sets) for full offline use. The offline *sales* queue (`OFFLINE_SYNC.md`) is out of scope and must keep working unchanged.
**Code references:** line numbers are from `develop` at `d05445f5`.
**Supersedes:** the "continuous batching" approach of `LARGE_CATALOG_OPTIMIZATION.md` for catalogs above roughly 100k items (see the measurements below).

---

## 1. Summary

The client reports about 2.3–2.5 million records across DocTypes, and that the POS downloads a lot on start and seems to fetch again on every operation. The code confirms both, for these reasons:

1. **The sync has no memory.** Progress and "already synced" live in JavaScript memory only. Every page load, new tab or reopen restarts the full catalog download.
2. **The download query is O(catalog size) per call.** Each call sorts the whole item set (`GROUP BY` + `ORDER BY` + `OFFSET`). The total cost is therefore quadratic in catalog size. On a 400k-row benchmark one call takes 95–116 s, where a keyset page takes 10–31 ms.
3. **Nothing is incremental.** No endpoint filters by `modified`; deletions, disabled items, regrouped items and price changes are never reflected in the local copy.
4. **IndexedDB is not the primary source even when it is complete.** Group and brand tabs, scrolling, counts and search still hit the server, and several local read paths scan the whole table or silently look at only a slice of it.
5. **Customers are loaded all at once** into one HTTP response and one in-memory list.

The proposal is a resumable, checkpointed, incremental sync engine behind a new server API, with local-first reads and a different strategy per DocType. It is delivered in phases; Phase 1 needs no server change and removes most of the repeated fetching.

---

## 2. How it works today

```
page load
  └─ bootstrap (get_initial_data) → shift → POS Profile data
       └─ itemSearch.setPosProfile → loadAllItems
            ├─ get_items_count + first page (get_items)          # always, serverDataFresh is memory-only
            └─ startBackgroundCacheSync                          # get_items_bulk, 2000 rows, 3 in parallel
                 └─ worker.cacheItems → IndexedDB `items`        # bulkPut only, never pruned
       └─ posSync.preloadDataForOffline
            ├─ payment methods, sales persons, expense dialog data
            ├─ customers (full list, one response)               # second loader of the same data
            └─ invoice history (100), unpaid invoices (100), unpaid summary
       └─ customerSearch.loadAllCustomers (delta by client clock, whole list kept in Pinia)

while working
  ├─ group / brand tab click → get_items(_bulk) + get_items_count (server)
  ├─ search → local search, then a server search as well
  ├─ after each sale → get_invoices(100, with lines) + stock refresh of the sold items
  └─ stock: realtime events (lost while disconnected); periodic worker sync is OFF by default
```

Storage is one Dexie database, `pos_next_offline` (`utils/offline/db.js`), holding both the rebuildable caches (`items`, `customers`, `item_prices`, …) and the unsynced sales (`invoice_queue`, `expense_queue`). The worker (`workers/offline.worker.js`) opens it without declaring a schema; the main thread's `db.js` owns the schema and derives the Dexie version from a hash kept in `localStorage`.

---

## 3. Measurements

Measured on the development site (`main`, MariaDB with a 128 MB buffer pool). These are relative figures, not production figures; production hardware will be faster, but the shape of the cost will not change.

| What | Result |
|---|---|
| Payload per item row (`get_items_bulk`, 3 barcodes) | 654 B |
| Payload per customer row (`get_customers`) | 282 B |
| Payload per invoice row with lines and payments (`get_invoices`) | 522 B |
| Query plan of the `get_items_bulk` query | `Using temporary; Using filesort` |
| Same query shape, 400k synthetic items, `LIMIT 2000 OFFSET 0` | 94.8 s |
| … `OFFSET 100000` | 112.8 s |
| … `OFFSET 398000` | 116.3 s |
| Keyset page by primary key, same columns and join | 31 ms (start), 10 ms (at 398000) |
| Delta by `modified` index | < 1 ms |
| `modified` index exists on | Item, Item Price, Bin, Customer, Deleted Document, Pricing Rule |

Derived estimates (arithmetic on the figures above, not measured at scale):

- 400k items = 200 calls ≈ 6 hours of server time with the current query. Typical gateway timeouts are 60–120 s.
- 1M items ≈ 650 MB of JSON, 500 calls of 2,000 rows.
- 2.4M customers ≈ 680 MB in a single response, then held in browser memory with a lower-cased search copy per customer.
- At 65k items the same cost is roughly 15 s per call, which is consistent with the 3–5 minute claim in `LARGE_CATALOG_OPTIMIZATION.md`. The design works at that size and stops working somewhere above 100–200k.

How to reproduce: Appendix B.

---

## 4. Findings

### 4.1 Catalog synchronisation

| # | Finding | Evidence |
|---|---|---|
| F1 | "Fresh" and sync progress are in memory only, so each load restarts the download. | `stores/itemSearch.js:142`, `:878`, `:1461` |
| F2 | The page query sorts the whole set on every call. | `pos_next/api/items.py:1607-1618`; Section 3 |
| F3 | After 5 consecutive errors the loop `break`s into the completion block, which logs "COMPLETE" and sets `cacheReady`. A failed sync is reported as finished and the cashier works from a partial catalog. | `itemSearch.js:1680-1713` |
| F4 | No incremental sync: no `modified` filter, rows are only overwritten, nothing is pruned. Disabled, deleted and regrouped items stay cached. | `get_items*` in `items.py`; `offline.worker.js:833` (`bulkPut` only) |
| F5 | Prices are frozen at fetch time and only rows valid today are fetched, so a price that becomes valid tomorrow is missed. A change to Item Price does not update `Item.modified`. | `items.py:1646`, `_fetch_uom_prices_map` |
| F6 | Every tab starts its own Worker, so N tabs run N full syncs and N stock timers. The only cross-tab channel carries connectivity state. | `utils/offline/workerClient.js:49`; `offlineState.js:119` |
| F7 | A cache-structure or schema change clears the cache and triggers a full re-download. | `utils/offline/cache.js` (`getCacheVersion`, `initMemoryCache`) |

### 4.2 Local reads

| # | Finding | Evidence |
|---|---|---|
| F8 | Group tab, brand tab, scroll and search go to the server even when the local catalog is complete; each tab click also runs `COUNT(DISTINCT)` (a full scan). | `itemSearch.js:1362`, `:1791`, `:1974-2240`; `items.py:1735` |
| F9 | The server search is `LIKE '%word%'` over name, group and description: not indexable. | `items.py:1256` |
| F10 | The offline multi-word / "contains" search only looks at the first `limit × 10` rows in key order, so on a large catalog most items can never match. | `workers/offline.worker.js:587` (same pattern in `utils/offline/items.js:69`) |
| F11 | `getCacheStats` counts with a filter over every row and is called on each load and after each stock sync; group paging loads every item of the group and then slices. | `offline.worker.js:1339`, `:636` |
| F12 | Batch and serial data is cached only for the first 10,000 cached items. | `itemSearch.js:1721` |

### 4.3 Customers

| # | Finding | Evidence |
|---|---|---|
| F13 | `get_customers(limit=0)` returns every customer in one response (count, then `get_all` with that limit). | `pos_next/api/customers.py:69-77` |
| F14 | The whole list lives in a Pinia store plus a per-customer search index; the worker's search loads the whole table. | `stores/customerSearch.js:211-248`; `offline.worker.js:775` |
| F15 | Two independent loaders fetch the full list on first start. | `stores/posSync.js:434`; `customerSearch.js:226` |
| F16 | The delta checkpoint is the client's `new Date().toISOString()` set after the fetch finishes, compared with the server's local-time `modified`: wrong in negative-UTC time zones, dependent on the device clock, and it loses edits made during a long fetch. Deletions are learned only from realtime events, so a terminal that was offline never learns of them. | `customerSearch.js:221-265` |
| F17 | The customer refresh decision uses the *items* sync time, which every item write updates. | `posSync.js:362-363` |

### 4.4 Stock and repeated requests

| # | Finding | Evidence |
|---|---|---|
| F18 | Stock refreshes only for the items loaded on the current page; the periodic worker sync is off by default; realtime events are lost while offline and there is no catch-up. | `pages/POSSale.vue:1757-1764`; `stores/stock.js:115`; `pos_next/realtime_events.py:15` |
| F19 | After every sale the POS reloads 100 invoices with lines; every start refetches payment methods, sales persons, history and unpaid data. | `POSSale.vue:2410`; `posSync.js:365-466` |

### 4.5 Schema and migration hazards

| # | Finding | Evidence |
|---|---|---|
| F20 | The Dexie version is derived from a hash in `localStorage`. | `utils/offline/db.js:140` |
| F21 | `checkDBHealth` can `Dexie.delete` the whole database, taking unsynced sales with it. It is exported but never called today. It must stay unused. | `db.js:166-195`; `utils/offline/index.js:3` |
| F22 | Unsynced sales and rebuildable caches share one database. | `db.js:43-100` |
| F23 | *To verify:* POS settings, taxes and profile data have no persistent offline copy (only `sessionStorage` for item groups). Test by loading the POS cold while offline. | `stores/posSettings.js`; `composables/useInvoice.js:1456` |

Online-only today and out of scope: returns, coupon validation, customer credit, wallet.

---

## 5. What each DocType needs

| Data | Offline? | Scales with | Strategy |
|---|---|---|---|
| Item + Item Barcode + UOM Conversion Detail + variant attributes | Yes | POS-eligible items of the profile (item groups, brands, variants mode) | **Mirrored master**: keyset full sync, then delta by `modified` plus tombstones |
| Item Price | Yes | 1–few rows per item, profile price list | **Mirrored master**, own cursor; store `valid_from`/`valid_upto` and resolve the effective price at sale time |
| Bin (stock) | Yes | Profile warehouse (and its children) only | **Mirrored master**, cursor on `Bin.modified`, plus realtime, plus a refresh of cart lines before payment |
| Customer | Decision | Unknown, possibly millions | **Policy by size**: mirror with delta below a threshold; above it, a local hot set (recent, frequent, default, created offline) plus server search |
| Pricing Rule, Promotional Scheme, coupons, payment methods, sales persons, taxes, POS Profile/Settings, item groups, brands | Yes | Tiny | **Config snapshot**: pull whole when its fingerprint changes; persist all of it |
| Serial No / Batch | Only for tracked items | Can be very large | **On demand with a time limit**; mirror only active serials of the profile warehouse and only for tracked items |
| Sales Invoice history, unpaid invoices | Convenience | Bounded (100) | **On demand** |
| Offline invoice and expense queues | Yes | Small | **Write queue**, unchanged, in its own database |
| Other warehouses, other price lists, ledgers | No | | Never synced |

Deletions: Frappe writes a row to `Deleted Document` for any deleted document of any DocType (`frappe/model/delete_doc.py:195`), so tombstones need no new tracking. Child rows removed by saving the parent (a barcode taken off an item) bump the parent's `modified`, so the item delta carries them. `Deleted Document` can be cleared after 180 days by Log Settings, so the manifest must report a retention horizon.

---

## 6. Target architecture

### 6.1 Server API (new module `pos_next/api/sync.py`; names are tentative)

All endpoints are `POST` with type-hinted arguments, require membership of the POS Profile (the gate `get_sales_persons` already uses) and read through scoped queries. They must work for a user with only the POSNext Cashier role.

- `get_manifest(pos_profile)`: server time (database clock), `scope_hash` (item groups, brands, warehouse, price list, company, variants mode), per-entity counts, tombstone horizon, API version.
- `pull_items(pos_profile, after_name, limit)`: keyset by primary key, returning the same enriched item shape plus barcodes, UOMs and price rows with validity windows.
- `pull_changes(pos_profile, entity, cursor, limit)`: ordered by `(modified, name)`. Returns `upserts`, `deletes` (tombstones plus rows that left the scope: disabled, `is_sales_item=0`, regrouped out of the profile, brand no longer allowed) and the next cursor. Entities: `item`, `item_price`, `bin`, `customer`, `config`.
- `get_customers_page` / `search_customers`: server-side search and paging for the large-customer policy.

Cursor rules:
1. Take `snapshot_ts` from the **server** before a full sync begins. After the full sync, the delta starts from `snapshot_ts`, so anything that changed while the multi-hour download ran is re-applied (upserts are idempotent).
2. Each delta reads from `cursor − overlap` (default 60 s) to tolerate transactions that commit after their `modified` time. Rows seen twice are harmless.
3. The cursor is `(modified, name)`, so rows with identical timestamps are neither skipped nor repeated across pages.
4. A cursor older than the tombstone horizon forces a full resync of that entity.

### 6.2 Client sync engine

- One engine in the existing offline worker (`utils/offline/syncEngine.js`, new), driven by a persisted `sync_state` table:

  ```
  sync_state: &entity            // 'item' | 'item_price' | 'bin' | 'customer' | 'config:*'
    scope_hash, generation,
    phase: 'idle' | 'full' | 'delta',
    full_after_name,             // keyset position of the full sync
    snapshot_ts,                 // server time at the start of the full sync
    delta_cursor,                // [modified, name]
    last_success_at, row_count, last_error
  ```

- **Atomic batches:** write the batch and advance the cursor in one IndexedDB transaction, so a killed sync resumes exactly where it stopped.
- **Generation prune:** a full sync stamps each row with the new generation; only after the entity completes are rows from older generations deleted. This removes stale, disabled, deleted and out-of-scope rows without wiping the cache first.
- **Completeness:** `catalog_ready` is set only when the full phase finished. A partial catalog is reported as partial in the UI and never as complete (fixes F3).
- **Scope change:** a different `scope_hash` in the manifest triggers a new full phase for the affected entities (this replaces the surgical group diff in `handlePosProfileUpdateWithRecovery`, or keeps it as an optimisation).
- **Triggers:** app start (if the last delta is older than a few minutes), reconnect, a lightweight realtime hint (`pos_catalog_changed` carrying only entity names), an interval, and the manual refresh button. Triggers coalesce.
- **Prices:** the client stores the price rows with their validity windows and picks the effective rate for the sale date, so a price that becomes valid tomorrow works without a new sync.
- **Stock and offline sales:** displayed stock = server quantity − quantity of unsynced queued invoices. A stock delta never overwrites local reservations made by offline sales.

### 6.3 Multiple tabs

- A single leader per profile runs the engine, elected with `navigator.locks.request("pos_next:sync:<profile>")` (the pattern and heartbeat fallback already exist in `utils/checkoutTabGuard.js`). The browser releases the lock when the tab dies, and another tab takes over from the persisted checkpoint.
- Followers read IndexedDB and get progress through a `BroadcastChannel`. No tab other than the leader starts background sync or the stock timer (fixes F6).

### 6.4 Local-first reads

- Browse, group and brand tabs, counts, scrolling and search are served from IndexedDB through the worker, using indexes instead of scans: a token index (`*search_tokens`) for contains and multi-word search, existing `item_group` and `brand` indexes, and counters kept by the engine instead of filter-counts.
- Customers are searched in the worker with a limit and a cursor; the full list is never loaded into the main thread or Pinia.
- The server is contacted only for deltas, for the stock refresh of cart lines before payment, for items outside the profile scope, and while `catalog_ready` is false.

### 6.5 Storage layout

- `pos_next_offline` keeps the write queues (`invoice_queue`, `expense_queue`, drafts, settings) and is never wiped by cache logic.
- A new `pos_next_catalog` database holds the mirrors (`items`, `item_prices`, `stock`, `customers`, `sync_state`, …). It can be dropped and rebuilt at any time without touching a single unsynced sale. It uses explicit Dexie versions in code rather than a `localStorage` hash.
- Request `navigator.storage.persist()` and surface the quota in the sync status.

---

## 7. Phases

Sizes: S ≈ days, M ≈ 1–2 weeks, L ≈ 2–4 weeks. Each phase is shippable on its own.

### Phase 0: Measure and decide (S, no code)

- Run the Appendix A counts on the client's site; capture the request list of a cold start and of a typical sale (HAR).
- Decide the customer policy and threshold, the profile scope (which groups and brands each profile sees), and whether a server-generated snapshot is acceptable for the first download.
- **Why first:** the customer strategy and the realistic catalog size depend on numbers the client has not given yet.

### Phase 1: Stop the repeated fetching (M, client only)

- Persist `catalog_ready`, `scope_hash` and `last_full_sync` in `settings`; skip the full re-download when complete and in scope; stop reporting a failed sync as complete (F1, F3).
- Elect a sync leader with Web Locks; only the leader runs background sync and the stock timer (F6).
- Serve group, brand, scroll and search from IndexedDB when `catalog_ready`; drop the per-click count and the parallel server search (F8).
- One customer loader; time-to-live per small dataset in `preloadDataForOffline`; history reloads lazily when its dialog opens (F15, F17, F19).
- Worker: counters instead of filter-counts, a search fallback that scans the whole table with early exit, remove the 10,000 cap (F10–F12).
- **Why now:** no server change, low risk, immediate relief. **Limit:** it cannot make the first sync finish at millions of rows; Phase 2 does.
- Files: `stores/itemSearch.js`, `stores/posSync.js`, `stores/customerSearch.js`, `pages/POSSale.vue`, `workers/offline.worker.js`, `utils/offline/workerClient.js`.
- **Exit criteria:** reloading with a complete catalog issues no item-list requests; two tabs run one sync; an aborted sync never shows as complete.

### Phase 2: Server sync API (M–L)

- `pos_next/api/sync.py` with the endpoints of 6.1, price rows with validity windows, tombstones, scope eligibility, indexes confirmed with `EXPLAIN` on a large dataset (a patch only if one is missing).
- Keep `get_items*` and `get_customers` unchanged for older installed bundles.
- **Why:** removes the O(N) per call root cause (F2) and provides the incremental data (F4, F5, F16).
- **Exit criteria:** keyset page p95 < 100 ms at 1M rows; delta of 1,000 changes < 1 s; cashier-only user passes.

### Phase 3: Client sync engine and schema (L)

- `syncEngine.js`, `sync_state`, atomic batch plus cursor, generation prune, scope-hash resync, triggers, leader integration, the separate `pos_next_catalog` database, explicit Dexie versions.
- Remove sync logic from `itemSearch.js` (keep it as a reader) and from `posSync.js`.
- Files: new `utils/offline/syncEngine.js`; `utils/offline/db.js` (split); `workers/offline.worker.js`; `utils/offline/workerClient.js`; `stores/itemSearch.js`; `stores/posSync.js`.
- **Exit criteria:** kill the tab at any point and the next start resumes; a second start after completion makes one delta call.

### Phase 4: Local search and read path (M)

- Token index, per-group counters, worker-side customer search with paging; remove the Pinia full lists.
- **Exit criteria:** search p95 < 100 ms at the agreed catalog size on a mid-range device; no filter-count scans.

### Phase 5: Customers by size (M)

- Mirror with delta and tombstones below the threshold; hot set plus server search above it; customers created offline stay local until synced.
- Files: `stores/customerSearch.js`, `customers.py`, `CreateCustomerDialog.vue`.

### Phase 6: Stock, batch and serial (M)

- Cursor on `Bin.modified` plus catch-up after reconnect; overlay of unsynced local sales; serial and batch data on demand with a time limit and a mirror only for tracked items in the profile warehouse.
- Files: `stores/stock.js`, `pos_next/api/items.py`, worker.

### Phase 7: Rollout and operations (S–M)

- Per-site feature flag in POS Settings, sync status UI (progress, last success, errors), kill switch, telemetry of sync duration and bytes.
- If a first sync of 1M or more items is still too long: nightly compressed snapshot files per profile scope, downloaded in resumable chunks.

---

## 8. Migration

- **Never wipe the queue.** Move the mirrors to the new database; leave `pos_next_offline` and its queues untouched. Do not wire up `checkDBHealth`'s delete path (F21).
- **No cold re-download.** Existing `items` rows are imported as generation 0; the engine's first run walks the keyset, upserts and prunes, so cashiers keep a usable catalog throughout.
- **Old bundles.** The PWA may serve an older bundle for a while; keep the old endpoints and gate the new engine behind a flag.
- **One writer per table.** The old path and the new engine must never write the same tables; the flag selects one.
- **Versioning.** Replace the `localStorage` hash with explicit Dexie versions in code. Verify what happens today when `localStorage` is cleared while IndexedDB persists (the in-app "clear cache" action clears both).
- **Server.** Additive only. Any new index goes in as a patch, tested on a site with real data volume.

---

## 9. Risks

| Risk | Mitigation |
|---|---|
| A row commits after its `modified` time passed the cursor | Overlap window; idempotent upserts |
| Deletion records cleared (180 days) | Manifest horizon; older cursor forces a full resync |
| Scope changes during a sync (groups, brands, warehouse, price list, variants mode) | `scope_hash` check on every batch; restart the affected entity |
| First sync of 1M+ items is still long | Resumable keyset; scoped catalogs; optional snapshot files |
| Price date resolved on the device vs the site's time zone | Store the site date with the manifest; define one rule and test around midnight |
| Storage quota, Safari eviction, low-memory devices | `storage.persist()`, quota in the status UI, token index built in the worker in chunks |
| Stock double counting between offline sales and incoming stock | Overlay formula in 6.2; test with queued sales during a delta |
| New endpoints refused for a cashier-only user (as happened with Batch, Sales Person, Serial No) | Test with the real role profile from the first commit |
| Realtime hints lost | Intervals and reconnect triggers remain the safety net |

---

## 10. Testing strategy

**Backend (`pos_next/tests/test_sync_*.py`, site `main`, own data)**
- Keyset: no skipped or duplicated rows while rows are inserted, updated and deleted between pages (use the second-connection helper in `invoice_fixtures`).
- Delta: price change, price validity window, barcode added and removed, UOM change, disable, delete, regroup out of scope, brand restriction, customer disable and delete, cursor replay, overlap, horizon.
- Permissions: cashier-only role profile, a user outside the POS Profile, and the guest case.
- Scale run outside the repo (synthetic rows, like Appendix B) with p95 thresholds.

**Frontend (vitest with a fake IndexedDB)**
- Kill and resume at every step; batch and cursor atomicity; prune only after completion; scope change; two engines with a mocked lock; an aborted sync never marks the catalog complete.

**Regression for offline sales**
- Sale while offline, reload, reconnect, sync: one invoice, no duplicates. Existing modules `test_sync_row_handling`, `test_draft_key`, `test_submit_invoice_cleanup` stay green.

**Manual matrix**
- Cold start in airplane mode; close a tab mid-sync; two tabs; price change while offline; stock change on another terminal; item disabled, deleted, regrouped; customer deleted; clear-cache action; schema upgrade with an old cache present.

**Proposed targets (to validate in Phase 0 and 3)**
- Reload with a complete catalog: one delta request, no list request.
- Delta p95 < 1 s for 1,000 changes. Keyset page p95 < 100 ms at 1M items.
- Local search p95 < 100 ms at the agreed catalog size on a mid-range device.
- No browser memory growth proportional to customer count.

---

## 11. Open decisions

1. Customer policy: mirror threshold, and whether every customer must be findable offline.
2. Profile scope: do all profiles see the whole catalog, or are item groups and brands configured per profile?
3. Is a server-generated snapshot acceptable for the first download of very large catalogs?
4. Which devices must be supported (memory and storage), and is `storage.persist()` available on them?
5. Rule for the effective price date offline (device date vs site date).

---

## Appendix A: Phase 0 counts (read-only; run on the client's site)

```sql
SELECT 'Item (enabled, sales)'   AS doctype, COUNT(*) FROM `tabItem` WHERE disabled = 0 AND is_sales_item = 1
UNION ALL SELECT 'Item (variants)',          COUNT(*) FROM `tabItem` WHERE disabled = 0 AND is_sales_item = 1 AND IFNULL(variant_of, '') != ''
UNION ALL SELECT 'Item Barcode',             COUNT(*) FROM `tabItem Barcode`
UNION ALL SELECT 'UOM Conversion Detail',    COUNT(*) FROM `tabUOM Conversion Detail`
UNION ALL SELECT 'Item Price (selling)',     COUNT(*) FROM `tabItem Price` WHERE selling = 1
UNION ALL SELECT 'Bin (all warehouses)',     COUNT(*) FROM `tabBin`
UNION ALL SELECT 'Customer (enabled)',       COUNT(*) FROM `tabCustomer` WHERE disabled = 0
UNION ALL SELECT 'Serial No (active)',       COUNT(*) FROM `tabSerial No` WHERE status = 'Active'
UNION ALL SELECT 'Batch',                    COUNT(*) FROM `tabBatch`
UNION ALL SELECT 'Pricing Rule',             COUNT(*) FROM `tabPricing Rule`
UNION ALL SELECT 'Sales Invoice (30 days)',  COUNT(*) FROM `tabSales Invoice` WHERE posting_date >= CURDATE() - INTERVAL 30 DAY
UNION ALL SELECT 'Deleted Document',         COUNT(*) FROM `tabDeleted Document`;

-- per profile: how many Bin rows and Item Price rows apply
SELECT warehouse, COUNT(*) AS bins FROM `tabBin` GROUP BY warehouse ORDER BY bins DESC LIMIT 20;
SELECT price_list, COUNT(*) AS prices FROM `tabItem Price` GROUP BY price_list ORDER BY prices DESC LIMIT 20;
```

## Appendix B: Query cost benchmark (how the numbers in Section 3 were produced)

Session-only `TEMPORARY` tables shaped like `tabItem` (primary key `name`; indexes on `item_name`, `item_group`, `modified`; a TEXT `description`) and `tabItem Barcode` (index on `parent`), 400,000 rows each, generated with MariaDB's `seq_1_to_400000`. The timed statements were:

1. The `get_items_bulk` shape: `LEFT JOIN` barcodes, `GROUP BY` the 13 selected columns, `ORDER BY item_name`, `LIMIT 2000 OFFSET {0, 100000, 398000}`.
2. A keyset page: same columns and join, `WHERE name > '<last name>' GROUP BY name ORDER BY name LIMIT 2000`.
3. A delta: `WHERE modified > NOW(6) - INTERVAL 60 SECOND`.

Each was wrapped in `SELECT COUNT(*) FROM (…) q` and timed with `NOW(6)`. Re-run it on production-like hardware and data before fixing the Phase 2 targets.
