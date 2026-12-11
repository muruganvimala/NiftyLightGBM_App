# Morning-Session Feature Availability: Design

Status: **design only. Nothing has been implemented, retrained or changed.**
Labels: **[M]** = measured or read from code in this analysis. **[I]** = interpretation or recommendation.

## 0. Scope and evidence

- **Read** (not modified): `src/features/feature_builder.py`, `candle_features.py`, `technical_indicators.py`, `market_structure.py`, `src/labeling/target_generator.py`, `src/preprocessing/dataset_builder.py`, `src/prediction/predict.py`, `src/utils/validators.py`, `src/training/train.py`, `config/settings.py`, `main.py` usage.
- **Empirical data:** the first 30,000 rows of `data/raw/nifty_5min.csv` (2024-12-09 09:15 → 2026-07-22 14:00 IST). The script asserted that the last timestamp is before the end of validation (2026-08-06 13:25), so the test partition was not read. 401 sessions: 399 complete 75-bar days, one 17-bar day (2025-10-21, with 3 intra-day gap starts) and the final partial day (the 14:00 cut).
- Features were produced by calling the existing builder functions on single sessions. Helper scripts are session files outside the project.
- Not done: no model loaded for training, no retraining, no API/broker call, no `.env` read, no package installed, no write to any project data or model.

## 1. How the current pipeline works [M]

1. **Blocks.** `FeatureBuilder.build` splits candles into *contiguous blocks*: a new block starts whenever the timestamp difference is not exactly 5 minutes. This happens at every overnight gap, weekend, holiday and **every missing intra-day candle**. All indicators are computed per block, so **state never crosses a session boundary**.
2. **Warm-up via NaN.** All indicators use `min_periods` equal to their period (EMA, RSI, ATR, ADX, MACD, rolling windows). `drop_warmup=True` calls `dropna()` on the whole 75-column frame, so a row is kept only when **all** 75 features are non-NaN.
3. **Seeding.** EMA/RSI/ATR/ADX use `ewm(adjust=False)`, seeded from the first bar of the block.
4. **Labels.** `TargetGenerator` labels row *t* by `close[t+1]/close[t] − 1` only if the next timestamp is exactly +5 minutes. The last bar of a session has no label, and labels never cross a gap. Consequence: decision candles run 09:15 → 15:20, 74 per full session.
5. **Dataset.** `prepare_ml_dataset` = clean → `FeatureBuilder().build` → join targets → drop rows without a target.
6. **Live.** `predict_latest` calls the same `FeatureBuilder().build(candles)`, takes `features.iloc[-1]`, then checks that this row is not in the future, is complete, and is younger than `max_prediction_age_minutes` (15).
7. **Training guards.** `train_processed_dataset` hard-codes `len(feature_names) == 75` and rejects any NaN or infinity.
8. **Other callers.** `FeatureBuilder` is also called directly from `src/training/train.py` (line ~129), `src/backtesting/backtest.py` (line 25), `src/prediction/predict.py` and `src/preprocessing/dataset_builder.py`. Leaving `FeatureBuilder` untouched therefore protects all of them.

## 2. Exactly which features are unavailable at each decision time [M]

A "decision at bar *i*" is the close of the candle stamped with that time. Bar 0 is 09:15 (closes 09:20). Measured on a full session (2025-05-07) from the real feature code. "Valid" means non-NaN, which is what the current filter uses.

