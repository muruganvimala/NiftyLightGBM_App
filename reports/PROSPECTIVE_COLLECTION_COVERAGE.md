# Prospective NIFTY Collection Coverage

**Audit date:** 2026-12-09  
**Data cutoff:** latest active raw records and derivative quality report are
from 2026-12-07.  
**Method:** offline source inspection and read-only analysis of raw collection
CSVs and quality reports. No broker requests were made. `.env`, processed
datasets, model files, and the untouched test partition were not accessed.

## Result

**NOT READY for fully aligned prospective index/futures/options data.**

The derivatives collector records prospective futures and options
availability, and its saved futures price/OI keys match exactly. However, the
project does not prospectively collect NIFTY index candles: its index command
uses the historical candle endpoint and saves only OHLCV, with no
per-observation `data_available_at`. The index archive ends on Dec 4 while
derivatives observations are present on Dec 7, so the active files contain no
same-session index/derivatives samples.

The derivatives scheduler also does not record missed scheduled slots. Its
loop computes the next future slot from the current time after each collection;
if a collection runs past one or more slots, those slots are skipped without a
missed-cycle count or quality-report entry. Observed options snapshot gaps
confirm irregular coverage, but do not alone establish that the scheduler
caused the gaps.

## Architecture inspected

- [main.py](../main.py): `fetch` is a historical download command. It defaults
  its end date to yesterday; no index collection scheduler or live index
  polling command is registered.
- [historical_data.py](../src/angel/historical_data.py):
  `HistoricalDataFetcher.fetch()` calls `getCandleData` with
  `FIVE_MINUTE`, bounded date windows, and returns timestamp/OHLCV. The index
  save path persists those six fields and does not add a per-row retrieval or
  availability timestamp. The quality report has aggregate
  `data_freshness`, which is not a substitute for per-candle availability.
- [derivatives_scheduler.py](../src/angel/derivatives_scheduler.py):
  the market-hours cycle fetches same-day futures with `prospective=True`,
  then captures an options snapshot. Each cycle writes `cycle_at` and
  source statuses, but not its planned due time or missed-slot information.
  `run_forever()` asks `next_collection_time()` again after collection, so
  elapsed slots are not replayed or reported.
- [derivatives_data.py](../src/angel/derivatives_data.py):
  futures/OI records use one resolved contract and are persisted on
  `(timestamp, contract_token)`. Completed candles/OI are filtered and their
  actual retrieval timestamps are retained as availability. Option capture
  resolves the expected CE/PE contracts, rejects missing/duplicate quote
  tokens and incomplete chains, validates timestamps, and sets
  `data_available_at` to capture completion before persistence.
- [derivatives_features.py](../src/features/derivatives_features.py):
  feature alignment uses the index candle decision time (`timestamp + 5
  minutes`), availability-time as-of joins, and the later of futures-price and
  OI availability. The current causal age checks do not create missing index
  availability history.
- [nifty_historical_quality.json](./nifty_historical_quality.json) and
  [nifty_derivatives_data_quality.json](./nifty_derivatives_data_quality.json):
  used as aggregate collection metadata. The derivative report's embedded
  `source_quality_audit` is explicitly an older point-in-time audit; active
  CSV counts below were recomputed from the raw files.

## Record coverage by trading date

Index counts are from the active index candle CSV. Futures and OI counts are
from the active derivative CSVs. Options counts are snapshots whose capture
completion date matches the listed date.

| Trading date | Index candles | Futures candles | Futures OI rows | Options snapshots |
|---|---:|---:|---:|---:|
| 2026-12-01 | 73 | 77 | 77 | 0 |
| 2026-12-02 | 73 | 77 | 77 | 0 |
| 2026-12-03 | 73 | 77 | 77 | 0 |
| 2026-12-04 | 73 | 76 | 76 | 0 |
| 2026-12-07 | 0 | 71 | 71 | 4 |

The index file contains **36,769** candles over 494 recorded trading dates,
from 2024-12-09 through 2026-12-04. It has no `data_available_at` column.
The derivative files contain 378 futures price rows and 378 OI rows for
`NIFTY29DEC26FUT` (token `58875`), expiry 2026-12-29.

### Index gaps

The final four index sessions, Dec 1–4, each contain 73 records rather than
the 75 five-minute starts from 09:15 through 15:25. The missing timestamps are
**15:15 and 15:20 on each of those dates**. There are no index rows for
Dec 7. These are observed-record gaps; no missing candles were synthesized.

The active derivative price and OI files have no duplicate
`(timestamp, contract_token)` keys and no internal five-minute gaps within
each recorded session. Three older futures sessions (Dec 1–3) each contain
one 15:35 row outside regular market hours; filter those rows before feature
use.

## Futures and OI key/timestamp checks

| Check | Result |
|---|---:|
| Futures price rows / OI rows | 378 / 378 |
| Exact `(timestamp, contract_token)` key matches | 378 |
| Price-only keys / OI-only keys | 0 / 0 |
| Duplicate keys | 0 |
| Missing price/OI `data_available_at` | 0 / 0 |
| Availability before candle completion | 0 / 0 |
| Availability before recorded retrieval (OI) | 0 |

For Dec 1–4, all stored futures price rows were retrieved on Dec 7 at
13:18:17.321528 IST and all OI rows at 13:18:18.793278 IST. Their market
timestamps are historical; their availability is not backdated and they
cannot support decisions made on those earlier dates.

The Dec 7 futures rows contain five distinct availability timestamps across
the collection cycles. Their recorded range is 14:24:33.697633–15:10:13.768018
IST; OI availability ranges 14:24:35.433737–15:10:15.708639 IST. The latest
market candle is 15:05 and completed before its retrieval. This is
prospective collection of the current day's completed bars, but earlier
candles in each fetched historical batch only became available at that
batch's recorded retrieval time.

