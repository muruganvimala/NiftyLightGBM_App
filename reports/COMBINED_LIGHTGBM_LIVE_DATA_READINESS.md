# Combined LightGBM Live-Data Readiness Audit

**Audit time:** 2026-12-10 ~11:45 IST. Read-only: no authentication, broker calls,
collector/scheduler runs, training, `.env` access, or modification of models/datasets.
Audit scripts were kept outside the repository (session files). The untouched test
partition was not read or evaluated; the processed dataset was only checked for header and
the existing quality report.

## Readiness status: **NOT READY**

The prospective data cannot yet produce a single causally valid combined training row.
Two blockers: (1) **no prospective index candle file exists** (the only index attempt
failed), and (2) the **availability rule in the current alignment makes strictly
decision-time-available derivatives impossible** even with perfect collection (see §4).
Sample volume is also far too small (≈1 live trading day of near-complete data).

## 1. Data inventory (discovered, not assumed)

| Source | File | Schema highlights |
|---|---|---|
| Historical index (production) | `data/raw/nifty_5min.csv` | timestamp, OHLCV; **no availability columns** |
| Prospective index | `data/raw/index/nifty_5min_prospective.csv` (expected path) | **does not exist** (`data/raw/index/` absent) |
| Index collection status | `reports/nifty_index_collection_quality.json` | latest: `failed` at `fetch_index_candles` (2026-12-10 09:34:30) |
| Futures candles | `data/raw/futures/nifty_futures_5min.csv` | OHLCV, contract_token/symbol, expiry, retrieved_at, data_available_at |
| Futures OI | `data/raw/futures/nifty_futures_oi_5min.csv` | open_interest, contract_*, retrieved_at, data_available_at |
| Options snapshots | `data/raw/options/nifty_options_snapshots.csv` | per-contract rows, snapshot_id, source/trade/retrieved/capture/data_available_at, underlying_*, OI, change_in_open_interest, oi_change_interval_minutes |
| Existing ML dataset | `data/processed/nifty_ml_dataset.csv` | 75 features + `target` (+timestamp); 12,055 usable samples |
| Model | `models/nifty_lightgbm.joblib`, `nifty_feature_schema.json` (75 features) | unchanged |
| Code | `src/features/derivatives_features.py` (`build_futures_features`, `align_options_features`), `src/labeling/target_generator.py`, `src/training/train.py::chronological_split` (70/15/15, purge 1 row at boundaries) | |

## 2. Actual record counts and coverage

| Source | Rows | Trading dates | First → last timestamp |
|---|---|---|---|
| Historical index | 36,769 | 494 | 2024-12-09 09:15 → **2026-12-04 15:25** |
| Prospective index | **0** | 0 | — |
| Futures candles | 381 | 6 (12-01, 02, 03, 04, 07, 10) | 2026-12-01 09:15 → 2026-12-10 09:25 |
| Futures OI | 381 | 6 | same keys as candles (verified identical token+timestamp sets) |
| Options | 1,308 rows / 5 snapshots | 2 (12-07, 12-10) | 12-07 13:18 → 12-10 09:34 |

Futures/OI per day (rows / expected 75 regular candles):
12-01 77, 12-02 77, 12-03 77, 12-04 76, 12-07 71, 12-10 3.

- Rows beyond 15:25 (15:30/15:35) on 12-01…12-04 are post-session candles returned by the
  API; not in the historical index and must be excluded from regular-session training.
- 12-07 lacks 15:10–15:25 (collection stopped at 15:10, candles not yet formed — not a gap).
- 12-10 has only 09:15–09:25 so far (single batch retrieved 09:34:36); later cycles were not
  persisted in these files at audit time.
- **Futures contract:** one contract, `NIFTY29DEC26FUT` (token 58875, expiry 2026-12-29); no
  rollover in the data. Expiry 12-29 is ~13 trading days away.
- **Quality:** 0 duplicate timestamps, 0 out-of-order, 0 nulls, 0 invalid OHLC, 0 zero volumes,
  0 negative/zero OI, no `data_available_at` earlier than candle completion.