| First valid bar (candle stamp) | Newly valid features | Valid after | Unavailable after |
|---|---|---|---|
| 0 (09:15) | 31: open, high, low, close, candle_body, candle_body_pct, upper_wick, lower_wick, candle_range, candle_range_pct, is_bullish, is_bearish, consecutive_bullish/bearish, inside_bar, bullish/bearish_engulfing, minute_of_day, day_of_week, session_progress, higher_high, higher_low, lower_high, lower_low, structure_trend, bullish/bearish_bos, bullish/bearish_choch, liquidity_sweep_high/low | 31 | 44 |
| 1 (09:20) | return_1 | 32 | 43 |
| 2 (09:25) | previous_candle_return | 33 | 42 |
| 3 (09:30) | return_3, roc_3 | 35 | 40 |
| 4 (09:35) | ema_5, close_to_ema_5 | 37 | 38 |
| 6 (09:45) | return_6, roc_6 | 39 | 36 |
| 7 (09:50) | rsi_7 | 40 | 35 |
| 8 (09:55) | ema_9, close_to_ema_9 | 42 | 33 |
| 11 (10:10) | 7 × 12-bar features (distance_to_high/low_12, rolling_range_12, rolling_support/resistance_12, distance_to_support/resistance_12) | 49 | 26 |
| 12 (10:15) | return_12, roc_12 | 51 | 24 |
| 13 (10:20) | atr_14, atr_pct | 53 | 22 |
| 14 (10:25) | rsi_14 | 54 | 21 |
| 19 (10:50) | ema_20, close_to_ema_20, bollinger_middle/upper/lower/width/percent_b | 61 | 14 |
| 24 (11:15) | roc_24 | 62 | 13 |
| 25 (11:20) | macd | 63 | 12 |
| 26 (11:25) | adx_14 | 64 | 11 |
| 33 (12:00) | macd_signal, macd_histogram | 66 | 9 |
| 35 (12:10) | 7 × 36-bar features (distance_to_high/low_36, rolling_range_36, rolling_support/resistance_36, distance_to_support/resistance_36) | 73 | 2 |
| **49 (13:20)** | **ema_50, close_to_ema_50** | **75** | **0** |

Facts [M]:
- The binding constraint is `ema_50` / `close_to_ema_50` (bar index 49, 13:20). Next after that: the 36-bar rolling features (12:10), MACD signal/histogram (12:00), `adx_14` (11:25), `macd` (11:20), `roc_24` (11:15), EMA20 and Bollinger (10:50).
- The 75-feature set is available in full only from bar 49. The count of valid features at selected decision times: 09:15 → 31, 09:40 → 37, 10:05 → 42, 10:30 → 54, 10:55 → 61, 11:20 → 63, 11:45 → 64, 12:10 → 73, 13:25 → 75.
- Samples: of 29,596 labelled decision candles in the examined range, **9,983 (33.7%) are valid under the current 75 features**. Removing only the two `ema_50` columns gives 15,583. Removing `ema_50` and the seven 36-bar features gives 16,383. Also removing `macd_signal`/`macd_histogram` gives 19,183. Also removing `adx_14` gives 19,583. Further removing ema_20, Bollinger and MACD (but keeping `roc_24`) gives 19,983, which is valid from 11:15 at best.

### 2.1 "Valid" is not the same as "informative" [M]

A feature may be non-NaN yet carry no real information. In the early bars:
- `higher_high`, `higher_low`, `lower_high`, `lower_low`: compared against a NaN previous bar, which evaluates to False, so they are **0** at bar 0.
- `inside_bar`, `bullish_engulfing`, `bearish_engulfing` use `fillna(False)`, so they are **0** at bar 0.
- `bullish/bearish_bos`, `bullish/bearish_choch`, `liquidity_sweep_high/low` use a 12-bar prior high/low (`min_periods=12`, then `shift(1)`). They are NaN-comparisons evaluated as False, so they are **0 until about bar 12**. `structure_trend` starts at 0 for every block.
- `consecutive_bullish/bearish` count from the block start, so the first-bar value is 0 or 1 regardless of the previous session.

So the 31 features that are "valid at 09:15" include about 19 whose value is a default zero or truncated state (4 + 3 + 7 + 2 + `structure_trend` + the first-bar returns, depending on the count). The design must carry an **explicit availability mask**, not rely on NaN.

### 2.2 Warm-up leaves a seed bias [M, from the EMA formula]

`ewm(adjust=False, min_periods=n)` seeds from the first bar. The weight still on the seed at the first valid bar is (1 − 2/(n+1))^(bars): ema_5 about 20%, ema_9 about 17%, ema_20 about 15%, **ema_50 about 14%** (at bar 49). So even the current 13:20 features carry about 14% of the session's first close for EMA50 (0.7% for EMA20). A 2-session prefix reduces the seed weight to about 0.2% for EMA50. A shorter EMA used earlier is no cleaner.

