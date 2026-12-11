# Derivatives Feature Engineering Design

**Status:** investigation and design only. Nothing was implemented, trained or re-evaluated.
**Method:** read-only inspection of the CSVs, the existing feature code and the existing reports, plus in-memory analysis. No broker requests, scheduler runs, `.env` access, model/dataset writes or test-partition access. Data state is as of the files on disk at about 12:40 IST on 2026-12-10.

## Headline findings

1. **There are zero causally usable derivatives samples today.** The existing `build_decision_table` run on the real files gives `usable_index = usable_futures = usable_futures_oi = usable_full = 0`. Cause: all Dec 10 index/futures/OI rows were retrieved in batches (35 of 36 index candles `index_stale`, 36 of 36 futures `futures_stale`, 36 of 36 OI `oi_stale`), and no options snapshot is near a live index candle (36 of 36 `options_missing`).
2. **Dataset A, B and C cannot be compared on a common sample today.** The production dataset ends 2026-12-04 and has no `data_available_at`. The only live-causal index file begins 2026-12-10. The two never overlap.
3. **A real bug blocks the new pipeline:** `data/raw/index/nifty_5min_prospective.csv` mixes timestamp formats in `retrieved_at` and `data_available_at` (32 rows `2026-12-10 11:58:00.964306+05:30`, 4 rows `2026-12-10T12:15:12.600482+05:30`). With pandas 3.1.2, `build_decision_table` raises `Index data_available_at contains invalid timestamps` on this file. The likely cause (a hypothesis, not traced) is that old rows were written by pandas and new rows by `isoformat()`. A normalising loader or writer fix is required before any feature work.
4. Of the candidate features, about half already exist in `src/features/derivatives_features.py`. The real gaps are futures-versus-index basis, multi-bar futures momentum and volatility, futures volume change, and normalised options OI changes.

## 1. Actual input schemas

| Source | File | Rows | Columns |
|---|---|---|---|
| Index, historical | `data/raw/nifty_5min.csv` | 36,769 (2024-12-09 to 2026-12-04, 494 days) | `timestamp, open, high, low, close, volume`. **No availability fields. `volume` is 0 in every row.** |
| Index, prospective | `data/raw/index/nifty_5min_prospective.csv` | 36 (Dec 10, 09:15–12:10) | historical columns plus `retrieved_at, data_available_at` |
| Futures candles | `data/raw/futures/nifty_futures_5min.csv` | 415 | `timestamp, open, high, low, close, volume, contract_token, contract_symbol, expiry, retrieved_at, data_available_at` |
| Futures OI | `data/raw/futures/nifty_futures_oi_5min.csv` | 415 | `timestamp, open_interest, contract_token, contract_symbol, expiry, retrieved_at, data_available_at` |
| Options snapshots | `data/raw/options/nifty_options_snapshots.csv` | 1,780 rows, 7 snapshots | `snapshot_id, symbol_token, symbol, expiry, strike, option_type, expected_contract_count, source_timestamp, source_trade_timestamp, retrieved_at, open_interest, trade_volume, last_price, capture_completed_at, data_available_at, underlying_price, underlying_source_timestamp, underlying_retrieved_at, change_in_open_interest, oi_change_interval_minutes` |

Other inputs: `models/nifty_feature_schema.json` (75 features, no volume/OI features), `models/nifty_feature_importance.csv` (top by gain: `atr_pct`, `atr_14`, `minute_of_day`, `previous_candle_return`, `lower_wick`), `reports/nifty_derivatives_data_quality.json` and `reports/PROSPECTIVE_COLLECTION_COVERAGE.md`. Existing code: `feature_builder.py` (the 75 production features), `derivatives_features.py` (`build_futures_features`, `align_options_features`) and `decision_alignment.py` (`build_decision_table`, `DecisionTimePolicy`).

The production features use no index volume. This is consistent with the all-zero index volume, so futures volume is the only volume signal available.

## 2. Data quality (measured)

**Index, historical.** 36,769 rows, all with volume 0. No availability metadata, so no row can pass the live decision policy. It remains usable only for the existing model.

**Index, prospective.** 36 unique candles, no duplicates. Two retrieval batches: 32 candles at 11:58:00.96 (all retrospective) and 4 candles at 12:15:12.60 (about 12 s after the 12:10 candle end, which is acceptable under the 120 s limit). Only the 12:10 candle is live-timely, and it has no next candle yet, so it has no target.

