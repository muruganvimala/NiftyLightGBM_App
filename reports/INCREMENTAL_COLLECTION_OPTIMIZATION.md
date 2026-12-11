# Incremental Collection Optimization

Date: 2026-12-10. Offline analysis and offline tests only. No broker authentication, no live
requests, collector/scheduler not run, `.env` not read, production model, historical candles and
`nifty_ml_dataset.csv` untouched.

## 1. Current API request flow (traced from code)

One scheduler cycle (`DerivativesCollectionScheduler.collect_once`), every 5 minutes, ~74 slots/day
(09:20 → 15:30 IST):

| # | Source | SmartAPI call | Range sent before this change |
|---|--------|---------------|-------------------------------|
| 1 | Index candles | `getCandleData` (NSE, FIVE_MINUTE) | 09:15 → 15:30 today |
| 2 | Futures candles | `getCandleData` (NFO) | 09:15 → 15:30 today |
| 3 | Futures OI | `getOIData` (NFO) | 09:15 → 15:30 today |
| 4 | Underlying LTP | `getMarketData` FULL (1 token) | snapshot |
| 5–9 | Options chain | `getMarketData` FULL, ≤50 tokens each; 236 contracts → 5 calls | snapshot |
| – | Instrument master | none per cycle (`requests.get` only if the JSON cache is missing or `refresh=True`); the cache file is re-read from disk by each `resolve_*` call | – |

= 9 broker calls per cycle, 666/day, of which 3/cycle (222/day) are historical-candle endpoints. All go
through `AngelClient.request`: one lock, ≥1.0 s between request starts, bounded retries
(`API_MAX_RETRIES`=3, hard cap 5), provider-rate-limit backoff 5/10/15 s (cap 20 s).

## 2. Root cause of the unnecessary repetition

`HistoricalDataFetcher.fetch` always built `fromdate = <date> 09:15`, and the scheduler passes
`start == end == today` for every cycle. Nothing consulted what was already persisted, so cycle *k*
re-downloaded and re-validated *k* candles per source (≈2,775 rows/source/day instead of ≈75 new ones).
Duplicate prevention (`_persist`, `_persist_rows`) already made this *correct* (idempotent, original
availability kept) but not *cheap*.

Important finding: the number of calls was **not** inflated by the full-day range — it was already one
call per endpoint per cycle. Incremental windows therefore cannot reduce call count by themselves.
Evidence also does not show payload size caused the Dec 10 rate-limit: the 12:10:13 index request, the
first historical request of that cycle, was already rejected (see
`DECEMBER_10_COLLECTION_FAILURE_INVESTIGATION.md`). Another client on the same key/IP remains the
unproven-but-open hypothesis.

## 3. SmartAPI behaviour — verified vs. uncertain

Verified from project evidence:
- `fromdate`/`todate` as `YYYY-MM-DD HH:MM` with `todate=15:30` works (Dec 10 11:58 one-shot returned 32
  candles; the same params are used by the historical download).
- Responses contain the forming candle; the project already rejects it (`start + 5 min > retrieved_at`).
- Rate-limit rejection arrives as an SDK `DataException` with the text "exceeding access rate".

NOT verified (no live request allowed; not guessed):
- Whether `fromdate` is inclusive or exclusive at an exact candle start.
- Whether a mid-session `fromdate` (e.g. `10:50`) is honoured to the minute by every instrument/endpoint.
- Whether the provider ever corrects an already-published candle.
- Published per-endpoint quotas were not re-confirmed offline; treat any number as unconfirmed.

Design consequence: the implementation does not depend on any of these. Overlap makes inclusivity
irrelevant; if the provider ignores a mid-session `fromdate` and returns more rows, results are
identical (deduped); conflicting values for a stored candle still raise.

## 4. Approach comparison

