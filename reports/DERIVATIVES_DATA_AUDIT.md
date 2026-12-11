# NIFTY Derivatives Data Audit

**Audit time:** 2026-12-07 15:00 IST  
**Scope:** Read-only inspection of derivative CSVs and quality-report history.
No broker requests were made. Production candles, processed datasets, feature
schemas, models, and test partitions were not read or modified. `.env` was not
opened.

## Executive summary

The requested options snapshot is complete and internally timestamp-consistent:
268/268 contracts, 134 CE and 134 PE. Its option and underlying exchange-feed
timestamps are fresh at capture completion. The **87 stale timestamps are
last-trade timestamps**, not stale quote-feed observations: 48 CE and 39 PE.
They must not be used to reject otherwise fresh quotes.

The futures files contain 375 price rows and 375 OI rows for one contract,
including 68 rows for 2026-12-07. The latest collection accepted 68 price/OI
rows but overlapped 66 existing keys, so it added only two new keys to each
file: the 14:45 and 14:50 candles.

The data is suitable for **prospective, availability-aware feature
engineering**, subject to the blockers below. It is not suitable for a
historical derivatives backtest or model experiment: the historical futures
rows were retrieved after their market dates, the stored NIFTY index archive
ends on 2026-12-04, and the two options snapshots are approximately 100 minutes
apart. The stored OI delta is therefore not a five-minute change.

## Files inspected

### Derivatives CSVs

- [nifty_futures_5min.csv](../data/raw/futures/nifty_futures_5min.csv)
- Futures-price backups:
  `nifty_futures_5min.csv.backup-20261207-135401`,
  `...-142433`, `...-144725`, `...-145852` in `data/raw/futures/`.
- [nifty_futures_oi_5min.csv](../data/raw/futures/nifty_futures_oi_5min.csv)
- Futures-OI backups:
  `nifty_futures_oi_5min.csv.backup-20261207-135401`,
  `...-142435`, `...-144727`, `...-145854` in `data/raw/futures/`.
- [nifty_options_snapshots.csv](../data/raw/options/nifty_options_snapshots.csv)
- Options backups:
  `nifty_options_snapshots.csv.backup-20261207-133752`,
  `...-135401`, `...-145908` in `data/raw/options/`.

### Quality and supporting reports

- [nifty_derivatives_data_quality.json](./nifty_derivatives_data_quality.json)
- All eight timestamped `nifty_derivatives_data_quality.json.backup-*` files:
  `135401`, `135908`, `142435`, `142449`, `144727`, `144741`, `145854`,
  and `145908`.
- [nifty_historical_quality.json](./nifty_historical_quality.json)
- [NIFTY_DERIVATIVES_DATA_SOURCE_FEASIBILITY.md](./NIFTY_DERIVATIVES_DATA_SOURCE_FEASIBILITY.md)
- [NIFTY_DERIVATIVES_EXPERIMENTS.md](./NIFTY_DERIVATIVES_EXPERIMENTS.md)
- Inspected the OI-delta implementation in
  [derivatives_data.py](../src/angel/derivatives_data.py) and causal alignment
  logic in [derivatives_features.py](../src/features/derivatives_features.py).

Backups represent prior states and some predate availability/underlying
metadata migrations. The active CSVs are the current record; older backup
schemas were not treated as if they contained fields they lack.

## Latest options snapshot

Snapshot ID `9b78bc5b-b159-4bc0-b267-00d1b6686453`, expiry **2026-12-08**:

| Check | Result |
|---|---:|
| Expected / saved contracts | 268 / 268 |
| CE / PE | 134 / 134 |
| Duplicate snapshot/token rows | 0 |
| Missing strike/type pairs | 0 |
| Missing/non-numeric required numeric values | 0 |
| Negative OI, volume, price, or strike | 0 |
| Zero-volume contracts | 34 |
| Missing feed, trade, retrieval, capture, or availability timestamps | 0 |
| Availability before capture, retrieval, or a source timestamp | 0 |
| Future-dated feed/trade timestamps | 0 |

The 34 zero-volume records are valid observations, not missing values.

### Timestamp chronology and freshness

All times below are Asia/Kolkata unless identified as UTC.