**Futures and OI (token 58875, `NIFTY29DEC26FUT`, expiry 2026-12-29).** One contract, no duplicates, no zero volume, no zero or NaN OI. Price and OI keys match exactly (415 each). Availability lag after candle end:

| Date | Candles | Retrieval batches | Min lag | Median lag |
|---|---|---|---|---|
| Dec 1–3 | 77 each | 1 | about 3–6 days | about 4–6 days |
| Dec 4 | 76 | 1 | about 2.9 days | about 3 days |
| Dec 7 | 71 | 5 | 13.8 s | 2 h 9 m |
| Dec 10 | 37 | 3 | 52.6 s | 53 m |

Almost every futures/OI row was retrieved retrospectively. A handful of rows (a few per batch, nearest the batch retrieval time) fall within the 120 s limit, but they are isolated and have no consecutive history around them.

Session-boundary issue: 7 futures candles start after 15:25 (`15:30` and `15:35` on Dec 1–3, `15:30` on Dec 4). These are outside the regular session and the decision policy would drop them as `outside_regular_session`. They must not feed rolling features.

**Index/futures price relationship (Dec 1–4, 292 matching timestamps).** Futures close minus index close, as a percentage of index close, averages 0.46%, 0.48%, 0.61% and 0.51% on the four days (within-day std about 0.05%, minimum 0.24%, maximum 0.72%). The basis is dominated by day-level carry. A raw level is non-stationary and mostly encodes the date; only its intraday deviation and change carry short-horizon information.

**Options snapshots (7 total).**

| Snapshot capture | Expiry | Contracts | Complete? | Interval to previous | Oldest source age |
|---|---|---|---|---|---|
| Dec 7 13:18:47 | 2026-12-08 | 268 | No (underlying price missing) | n/a | 126 s |
| Dec 7 14:59:08 | 2026-12-08 | 268 | Yes | 100.3 min | 43 s |
| Dec 7 15:05:30 | 2026-12-08 | 268 | Yes | 6.37 min | 27 s |
| Dec 7 15:10:36 | 2026-12-08 | 268 | Yes | 5.10 min | 197 s |
| Dec 10 09:34:51 | 2026-12-15 | 236 | Yes | first of day | 54 s |
| Dec 10 11:58:19 | 2026-12-15 | 236 | Yes | 143.5 min | 109 s |
| Dec 10 12:21:11 | 2026-12-15 | 236 | Yes | 22.9 min | 75 s |

- Exactly two distinct token sets exist, one per expiry. The set is the full listed chain for the expiry, not a spot-dependent window, so token-set mismatch occurs only at an expiry roll.
- **Only one pair qualifies for an OI change under the 4–6 minute rule: 15:05:30 to 15:10:36 on Dec 7 (5.10 min).** The 6.37 min pair is rejected (above 6). The stored `change_in_open_interest` column was written with intervals of 100, 143 and 23 minutes, so it must never be used as a 5-minute change. It is recomputed from consecutive complete snapshots.
- `source_trade_timestamp` is stale for 36.8% of rows (last trade more than 5 minutes before the feed time). That is illiquid strikes, not a stale feed. Freshness must use `source_timestamp` only, as the existing code does.
- `trade_volume` is 0 for 17.9% of rows, and its semantics (cumulative day volume versus interval volume) are unverified. It is unreliable for now (see section 3).
- Day PCR for expiry 2026-12-15 at the last snapshot: put OI 415.9M over call OI 504.4M, about 0.82.

**Collection quality reports.** `reports/nifty_derivatives_data_quality.json` and `reports/PROSPECTIVE_COLLECTION_COVERAGE.md` are earlier-state summaries (as of Dec 7 for the coverage report). Raw CSVs are the source of truth for this document.

## 3. Candidate feature definitions

Notation: `t` is the completed index candle at the decision. `F_t` is the futures candle with the same timestamp. Every rolling window uses only candles with timestamp at or before `t` in the same session. A window that would cross a session boundary or a missing 5-minute interval is NaN, not forward-filled, and not computed across a contract change.

### Futures