The derivative code joins OI to futures by both timestamp and contract token
with one-to-one validation in the alignment/audit path. Causal feature
availability is the later of the price and OI availability. The active files
confirm exact key coverage; they do not supply a matching Dec 7 index session.

## Options snapshot coverage

All four saved snapshots have 268 unique tokens and 134 CE / 134 PE records,
matching their saved expected contract count. No duplicate token rows were
found.

| Snapshot ID | Capture completion (IST) | Rows / expected | CE / PE | Contract set | Required alignment metadata |
|---|---|---:|---:|---|---|
| `5bac7306-6d25-421b-a93e-5c24c28622e0` | 2026-12-07 13:18:47.308045 | 268 / 268 | 134 / 134 | Complete by count and unique tokens | **Incomplete:** underlying price/feed/retrieval timestamps absent on all rows |
| `9b78bc5b-b159-4bc0-b267-00d1b6686453` | 2026-12-07 14:59:07.965547 | 268 / 268 | 134 / 134 | Complete | Present |
| `cc9a7ed1-f2e8-432b-8ec5-57df021fd6a6` | 2026-12-07 15:05:29.874729 | 268 / 268 | 134 / 134 | Complete | Present |
| `8bcdb532-9de1-49ef-9eaa-8e1559e1a95d` | 2026-12-07 15:10:35.657128 | 268 / 268 | 134 / 134 | Complete | Present |

Thus **4/4 are contract-complete**, but only **3/4 have the underlying
timestamps required for current feature alignment**. For all snapshots,
`data_available_at` equals capture completion on every row; no availability
timestamp precedes completion. The three metadata-complete snapshots have
underlying values and option-feed/retrieval timestamps. The first snapshot
cannot enter the current aligned options feature path; its missing metadata
must not be reconstructed from a later snapshot.

### Options OI intervals and missing observation periods

Intervals are computed between successive `data_available_at`/capture
completion times for the same expiry:

| From | To | Elapsed minutes | Five-minute feature interval |
|---|---|---:|---|
| 13:18:47.308045 | 14:59:07.965547 | 100.344292 | No |
| 14:59:07.965547 | 15:05:29.874729 | 6.365153 | No; exceeds the 6-minute upper tolerance |
| 15:05:29.874729 | 15:10:35.657128 | 5.096373 | Yes |

These are observed completion-time gaps, not proof that the scheduler was
running or that a specific invocation was missed. Under a nominal five-minute
cadence, the 100-minute gap contains many absent observation slots; the
6.365-minute interval also exceeds the feature builder's 4–6-minute OI
interval tolerance. Neither gap should be converted into a five-minute OI
change. The 100-minute stored OI delta remains an interval-specific raw delta.

## Timestamp alignment statistics

| Alignment check | Result |
|---|---:|
| Index decision rule | Index timestamp + 5 minutes |
| Raw index rows with per-record `data_available_at` | 0 / 36,769 |
| Futures price/OI matched keys | 378 / 378 |
| Exact futures starts equal to an index decision timestamp (market-time only) | 292 |
| Causally usable futures/index samples in active files | **0** |
| Causally usable options/index samples in active files | **0** |

The 292 market-time timestamp matches are not causal samples: the matching
Dec 1–4 derivative rows were retrieved on Dec 7, after those index decisions.
The Dec 7 derivatives records and options snapshots have no corresponding
Dec 7 index candles in the active index file. Additionally, index candles
have no per-row availability time, so their actual observation availability
cannot be aligned or audited from the CSV.

For options, snapshot completion is the availability time; alignment must use
that time and require it to be no later than the index decision. For futures,
the candle must be complete, price and matching OI must both be available by
the decision, and the feature timestamp must pass the market-age check. The
current code implements those checks, but missing index collection metadata
and overlapping dates prevent a nonzero causal alignment result.

## Scheduler verification

The scheduler has market-hours/holiday checks and a configurable interval
(default five minutes) plus collection delay (default ten seconds). A normal
cycle collects futures and then a full options snapshot. Quality metadata
records the current `cycle_at`, interval, and source statuses.

**Issue: missed cycles can be skipped without being reported.** `run_forever()`
calls `next_collection_time()` on each loop using the current clock. After a
slow collection, this selects the next due slot in the future; any due slots
that elapsed during collection are not replayed, counted, logged, or written
to the quality report. Replaying a backlog would not create valid historical
snapshots, but the scheduler should at least record the planned slot, actual
start/completion, and number of elapsed slots. The active quality report only
contains the latest cycle and cannot reconstruct a complete run history.

## Offline verification

Four existing mocked/offline tests passed:

- Scheduler market-slot, holiday, and read-only collection behavior.
- Recovery when one collection source fails.
- Historical candle parser timezone conversion and malformed-row rejection.
- Historical API request-window bounds and non-overlap.

These tests did not make broker requests or start the continuous scheduler.
No project code, production model, processed dataset, or raw data was changed
for this report.

## Remaining blockers and next steps

1. Add a prospective NIFTY index collection path using the existing resolved
   index instrument and existing historical/market-data client patterns;
   persist per-candle retrieval/availability timestamps without backdating.
2. Record planned and actual scheduler cycle times and skipped-slot counts.
   Do not attempt to fabricate observations for elapsed slots.
3. Keep options collection running at the configured cadence and produce
   complete snapshots with underlying metadata. Retain the actual interval;
   do not use long-gap OI deltas as five-minute changes.
4. Re-run this coverage audit after index and derivatives coverage overlap
   prospectively. Require nonzero causal samples before using derivatives as
   aligned features.
5. Exclude out-of-session futures rows and the index missing intervals from
   downstream eligibility checks; do not fill them with synthetic candles.