| Approach | Safe? | Problem |
|----------|-------|---------|
| A. Latest candle only | No | One late/missing/delayed candle is never recovered; relies on exact-boundary semantics that are unverified; a missed slot leaves a permanent hole. |
| B. Fixed window of last 2–3 candles from "now" | Mostly | Recovers short delays, but a missed slot longer than the window leaves a hole; window is anchored to the clock, not to what is stored. |
| C. Checkpoint = last persisted candle (+ overlap) | Yes | Needs a trustworthy checkpoint. Using the CSV itself solves this. |

**Recommended and implemented: C with configurable overlap (default 2 candles), checkpoint derived from
the persisted CSV.** It covers B's delay tolerance, automatically spans any missed slots in one bounded
request (not a catch-up burst), and cannot drift from stored data (no separate state file).

## 5. Implementation

New `src/angel/incremental.py`:
- `persisted_checkpoint(path, date, token_column, token)` – newest persisted candle for the IST trading
  date (and futures contract). Unreadable/missing file → `None` → proven full-session request.
- `incremental_from_time(checkpoint, overlap)` – `checkpoint − overlap×5 min`, clamped to 09:15.
- `latest_completed_candle_start(now)` / `checkpoint_is_current(...)` – IST-normalised; capped at 15:25.

`HistoricalDataFetcher.fetch(..., from_time=None)`: optional single-day start time (09:15 ≤ t < 15:30);
`todate` stays 15:30 (the proven form).

Index (`ProspectiveIndexCandleCollector`): plan → skip request if checkpoint is current, else fetch from
`from_time`. Missing intervals are now judged against the **persisted** day (not just the partial
response). Result adds `request_mode` (`full_session` | `incremental` | `skipped_checkpoint_current`),
`request_from_time`, `checkpoint_timestamp`, `api_requests_made`.

Futures (`fetch_futures`, only when `prospective=True`, single-day, today): price and OI have separate
checkpoints. Price window starts at price checkpoint − overlap; OI window starts at
`min(price, OI checkpoint) − overlap`, so lagging OI is re-requested but a never-published OI does not
force full-day requests. Both current → no calls. Historical/backfill mode is unchanged (full windows).

Settings: `INCREMENTAL_COLLECTION` (default on; `0` = old behaviour) and `INCREMENTAL_OVERLAP_CANDLES`
(default 2).

Options and underlying LTP: **unchanged.** Snapshots must be complete CE/PE chains with matching
expiry/token sets; there is no "since" semantics, and the OI-change rule (consecutive complete
snapshots, same expiry and token set, 4–6 min) is untouched. A test asserts `snapshot_options` contains
no checkpoint logic.

## 6. Data-correctness properties (all test-covered)

- Availability: new rows get *their* retrieval time; overlap rows are not rewritten, so earlier
  availability is never replaced by a later one and later data is never given an earlier timestamp.
- A candle retrieved late (provider delay or missed slot) carries the late `data_available_at`, so the
  decision-time alignment still rejects it for earlier decisions.
- Completed-candle validation, OHLC checks, 5-minute alignment, session-date check, duplicate and
  conflict detection are unchanged (same `_validate_candles` / `_persist` / `_persist_rows`).
- Checkpoint advances only through a durable atomic CSV write; failure leaves file bytes identical.
- No candles are fabricated; gaps are reported (`missing_intervals`), never filled or backfilled as live.
- New trading day → no same-date rows → full-session request (the single remaining full request/day).
- Timestamps are normalised to Asia/Kolkata for UTC-labelled responses and UTC clocks.

## 7. Request estimates per trading session (74 cycles, 236-contract chain)

| | Before | After |
|---|--------|-------|
| Broker calls/cycle | 9 | 9 (unchanged) |
| Historical-candle calls/day (index, futures, OI) | 222 | 222, minus calls skipped on restart/duplicate/same-slot re-runs (0 in a clean run) |
| Calls/day total | 666 | 666 |
| Candle rows downloaded/source/day | ≈2,775 | ≈300 (first cycle full day, then ~4 rows) → **≈89 % fewer rows** |
| Instrument-master network downloads | 0 (cache) | 0 |