- **Options:** two expiries (12-08: 4 snapshots × 268 contracts, 134 CE + 134 PE; 12-15: 1 snapshot × 236
  contracts, 118 CE + 118 PE). 0 duplicate tokens, all snapshots complete vs `expected_contract_count`,
  0 negative OI. Strike range 22,050–28,700.
  Snapshot gaps (minutes): 100.3, 6.4, 5.1, and 3,984.3 (overnight/weekend).
  First snapshot has null underlying price/timestamp/retrieval (268 rows) and no OI change.
  3 stored trade timestamps are the 1970 epoch sentinel (pre-fix rows; the parser fix applies to new collection only, history was not rewritten).
- **Futures/OI observation batches (retrieval):** futures 7 batches, OI 7 batches (12-07 ×6, 12-10 ×1). Historical
  candles 12-01…12-04 were all retrieved on 12-07 13:18 (retroactive).

## 3. Causal alignment (using recorded `data_available_at`)

Decision time for candle *t* = `t + 5min`. A record is usable only if
`data_available_at ≤ decision_time` (the rule in `derivatives_features.py`).

| Check | Result |
|---|---|
| Index candle available at decision | **0** prospective candles exist; historical index has no availability column, so availability cannot be proven |
| Futures price available by decision | **0 / 381** |
| Futures OI available by decision | **0 / 381** |
| 12-01…12-04 futures lag past decision | 4,183 – 8,878 minutes (retrieved 12-07; retroactive, must be excluded) |
| 12-07 lag past decision | 0.23 – 304.6 minutes |
| 12-10 lag past decision | 4.6 – 14.6 minutes |
| Real `build_futures_features` on the 292 historical index rows for 12-01…12-04 | 0 non-null futures features, 0 OI features |
| Options snapshots valid at some decision (synthetic 5-minute grid; counts only) | 3 decision times: 12-07 14:55, 12-07 15:05, 12-10 09:30; only PCR/OI-total features valid, OI-change features NaN for all |

Option snapshot reasons: 12-07 13:18 snapshot lacks underlying data; the 100.3-min snapshot cannot supply a
5-minute OI change; the 6.4-min interval exceeds the configured tolerance (≈6 min); the 15:10:35 snapshot's
oldest feed time (15:07:19) is stale at the next boundary (>5 min); 12-10 snapshot is the first of its
expiry (no previous snapshot, no OI change).

### Design finding (affects all future data)

A candle always becomes available *after* `t+5min` (collector runs at slot + delay seconds), but
`merge_asof(..., direction="backward")` requires `available_at ≤ t+5min`. Therefore **no live-collected
record can ever satisfy the current rule**, even with perfect collection; only retroactive data with a decision time
set later would pass. The prediction decision time must be redefined as
`max(index candle completion, latest required data_available_at)` (or `candle end + fixed latency budget`)
for both training rows and live inference. Labels must then use the next candle relative to that same definition.

## 4. Feature readiness

| Feature group | Status |
|---|---|
| Futures return, range, volume-relative, VWAP distance | Computable from stored candles (381 rows), but not causally available at decision time yet |
| Futures premium/discount vs spot | **Not implemented** in `build_futures_features`; would need spot close and a time-to-expiry/basis definition; spot unavailable for 12-07/12-10 |
| Futures OI change %, price/OI combinations | Implemented; valid only when OI and price availability ≤ decision; 0 rows at present |
| Option PCR, CE/PE OI totals, top-3 concentration, OI walls, wall distance | Implemented; valid for 3 grid decision times only, no index rows to join |
| Option CE/PE OI change | Not usable: required previous-complete snapshot within ~4–6 min and same token set; none |
| Strike-wise OI concentration across ATM bands, IV/Greeks | Not implemented / not collected; do not fabricate |

## 5. Usable training samples

| Quantity | Count |
|---|---|
| Total prospective index prediction timestamps | **0** |
| Historical index timestamps on futures dates (12-01…12-04, proxy only) | 292 |
| Fully aligned (index + futures + OI + options) | **0** |
| Index + futures + OI | **0** |
| Index + futures only | **0** |
| Lost to stale/late (retroactive) futures availability | 381 (all) |
| Lost to missing index candles (12-07, 12-10) | 74 candle slots |
| Lost to session boundary/missing candles | 12-07 15:10–15:25 not yet collected; 12-10 09:30–15:25 not collected; 7 post-session rows excluded; last candle of each day has no same-session label |
| Labelable samples with required features | **0** |