### 2.3 Other current limitations [M]

- A single missing intra-day candle starts a new block, and the whole rest of the session needs 50 new bars before the next valid row. In the examined range, only 2025-10-21 had intra-day gaps, but the live collector will meet more.
- `predict_latest` takes `features.iloc[-1]` after `dropna()`. If the latest candle's features are NaN, the last row is **an older candle**. Today this is caught only by the 15-minute age check, and it would not be caught if `MAX_PREDICTION_AGE_MINUTES` is raised. There is no explicit "feature row timestamp == latest completed candle" assertion.
- The model never saw a morning candle (`minute_of_day` 800–920 only). Morning market behaviour is measurably different (section 3.3), so simply feeding morning rows to the existing model is invalid even if the features could be computed.

## 3. Approaches compared

### 3.1 Evidence for the comparison [M]

- **Overnight gap size.** Median |overnight gap| is 0.218% (p90 0.749%, max 5.04%). The median |5-minute return| is 0.033% (p90 0.106%). **72.5% of overnight gaps exceed the 90th percentile of 5-minute returns.** An overnight gap inside a rolling window or an indicator is a large outlier relative to intraday bars.
- **Time-of-day regime** (labels from the raw candles in the examined range, same label rule):

| Decision window | Samples | DOWN % | SIDEWAYS % | UP % | Mean candle range % |
|---|---|---|---|---|---|
| 09:15–10:15 | 5,200 | 37.9 | **22.9** | 39.2 | 0.14 |
| 10:20–12:00 | 8,400 | 32.8 | 34.0 | 33.2 | 0.09 |
| 12:05–13:15 | 6,000 | 31.8 | 35.8 | 32.4 | 0.08 |
| 13:20–15:20 (current) | 9,996 | 33.2 | 33.9 | 32.9 | 0.09 |

  The first hour has a very different class balance (SIDEWAYS 22.9% against about 34%) and about 55% larger candle ranges. [I] A model trained on 13:20–15:20 would be miscalibrated on the morning even if features existed.

### 3.2 Options

| | Option 1: carry state across sessions (prior completed candles only) | Option 2: shorter-period early features | Option 3: separate morning / regular feature sets | Option 4: keep the 75-feature model on its valid range |
|---|---|---|---|---|
| Earliest valid decision | 09:15 once a prior 2-session context exists | Only 11:15 even if every slow indicator is dropped (section 2); no gain at the open | Depends on the sets; nested availability means at most 31–42 features before 09:55 | 13:20 |
| Labelled samples (examined range) | about 29,450 (all minus about 2 warm-up sessions) | 15,583–19,983 | Pooled morning set ≈ 14–20k; very few per slot | 9,983 |
| Needs new model and schema | Yes (new feature version, new model) | Yes | Yes (several) | No |
| Leakage risk | Low if built by prefix recompute with the tests in section 7 | Low | Low | None new |
| Main risks | Overnight gap contaminates windows; train/serve parity; chain breaks | **Seed-dominated EMAs (15–20% seed weight) at their first valid bar**; still no open coverage; many dropped features | Several models, small per-band samples, extra routing, band edges | Misses 66% of the day |
| Operational complexity | Medium (context loading, calendar) | Low | High | None |
| Addresses the problem | **Yes, fully** | **Partly** (stops at 11:15) | Only if combined with 1 | No (documents the limit) |

[I] Option 2 alone does not solve the problem. It only moves the first valid time from 13:20 to about 11:15, and it removes the indicators the model relies on. Option 3 without carried context is limited by the same warm-up. Option 3 is, however, a valid **modelling** choice on top of Option 1 if validation shows the morning behaves differently.

## 4. Recommended design (safest)

**Principle:** never change what the production model sees, and add the morning capability as a separate, versioned, explicitly gated path.

### 4.1 Staged plan