Honest conclusion: **this change reduces payload, parsing and validation work, not the broker call
count.** The only call reductions are checkpoint-current skips. Real call-count levers, not implemented
because they change behaviour or need live proof:
1. Merge the underlying LTP into the first options `getMarketData` batch (−1 call/cycle, 74/day) —
   needs confirmation that mixed-exchange requests keep the 50-token limit and per-token feed times.
2. After a confirmed `provider_rate_limit` exhaustion, skip the remaining *historical* endpoints for that
   cycle (cooldown). On Dec 10 index and futures both failed back-to-back, each burning 4 attempts.
   Recommended next; needs a small scheduler/client change and tests.
3. Stop other clients sharing the key/IP; the throttle is process-local only and the `_ProcessLock`
   guards only this app.

## 8. Rate-limit protection review

- Throttle: one lock + ≥1 s start-to-start in `AngelClient.request`, global across index, futures, OI,
  underlying and options calls **within one process**. Minimum interval cannot be set below 1.0 s.
  Calls are issued sequentially by the scheduler; the lock does not serialize call duration (not needed).
- Retries: unchanged (3 default, cap 5). No increase — no evidence supports it. Backoff for confirmed
  rate-limit text stays 5/10/15 s (≤20 s).
- Not claimed: the throttle does not protect against other processes or applications on the same key/IP.

## 9. Tests

New `tests/test_incremental_collection.py` (24 tests): helper/checkpoint unit tests (IST/UTC, overlap,
open clamp, other-date/other-contract/corrupt/missing file, from_time validation); index: first
collection, incremental window, overlap keeps availability, skip when current + byte-identical file,
duplicates with feature disabled, delayed candle, missing interval, gap spanning missed slots in one
request, restart recovery, new trading day, failure keeps checkpoint/data, rate-limit bounded retries
(4 attempts) with safe diagnostic, UTC-labelled data, no historical-as-live; futures: incremental
price/OI windows, skip when current, lagging OI widens only OI window, overlap availability; options:
no incremental logic and completeness checks intact.

Updated `tests/test_pipeline.py::test_repeated_collection_is_idempotent_and_preserves_first_availability`
(second same-slot collection is now a skip: 0 saved, 0 overlaps, availability unchanged).

Full offline suite: `python -m unittest tests.test_incremental_collection tests.test_collection_failures
tests.test_continuous_scheduling tests.test_decision_alignment tests.test_pipeline` →
**Ran 173 tests, OK** (149 before + 24 new). `py_compile` of changed modules passed.

## 10. Files changed

- `src/angel/incremental.py` (new)
- `src/angel/historical_data.py` (`fetch(from_time=)`)
- `src/angel/index_data.py`
- `src/angel/derivatives_data.py` (`fetch_futures`, `_fetch_open_interest`)
- `config/settings.py` (two settings)
- `tests/test_incremental_collection.py` (new), `tests/test_pipeline.py` (one assertion)
- `README.md`, this report

## 11. Remaining risks

- Inclusive/exclusive `fromdate` and mid-session `fromdate` behaviour unverified live; design tolerates
  both, but first supervised run should confirm `request_from_time` and returned rows in
  `nifty_index_collection_quality.json`.
- Holes inside already-persisted data are reported but never re-requested (deliberate: avoids
  repeating a permanently failing full-day request).
- A provider correction to a stored candle raises the existing "conflicting candle" error and blocks that
  cycle's persistence for that source (pre-existing behaviour, now only reachable inside the overlap).
- `price_rows_saved`/`oi_rows_saved` in the futures report count rows submitted including overlaps
  (pre-existing); use `*_overlaps` to derive newly inserted rows.
- Dec 10 rate-limit root cause (external client vs. provider quota) is still unproven; restart the
  collector so it picks up the earlier retry fixes and this change.
- Nothing validated live.