Target rules (existing `TargetGenerator`): label = next close vs current close, threshold 0.0002,
only when the next timestamp is exactly +5 min (blocks cross-session/missing-interval labels).
Even if index data existed for the current rows, the final candle of each contiguous block would be unlabeled.

## 6. Comparison with the existing model

- **Existing 75 features:** price action, candle, EMA/RSI/ROC/MACD/ATR/Bollinger/ADX, time, rolling
  support/resistance, market-structure flags (see `models/nifty_feature_schema.json`).
- **Potential futures (6 core + 2 OI-combo flags):** `futures_return_1`, `futures_range_pct`,
  `futures_volume_relative_20`, `futures_vwap_distance_pct`, `futures_oi_change(_pct)`,
  `futures_price_up_oi_up`, `futures_price_down_oi_up`.
- **Potential options (13):** call/put OI total, PCR, call/put OI change, OI wall strikes, top-3 shares,
  underlying price, wall distances, underlying basis.
- **Overlap:** historical dataset ends 2026-12-04; futures overlap 12-01…12-04 (4 days) but with
  non-causal availability; live period (12-07, 12-10) has no index data. There is no
  causally valid overlap now.
- **Fair comparison:** not possible. A fair test requires the same target definition and the same evaluation
  period, with the production 75-feature model scored on the new combined dataset’s timestamps. This needs
  weeks of prospective data (suggest ≥ 20 full trading days, ≈1,500 samples before splits, with
  ≥ 60 trading days preferable) and an untouched, pre-registered test partition.

## 7. Data quality issues

1. No prospective index file; index collection failed on 12-10 (diagnostics now improved but cause unproven).
2. Decision-time/availability definition cannot admit real-time data (see §3).
3. 12-01…12-04 futures/OI retroactively retrieved: unusable for causal training.
4. 12-07 and 12-10 have no matching index candles at all.
5. First options snapshot lacks underlying fields; OI interval 100.3 min and 6.4 min are outside the 5-minute tolerance.
6. Epoch trade timestamps (3) remain in stored history.
7. Post-session futures rows 15:30/15:35 and uneven retrieval batches.
8. Options snapshots cover 4 timestamps over 2 days; futures/OI cover only 3 candles on 12-10.
9. Futures: one contract only, no rollover observed; options expiries change (12-08 → 12-15), so OI-change comparisons must be expiry-matched.

## 8. Offline tests

`python -m unittest tests.test_pipeline` (with `PYTHON_DOTENV_DISABLED=1`): **98 tests, OK**. They use fakes
and synthetic fixtures; no network, training, or collector/scheduler runs.

## 9. Exact next implementation steps

1. Fix index collection: rerun only the offline-tested index collector in a supervised market session and
   confirm `data/raw/index/nifty_5min_prospective.csv` is created with `retrieved_at`/`data_available_at`.
2. Define one decision-time rule: `decision_time = max(candle_end, required data_available_at)` or candle end plus a
   fixed latency budget (e.g. 60 s); apply it in `build_futures_features`, `align_options_features`, training and prediction; add tests.
3. Run the existing scheduler for complete sessions (every slot persisted for index, futures, OI, options); review missed-slot
   reports daily.
4. Mark pre-12-07 and any retroactively fetched rows as `historical_unavailable`; never backfill availability.
5. Build a combined dataset builder that joins on token+timestamp, exclusion flags (stale, missing, post-session), and labels only
   next-5-minute candles within a session; save it to a **new** file (not `nifty_ml_dataset.csv`).
6. Add futures premium/discount and ATM-band option OI features after the availability rule is fixed; align OI-change tolerance
   to the actual snapshot cadence.
7. After sufficient days (≥ 20 trading days minimum), create a fixed chronological split, evaluate the production 75-feature model and
   the combined model on identical timestamps/targets, and touch the final test partition only once.