| Stage | What | Model change? | Risk |
|---|---|---|---|
| **0. Harden v1 serving** | Keep the 75-feature model, schema and `FeatureBuilder` exactly as they are. Add an explicit **availability gate** before prediction (section 5.4). Return a structured "unavailable: reason" instead of silently producing an old row | None | Very low |
| **1. Build v2 feature pipeline offline** | New versioned feature set `v2_session_context` using *prefix recompute* (section 4.2). Write to a **new** dataset file. No training. Pass parity and leakage tests | None | Low |
| **2. Evaluate v2 (separate approval)** | Train a v2 model on chronological train/validation only. Compare against v1 on the same 13:20–15:20 rows, then on morning bands. Decide one model or banded models | New model, separate bundle | Medium (statistical) |
| **3. Router** | Select v1 or v2 by feature set, decision time and availability; never mix feature versions | Only after Stage 2 acceptance | Low |

### 4.2 Stage 1 core: prefix-context recompute (stateless)

For each decision bar *t* on session *D*:

1. **Context** = the last `K` completed prior sessions (recommended `K = 2`, 150 bars) + today's bars up to and including *t*. No persisted indicator state: everything is recomputed from raw completed candles, so a restart cannot corrupt state and live equals offline by construction.
2. **Chain rule.** A session joins the chain only if it is a complete regular session (75 bars, 09:15–15:25, no intra-day gap) and is the immediately preceding trading session (weekends/holidays allowed up to a configured calendar gap, e.g. ≤ 5 days). Special sessions (e.g. the 17-bar muhurat day) or any session with a gap **break the chain**: indicators restart in the current session as in v1 and the affected features are marked unavailable until re-warmed.
3. **Overnight gap handling.** Prior-session prices in the context are shifted by a single constant (today's first open minus the last prior close) so the series is continuous. A constant shift preserves intra-day differences and removes the gap from all windowed and smoothed statistics (EMA, MACD, RSI, ATR, ADX, Bollinger, rolling windows, returns). The gap is exposed separately as explicit features (`overnight_gap_pct`, `bars_since_open`). The shift uses only today's first open, which is known once the 09:15 candle has completed.
4. **Features.** Same indicator formulas as v1, but computed on the context series and **output only for today's bars**. Each feature declares its minimum history in a registry, and a boolean mask says whether the row is fully warmed up. The mask also covers pseudo-valid defaults (section 2.1).
5. **v2 feature list** is a proposal to be approved. Do not copy the 15 price-level columns (open/high/low/close/EMAs/Bollinger bands/rolling support and resistance); they are near-duplicates (|ρ| ≥ 0.996) and invite level memorisation. Prefer the ratio versions (`close_to_ema_k`, distance features) plus the gap features. This is a v2 decision only, and does not change v1.
6. **Seed bias.** With a 2-session prefix, the seed weight at 09:15 is about 0.2% for EMA50 (against 14% for v1 at its first valid bar), and below 1% for RSI/ATR/ADX/MACD (Wilder 14: about 62 bars; MACD slow: about 60 bars).
7. **Training must use the same function as live.** Training builds each session with the same K-session prefix, not one long `ewm` over the full history, which would give values that differ from live by the seed term.

### 4.3 Keep v1 exactly as is

v1 remains the only model until Stage 2 passes. It serves 13:20 → 15:20 when its availability gate passes. Its feature values and schema are untouched; the new pipeline is additive.

### 4.4 Single model vs banded models (decide at Stage 2, not now)

Start with a **single v2 model** plus `bars_since_open`/`minute_of_day` features. If validation shows different morning behaviour that a single model cannot express (the label mix in 3.1 suggests it might), test a morning-band model **on validation only**. Do not pre-commit to bands: per-slot sample size is only about 400 days.

## 5. Affected files and implementation steps

### 5.1 Files that must stay unchanged (v1 protection)

`models/nifty_lightgbm.joblib`, `models/nifty_feature_schema.json`, `data/processed/nifty_ml_dataset.csv`, `data/raw/*`, `src/features/feature_builder.py` (default behaviour), `candle_features.py`, `technical_indicators.py`, `market_structure.py`.

### 5.2 New files (proposed)

| File | Purpose |
|---|---|
| `src/features/feature_registry.py` | Declares feature sets (`v1_75` frozen to the current schema, `v2_session_context`), per-feature family, minimum history bars, session-bounded or chain-carried |
| `src/features/session_context.py` | Session calendar, chain rule, completeness check, gap-shift stitching, K-session prefix assembly |
| `src/features/feature_builder_v2.py` | Computes v2 features on the context, outputs today's rows with an explicit availability mask and reasons |
| `src/features/availability.py` | `check_feature_availability(...)` returning (ok, reason, bars_available, bars_required) |
| `data/processed/nifty_ml_dataset_v2.csv` (output, later) | New file. Never overwrites v1 |
| `models/nifty_feature_schema_v2.json` (output, later) | New schema file |
| `tests/test_session_context.py`, `tests/test_feature_availability.py`, `tests/test_feature_builder_v2.py`, `tests/test_v2_leakage.py` | See section 7 |

### 5.3 Existing files to change (additive only, later)

| File | Change |
|---|---|
| `src/prediction/predict.py` | Stage 0: availability gate and assertion that the feature row timestamp equals the latest completed candle; later (Stage 3): router by feature set |
| `src/preprocessing/dataset_builder.py` | Add `prepare_ml_dataset_v2(...)` writing a new file; v1 function unchanged |
| `src/training/train.py` | Parameterise the hard-coded `75` into a feature-set expectation; add a `train_v2` path writing a separate bundle |
| `src/training/model_manager.py` | Bundle metadata: `feature_set`, `schema_hash`, `valid_decision_window` |
| `src/utils/validators.py` | Availability validator |
| `config/settings.py` | `context_sessions` (default 2), `max_session_gap_days`, feature-set selection |
| `main.py` | CLI option for the feature set on dataset and predict commands |
| `src/backtesting/backtest.py` | Select the same feature set as the model bundle |
| `README.md`, `reports/` | Document the versions |

### 5.4 Stage 0 serving gate (can be done before any v2 work)

`predict_latest` must refuse (with a reason code) unless all of the following hold:
1. The last row of the feature frame has the same timestamp as the latest completed candle.
2. That candle is in the contiguous block that has at least 50 bars, with no intra-day gap.
3. The decision time is within the model's declared valid window (v1: 13:20–15:20).
4. Existing future, completeness and age checks pass (unchanged).

Reason codes: `warmup_incomplete(n_bars, required)`, `intraday_gap`, `outside_model_window`, `feature_row_stale`.

### 5.5 Implementation order

1. Stage 0 gate and tests (no behaviour change for valid requests).
2. Session calendar and chain rule with tests.
3. v2 feature builder with the registry and availability mask.
4. Parity, prefix-invariance and v1-regression tests.
5. v2 dataset builder to a new file, with a sample-count manifest per slot (no silent drops).
6. Review the manifest and statistics; request approval for Stage 2.
7. Stage 2 training on train and validation only.

## 6. How the design prevents future-data leakage

1. **Causal operations only.** Every v2 operation is an EWM, a trailing rolling window or a shift ≥ 0. No centred windows, no backward fill, no end-of-day statistics.
2. **Context contains only the past.** Prior sessions are complete sessions that ended before the decision; today's bars end at the decision bar. The row for bar *t* never sees bar *t+1*.
3. **Gap stitching uses known values.** The shift is (today's first open − previous close), known when the first candle completes. It is a constant for the session, never a function of later bars, and not today's close or high/low.
4. **Prefix invariance.** Features for row *t* computed on data truncated at *t* must equal features computed with later data present. This is the primary leakage test (section 7, group L).
5. **Stateless.** No persistent indicator state, so a restart or a late candle cannot leak or corrupt state.
6. **Labels are separate and unchanged.** `TargetGenerator` labels row *t* using only `close[t+1]`, and only if the next candle is exactly +5 minutes. The last bar of a session is unlabelled; labels never cross a gap, a session boundary or a chain break. Label columns are never inputs to features.
7. **Split hygiene.** Rows keep the existing chronological split and one-sample purge. Prefix context may read earlier data across the split boundary, which is allowed because it is the past. Validation rows must not use any bar after the split. Model selection uses train/validation only; the sealed test partition is read once at the end (see risk R7).
8. **Availability is explicit.** Pseudo-valid defaults and warm-up rows are masked, not silently included or forward-filled. Missing history makes the feature unavailable; nothing is fabricated.
9. **Live parity with decision-time alignment.** For live samples, every candle in the prefix must satisfy `data_available_at ≤ decision time` under the existing `src/features/decision_alignment.py` rules. The start-of-day bootstrap of prior sessions is recorded with its actual `retrieved_at`. A prior session fetched after the decision time is not usable for that decision.

## 7. Required tests

Group IDs are for traceability. All are offline and use synthetic candles unless stated.

### S. Session boundaries
- **S1** Overnight boundary: the first bar of day D uses prior-session context; chain valid only when the previous session is complete and immediately preceding.
- **S2** Weekend and holiday: Friday → Monday keeps the chain; a gap above `max_session_gap_days` breaks it.
- **S3** Short or special session (17 bars) neither joins the chain nor is used as prefix; the next day restarts warm-up.
- **S4** No window crosses a chain break: rolling highs/lows and returns after a break use only post-break bars.
- **S5** Gap stitching: after the constant shift, the first bar's open equals the prior close in the context; in-session differences are unchanged; today's raw OHLC values are unchanged.
- **S6** Labels: the last bar of a session has no label; no label crosses the overnight gap.
- **S7** Timezone and timestamps: Asia/Kolkata only; a UTC-input frame is normalised; DST-free but offset-correct.

### M. Missing candles
- **M1** One missing candle at 11:00: the chain breaks at that bar; features needing history are unavailable until re-warmed; the row at the gap is flagged.
- **M2** Missing first candle of the day (09:15): the chain starts later; context is not silently padded.
- **M3** Missing candle in the prior session: that session does not join the chain.
- **M4** No fabrication: row counts after processing never exceed input rows; no interpolation.
- **M5** Duplicate and out-of-order candles are rejected (existing cleaner behaviour preserved).
- **M6** Live: latest candle missing but older candles present → predict refuses with `feature_row_stale`, even when `MAX_PREDICTION_AGE_MINUTES` is raised.

### E. EMA initialisation
- **E1** v1 regression: the v1 builder output on a fixed fixture equals the saved golden values exactly (EMA seeded from the first bar, `min_periods` respected).
- **E2** v2 EMA on context equals a reference `ewm(adjust=False)` over the same context.
- **E3** Seed influence: for a constant-then-step series, v2 at 09:15 with K = 2 has seed weight below 0.5% for EMA50, and v1 at its first valid bar about 14%.
- **E4** Convergence: v2 EMA50 at 09:15 using K = 2 differs from a K = 6 reference by less than a stated tolerance (e.g. 0.02% of price).
- **E5** Prefix parity: a per-session K-prefix recompute equals the "live" prefix recompute bit-for-bit.
- **E6** RSI/ATR/ADX/MACD init: Wilder smoothing, `min_periods` and the first true range (excluding the overnight gap) match the reference.

### A. Feature availability
- **A1** Availability table: on a full synthetic session with no context, the first-valid bar per feature equals the table in section 2 (0, 1, 2, 3, 4, 6, 7, 8, 11, 12, 13, 14, 19, 24, 25, 26, 33, 35, 49).
- **A2** With a valid 2-session context, all v2 core features are available at 09:15 and the mask is True; with no context they are False.
- **A3** Pseudo-valid defaults (higher_high, inside_bar, BOS/CHoCH, sweeps, consecutive counts) are masked until their real history exists.
- **A4** Mask and values never disagree: no row marked available has NaN or infinity.
- **A5** v1 gate: predict at 12:00 returns `warmup_incomplete`; at 13:20 with 50 contiguous bars passes; with an intra-day gap returns `intraday_gap`.
- **A6** Schema: v1 feature list and order equal `models/nifty_feature_schema.json` (read-only comparison); the v2 schema is a separate file with its own hash; a v2 row fed to a v1 model is rejected.
- **A7** Sample manifest: v2 dataset reports per-slot row counts, with the number rejected and the reason; total rows + rejected = total labelled candles.

### L. Leakage
- **L1** Prefix invariance: for random *t*, features on `data[:t]` equal the same row computed on `data` (full).
- **L2** Future perturbation: changing any bar after *t* (e.g. a +10% spike on *t+1*) does not change the features of row *t*.
- **L3** Gap stitching independence: changing today's later closes or highs does not change the shift or any earlier row.
- **L4** Label separation: no feature column equals a function of `close[t+1]`; the target is absent from the feature frame.
- **L5** Split boundary: validation features computed with a train-period prefix match features from a full-history run; no validation row uses a bar after its own timestamp.
- **L6** Live alignment: a prefix candle with `data_available_at` later than the decision time makes the sample ineligible.

### R. Regression and operations
- **R1** Existing 183+ tests still pass unchanged.
- **R2** `FeatureBuilder().build` default output on a fixed fixture is identical before and after the change.
- **R3** v1 dataset file hash and model file hash unchanged by v2 build (read-only check of existing artefacts, no regeneration).
- **R4** v2 builder refuses to overwrite `nifty_ml_dataset.csv` or the v1 schema.
- **R5** Router: v1 for a v1 bundle, v2 for a v2 bundle; a mismatch raises.

## 8. Risks and limitations

| # | Risk | Mitigation |
|---|---|---|
| R1 | A v2 model needs new training; validation may show no gain in the morning (the existing model's accuracy is only about 37–39%) | Treat v2 as an experiment; compare with v1 on the same 13:20–15:20 rows first; accept only on validation evidence |
| R2 | Morning is a different regime (SIDEWAYS 22.9% against about 34%): a pooled model may blur regimes | Include `bars_since_open`; test band-specific models on validation only |
| R3 | The overnight gap is large relative to intraday moves | Stitching plus explicit gap features; test S5 |
| R4 | Train/live parity drift if training uses full-history EMA | Single code path with per-session prefix recompute; test E5 |
| R5 | Live prefix bootstrap needs previous sessions at startup (one-time historical requests) | Use the existing incremental-fetch and throttle; fall back to Stage 0 gating if unavailable; never fabricate context |
| R6 | A chain break (missing candle, special session) removes morning coverage that day | Report coverage per day; no padding |
| R7 | The sealed test partition was already used once by v1 (reported metrics), so reuse for v2 model selection would contaminate it | Choose v2 hyper-parameters on validation only; decide whether to keep the current test period sealed for a single final check, or reserve later or forward-collected data; this is a **decision for you** |
| R8 | Samples about 29,450 labelled morning-through-close rows are heavily autocorrelated; effective sample size is smaller | Report per-day counts; evaluate with chronological splits and per-day aggregation |
| R9 | The sample counts above are from 30,000 raw rows (to 2026-07-22), not the full history | Recompute in the Stage 1 manifest |
| R10 | Gap stitching is a modelling choice, not the only one; standard charts carry EMAs across the gap unadjusted | Compare stitched vs unadjusted variants on validation at Stage 2 |
| R11 | Intraday volume is 0 in all index rows (confirmed earlier); no volume features | No change; use futures volume only after the derivatives data is usable |

## 9. Decisions needed from you

1. Approve **Stage 0** (serving gate, no model change) as the first implementation.
2. Approve building the **v2 pipeline offline** (Stage 1) into new files only.
3. Confirm `K = 2` prefix sessions and the 5-day maximum session gap, or give other values.
4. Decide how to handle the test partition for v2 (R7).
5. Confirm that v2 may drop the 15 price-level columns (v1 is unaffected).

No code, model, dataset, schema or data file was changed. This report is the only file created in the project.