| Field | Observed values / result |
|---|---|
| Capture started | 14:58:55.076637 |
| Capture completed and `data_available_at` | 14:59:07.965547 |
| Option feed time range | 14:58:25–14:59:07 |
| Option-feed age at capture | 0.965547–42.965547 seconds; 0 stale |
| Underlying feed / retrieval | 14:58:57 / 14:58:57.447699 |
| Underlying-feed age | 0.447699 seconds at retrieval; 10.965547 seconds at capture |
| Option quote retrieval range | 14:58:59.056834–14:59:07.947748 |
| Retrievals after capture | 0 |
| Freshness threshold | 300 seconds (5 minutes) |

`data_available_at` is the completed capture time for every row. It is later
than the market timestamps and all recorded retrieval times. Timestamps are
normalized to UTC for age comparisons; naive quote timestamps are interpreted
as Asia/Kolkata. The latest report also records zero timestamp-parse errors.

### Stale trade times are separate from feed freshness

At capture, **87/268** `source_trade_timestamp` values were older than 300
seconds:

| Type | Stale trade timestamps | Stale feed timestamps |
|---|---:|---:|
| CE | 48 | 0 |
| PE | 39 | 0 |
| Total | 87 | 0 |

The stale trade ages ranged from **338.965547 seconds** to
**519,243.965547 seconds** (6 days, 14 minutes, 3.965547 seconds). The
corresponding option feed timestamps were all fresh; the underlying feed was
also fresh. An old `exchTradeTime` means the contract's last trade was earlier;
it does not mean the quote feed was stale. The current report's
`stale_trade_only_observation_count` is 87 and `stale_quote_observation_count`
is 0, consistent with the CSV.

The earlier 2026-12-08 snapshot
(`5bac7306-6d25-421b-a93e-5c24c28622e0`) also contains 117 trade times older
than five minutes (60 CE, 57 PE), while its feed times were fresh at capture.
One PE trade timestamp is the Unix epoch (`1970-01-01T05:30:00+05:30`), a
placeholder-like value that should not be interpreted as a real trade time.
That older snapshot has no underlying price or underlying feed/retrieval
timestamps and no OI-change interval; it is not eligible for the current
options feature-alignment path.

## Futures candles and OI

| Check | Price file | OI file |
|---|---:|---:|
| Active-file rows | 375 | 375 |
| Rows for 2026-12-07 | 68 | 68 |
| Duplicate `(contract_token, timestamp)` keys | 0 | 0 |
| Invalid/missing timestamps | 0 | 0 |
| Missing required OHLCV / OI values | 0 | 0 |
| Invalid OHLC relationships / negative volume or OI | 0 | 0 |
| Zero volume | 0 | N/A |
| Availability before retrieval or candle completion | 0 | 0 |
| Price/OI key mismatches | 0 | 0 |

All rows use **NIFTY29DEC26FUT**, token `58875`, expiry **2026-12-29**.
Price and OI keys match exactly. The latest session runs from 09:15 through
14:50 with no missing five-minute intervals. The 14:55 candle was incomplete
at collection time and was rejected. Three historical rows have 15:35
timestamps (one each on Dec 1–3), outside the regular session; exclude them
from feature construction.

The prior stored sessions contain 307 rows for Dec 1–4. Those historical bars
were retrieved on Dec 7, after their market timestamps, so their later
`data_available_at` must not be backdated to use them at their original
decision times. Current-session bars are prospective; their availability is
their actual retrieval time, after candle completion.

The quality report's 68 “saved” price and OI rows include 66 overlaps with
existing records. Comparing the active file with its immediately preceding
backup confirms that only the 14:45 and 14:50 keys were new in this cycle.

## OI-change interval analysis

`_add_previous_snapshot_oi_changes` selects the latest prior **complete**
snapshot for the same expiry, requiring the same token set and valid
availability metadata. It subtracts prior OI by token and stores the elapsed
time between the snapshots.

For the requested snapshot, the prior full snapshot was captured at
13:18:47.308045 and the current snapshot at 14:59:07.965547. The recorded
interval is **100.3442917 minutes**, not five minutes. Independent CSV
comparison found all 268 recorded deltas equal to current OI minus prior OI
(zero mismatches): 44 positive, 155 negative, 69 zero.

These are valid changes over a common approximately 100-minute interval, but
they are **not comparable to five-minute OI changes** without interval-aware
normalization or filtering. The existing feature builder independently
computes OI differences from snapshot availability times and accepts only
gaps of 4–6 minutes. It therefore leaves the OI-change feature unavailable for
this 100-minute gap; it does not turn the stored delta into a five-minute
change. Continue to retain the interval and do not use this delta as a
five-minute feature.