| Feature | Formula | Status |
|---|---|---|
| `futures_return_1` | `close_t / close_{t-1} − 1` | exists |
| `futures_return_3`, `futures_return_6` | same, 3 and 6 bars | **new** (momentum) |
| `futures_basis_pct` | `(F_close_t − index_close_t) / index_close_t` | **new, used only through the two features below** |
| `futures_basis_dev_pct` | `basis_t − mean(basis over prior bars of the session)`, minimum 6 prior bars | **new** (removes day carry) |
| `futures_basis_change_1` | `basis_t − basis_{t−1}` | **new** |
| `futures_volume_relative_20` | `volume_t / mean(volume_{t−20..t−1})`, minimum 5 | exists (this is the volume moving-average ratio) |
| `futures_volume_change_1` | `log(volume_t / volume_{t−1})`, NaN when either volume is 0 | **new** |
| `futures_oi_change`, `futures_oi_change_pct` | `OI_t − OI_{t−1}` and the same divided by `OI_{t−1}` | exists |
| `futures_price_up_oi_up`, `futures_price_down_oi_up` | sign relation of return and OI change | exists; the two flags are incomplete (the short-covering and long-unwinding quadrants are missing). Replace with one 4-state `futures_price_oi_regime` (or keep as is, to be decided) |
| `futures_volatility_12` | std of the last 12 one-bar futures returns | **new** |
| `futures_range_pct`, `futures_vwap_distance_pct` | exist | exists |

Rejected: raw `futures_basis_pct` level (carry/date proxy), raw OI level (contract-lifecycle trend), absolute futures price (duplicates index `close`).

### Options (nearest-expiry full chain, complete CE/PE snapshots only)

| Feature | Formula | Status |
|---|---|---|
| `option_call_oi_total`, `option_put_oi_total` | sums over CE and PE | exists, but not recommended as model inputs (levels trend with the expiry cycle) |
| `option_oi_pcr` | `put_oi_total / call_oi_total` | exists, recommended |
| `option_call_oi_change`, `option_put_oi_change` | sum of per-token OI differences, only for a valid consecutive pair | exists; recommended **as a percentage of the previous total** (**new** normalisation) |
| `option_call_top3_oi_share`, `option_put_top3_oi_share` | top three strikes' OI divided by side total | exists, recommended |
| `option_call_oi_wall_strike`, `option_put_oi_wall_strike` | strike with highest OI | exists, but only the distance features are recommended (absolute strike is non-stationary) |
| `option_distance_to_call_wall`, `option_distance_to_put_wall` | `(wall_strike − index_close_t) / index_close_t` | exists, recommended |
| `option_underlying_basis_pct` | `(option_underlying_price − index_close_t) / index_close_t` | exists (a feed-consistency check as much as a feature) |
| Strike-wise OI concentration | Herfindahl index of OI by strike per side | **new, optional** |
| Options volume distribution | not recommended: unverified semantics and 17.9% zeros | rejected until verified |

## 4. Causal alignment rules

These already hold in the code; the new pipeline must keep them and must not relax any limit.

1. **Decision time per tier** (from `decision_alignment.py`): `index` = index `data_available_at`; `futures` = max(index, futures); `futures_oi` = max(previous, OI); `full` = max(previous, newest complete options snapshot with `snapshot_time ≤ base + options_max_wait` (30 s, hard cap 120 s)). Every source must satisfy `available_at ≤ decision_time`, which `assert_no_lookahead` enforces.
2. **Freshness limits** (settings defaults): index, futures and OI `data_available_at − candle_end ≤ 120 s`; options oldest `source_timestamp` age at decision ≤ 300 s. A row that fails is excluded (`index_stale`, `futures_stale`, `oi_stale`, `options_stale`), never filled.
3. **Same-candle matching:** futures and OI use the candle with exactly the index candle's timestamp. Nothing earlier is carried forward across a missing candle, so there is no forward-fill beyond the freshness window.
4. **Completeness:** an options snapshot needs `len == expected_contract_count`, one expiry, both CE and PE, a present underlying price and timestamps, and `capture_completed_at ≤ data_available_at`. Incomplete snapshots do not exist for any purpose, including as the previous snapshot for an OI change.
5. **OI change eligibility:** previous and current snapshots must both be complete, share the expiry and the exact token set, and be 4 to 6 minutes apart (measured on `data_available_at`). The previous snapshot must be at or before the current one, and the current feature cannot use a later snapshot. The stored `change_in_open_interest` column is never used.
6. **Labels:** the target is the next candle's close relative to the current close, set only if the next candle is on the same date and exactly 5 minutes later. Otherwise there is no label. A sample is also dropped as `superseded` if the next index candle was available before the decision.
7. **Feature windows** may use only prior rows of the same session and same contract. They reset at the day start. The cost is the warm-up loss in section 5.
8. **Late arrival:** a row keeps its true retrieval time as `data_available_at`. A late candle is therefore stale for the decision that needed it, and it is never made available to an earlier decision. Backfilled rows can never be labelled as live.
9. **Future-dated records:** `data_available_at` earlier than the candle end raises an error (existing check). Option snapshots with source times after the snapshot time are rejected.
10. **Contract roll:** a single `contract_token` per computation. A roll starts a new feature block, so rolling windows restart.

## 5. Sample availability analysis

Per-day ceiling is 73 index candles (09:15–15:15 starts in the historical file). The last candle each day has no same-day target, leaving about 72 per day.

| Dataset | Definition | Samples today | Notes |
|---|---|---|---|
| **A** | 75 existing features | 12,055 (production, historical) | Unchanged. No availability metadata, so not eligible for live-causal use. |
| **A-live** | A features on prospective index only | **0 usable** | 36 candles, 35 stale, 1 live-timely but without target. |
| **B** | A + futures (+ OI), live-causal | **0 usable** | All futures/OI rows retrospective. |
| **C** | B + options, live-causal | **0 usable** | No options snapshot near any live decision, and only one valid OI-change pair exists (Dec 7). |
| B, retrospective research only | Dec 1–4, index history ∩ futures | **292 matching candles**, about 284–288 after target/first-bar loss | **Not live-causal.** Availability lag is days, so every row fails the 120 s limit. Use only for plumbing/formula tests, never for model claims. |
| C, retrospective research only | any day | **0** | Options start Dec 7, and there is no index candle for Dec 7 (history ends Dec 4, prospective starts Dec 10). |

Warm-up loss per day from the recommended features, as a fraction of about 72 samples (NaN, never dropped silently, and LightGBM handles NaN natively):

| Feature group | First NaN bars per day | Approx. share lost |
|---|---|---|
| `futures_return_1`, basis change | 1 | 1% |
| `futures_return_3` / `_6` | 3 / 6 | 4% / 8% |
| `futures_volume_relative_20` | 5 | 7% |
| `futures_basis_dev_pct` | 6 | 8% |
| `futures_volatility_12` | 12 | 17% |
| Options OI change | first snapshot of the day, and any snapshot after a missed slot or an expiry roll | about 1–2 per day plus misses |

Forward estimate: with a clean continuous run, about 70 samples per day per tier. About 40 trading days (roughly 2,800 samples) would be needed before even a rough directional comparison, and about 120 days for a set comparable to the 12,055 production samples. At about 39% three-class accuracy, a test of 1,000 samples has a 95% interval of about ±3 percentage points, so differences smaller than that are not detectable. Do not claim improvement from smaller windows.

## 6. Missing-data analysis

| Item | Finding | Handling in design |
|---|---|---|
| Index volume | 0 in all 36,769 rows | No index volume features. Use futures volume. |
| Futures/OI retrospective availability | Nearly all rows stale at their decision times | Excluded by policy and counted by reason. Never reassigned an earlier availability. |
| Options snapshots | 7 in total, 1 incomplete (missing underlying price), 1 valid consecutive pair | Incomplete snapshots are skipped, and feature values are NaN where no complete fresh snapshot exists. |
| Options OI change | NaN at the start of each day, after any slot gap, and at expiry rolls | NaN, never the stored multi-hour change. |
| Post-close futures candles | 7 candles starting at 15:30 or 15:35 | Dropped by session filter before any rolling computation. |
| Mixed timestamp formats | Index prospective CSV mixes space and `T` forms | Must be normalised by a tolerant loader (`format="ISO8601"` or `mixed`) and fixed in the writer. |
| Zero options volume | 17.9% of rows | Volume distribution excluded. |
| Stale trade timestamp | 36.8% of options rows | Not a freshness criterion. |
| Expiry roll | Dec 7 chain is for 2026-12-08, Dec 10 for 2026-12-15 | Matching-expiry rule gives NaN OI change on the first snapshot after a roll. |
| Missing candles | Futures Dec 7 stops at 15:05 (71 candles), Dec 10 has 37 | Missing intervals break rolling blocks and labels. |

## 7. Recommended feature set (for approval)

Keep it small, to limit overfitting on a few hundred to a few thousand live samples.