## Causal alignment with NIFTY candles

The feature code uses the index candle decision time (`timestamp + 5 minutes`)
and backward/as-of joins. Options are keyed to `data_available_at`; the
snapshot must be complete, available by decision time, and fresh. Futures
features likewise require availability after candle completion and use an
as-of join with a five-minute availability tolerance. The separate futures
OI file must be joined on contract and timestamp, with its own availability
carried as `oi_data_available_at`; feature availability must be the later of
price and OI availability.

For a **hypothetical 15:00 decision**, the 14:50 futures candle (completed at
14:55 and available at 14:58:52.933082) and the option snapshot (available at
14:59:07.965547) are both available before that decision. This establishes
their availability ordering, not a verified index-candle join: the stored
NIFTY index history ends on Dec 4, while these prospective records are from
Dec 7. No live NIFTY candles were requested, and no test partition was
accessed. Thus the current persisted index/derivatives overlap is **zero**.

At the time of this data audit, `build_futures_features` did not independently
test the futures candle's market age at the index decision time. This code
risk is addressed in the **2026-12-09 code-review follow-up** below. The
options aligner checks option-feed age at decision time; continue to keep the
separate underlying timestamp and its freshness in the eligibility checks.

## Expiry, rollover, and coverage

All futures records are for one **Dec 29, 2026** contract and all option
snapshots are for **Dec 8, 2026**. No futures rollover occurred in this
collection. The data are not a continuous futures series. When the contract
changes, segment features by token/expiry and apply an explicit, documented
roll policy; do not concatenate expiries as if their prices were continuous.

The prior experiment report records the purged development index range ending
Aug 6, 2026 and the raw NIFTY archive ending Dec 4. Therefore none of the new
Dec 7 observations overlap the existing development partition. The embedded
`source_quality_audit` in the current derivative quality JSON is also an
older point-in-time audit (307 futures rows and one options snapshot, with no
audit timestamp); it is not a fresh audit of these active files. The top-level
latest-cycle and options-snapshot sections do reflect the Dec 7 14:59
collection.

## Suitability and next steps

**Conditionally suitable for prospective feature engineering**, not for
historical backtesting or training:

1. Keep the current fresh option-feed and underlying timestamps and the
   capture-completion `data_available_at`; never use a row before that time.
2. Continue five-minute collection long enough to establish regular,
   interval-consistent options snapshots. Preserve `oi_change_interval_minutes`
   and exclude or normalize deltas whose interval differs from the intended
   feature horizon.
3. Join futures price and OI by contract/timestamp and use the later
   availability time. The 2026-12-09 follow-up adds and tests an independent
   futures candle market-age gate.
4. Collect matching NIFTY index candles prospectively before evaluating
   alignment. Do not backfill options snapshots or claim historical coverage.
5. Filter the three 15:35 futures records and retain an explicit expiry/roll
   policy before any cross-contract features.
6. Refresh the derivative source-quality audit after collection; distinguish
   current files from the carried-forward point-in-time audit.

## Offline verification

Six relevant offline tests passed:

- Options snapshots align only at/after candle decision time.
- Stale/future/incomplete options snapshots are rejected.
- Futures features align causally.
- Futures are unavailable before their recorded availability.
- Futures availability cannot precede candle completion.
- OI change uses a prior complete snapshot.

No model was trained, no broker request was made, and no production or test
data was modified.

## Code-review follow-up — 2026-12-09

The futures aligner now separately requires the source candle completion time
to be no later than the index decision time and no more than the configured
maximum staleness behind it. This prevents a recent retrieval timestamp from
making an old market candle appear fresh. The index decision remains the
left-labeled index candle timestamp plus five minutes. Futures features wait
until the later of price and matching OI availability, and cumulative
availability is carried across the prior observations used by the feature
calculations.

Options alignment now rejects snapshots without an explicit expected
contract count or with an incomplete contract set. OI changes in aligned
features are derived only from consecutive complete snapshots with the same
expiry and token set and a 4–6 minute availability interval. Longer raw
collection deltas retain their actual interval but are not emitted as
five-minute option OI features.

The follow-up's targeted offline suite ran **43 tests successfully**. No live
data, model, or production dataset was accessed or changed.