- **Dataset B, 10 features:** `futures_return_1`, `futures_return_3`, `futures_basis_dev_pct`, `futures_basis_change_1`, `futures_volume_relative_20`, `futures_volume_change_1`, `futures_volatility_12`, `futures_oi_change_pct`, `futures_price_oi_regime`, `futures_vwap_distance_pct`.
- **Dataset C adds 8:** `option_oi_pcr`, `option_call_oi_change_pct`, `option_put_oi_change_pct`, `option_call_top3_oi_share`, `option_put_top3_oi_share`, `option_distance_to_call_wall`, `option_distance_to_put_wall`, `option_underlying_basis_pct`.
- Deferred: strike OI Herfindahl, options volume, raw OI and PCR-change over longer horizons.
- All 75 production features and the production schema are untouched. Derived datasets are written to new files and carry the decision-tier columns.

Evaluation plan once enough live data exists (not before): time-ordered split by trading day, separate test days never used for selection, the same sideways threshold, and a comparison of A, B and C on the **identical** timestamp set so that gains are not an artefact of sample selection.

## 8. Files proposed for implementation (not created)

| File | Purpose |
|---|---|
| `src/features/derivatives_features.py` (extend) | Add basis, multi-bar momentum, volume change, volatility and normalised options OI-change features, keeping all current outputs. |
| `src/features/derivatives_dataset.py` (new) | Join decision table, futures features and options features for tiers A-live, B and C on a common timestamp set. Report exclusions by reason, never silently drop. |
| `src/utils/timestamps.py` or loader helper (new) | Tolerant mixed-ISO timestamp parser for the collector CSVs. |
| `src/angel/index_data.py` (small fix) | Write one consistent timestamp format. A migration of the existing file must go to a new file or be approved first. |
| `tests/test_derivatives_features.py` (new) | Offline tests, listed below. |
| `reports/DERIVATIVES_DATASET_AVAILABILITY.md` (generated later) | Sample counts per tier and exclusion reason. |

Not touched: `feature_builder.py`, `models/`, `data/processed/nifty_ml_dataset.csv`, the test partition.

**Planned tests:** futures/index timestamp alignment (exact match, mismatch gives NaN); futures OI freshness (stale gives NaN); options snapshot completeness (missing underlying, wrong contract count, missing CE or PE); expiry mismatch; token-set mismatch; OI-change interval at 3.9, 4.0, 5.1, 6.0 and 6.4 minutes; missing data and contract roll; future-dated and pre-candle-end availability; late-arriving observation excluded from an earlier decision; no look-ahead (change a future candle and confirm earlier features are unchanged); formula checks for each new feature, including basis deviation using only prior bars; mixed timestamp-format parsing.

## 9. Risks and limitations

- **No live-causal data exists yet.** Nothing here has been evaluated on a model, and the improvement from derivatives features is unknown. The prior experiments (`NIFTY_DERIVATIVES_EXPERIMENTS.md`) should not be extended with the retrospective Dec 1–4 data.
- The continuous collector has run only in batches so far. The first full set of live-quality rows requires an uninterrupted market-hours run. A rate-limited or overrun cycle creates a gap that breaks both rolling windows and the OI-change interval.
- Options cadence is the binding constraint: the observed intervals (6.37, 5.10, 22.9 min) show that only strict 5-minute collection gives consecutive pairs. A cycle with a 6.4 minute interval is rejected.
- Weekly expiry roll resets OI-change features, and the nearest-expiry choice changes the character of PCR near expiry (expiry-day behaviour differs from mid-week).
- Index versus futures time skew: both are bar-aligned, but the futures candle may be revised after retrieval. The overlap logic keeps the first-seen row, so revisions are not reflected (stable but possibly slightly different from the provider's final value).
- OI update semantics from the provider (how often option OI refreshes) are unverified. If OI updates are batched, 5-minute OI changes will be mostly zero with occasional jumps.
- Futures contract roll (the Dec 29 contract rolls into January near expiry) will need explicit handling and probably an OI-regime reset.
- The sample-size warning in section 5 applies to every comparison.
- The mixed-format index CSV (finding 3) must be fixed or normalised first; otherwise the existing decision table cannot even load the real file.

## Decisions needed before implementation

1. Approve the recommended B and C feature lists (or amend them).
2. Approve fixing and normalising the index CSV timestamp format, and whether the existing file is rewritten (a new file is the safer option).
3. Confirm that retrospective Dec 1–4 data may be used for plumbing tests only.
4. Confirm the minimum number of live trading days to collect before any model comparison (suggested: 40).
