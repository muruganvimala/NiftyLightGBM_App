# Stage 1.3A: v2 market-structure implementation (Design C)

Status: implemented and tested offline. No dataset was generated, no model was trained or evaluated, no validation or test data was read, no broker request was made, and `.env` was not read or modified.

Labels: **[M]** measured or read from code or test output. **[I]** interpretation. **[R]** recommendation.

## 1. Approved decisions and where they are implemented

| Decision | Implementation |
|---|---|
| Design C (session-only structure plus raw previous-session levels) | New `src/features/market_structure_v2.py`; wired into `src/features/feature_builder_v2.py` |
| 12-bar baseline window | `DEFAULT_STRUCTURE_WINDOW = 12`; default of `build_v2_features` and `compute_v2_feature_frame` |
| 6-bar window as a separate experiment | `structure_window` argument (validated integer >= 2). The default is unchanged. The result records the window used (`V2FeatureResult.structure_window`). No winner is selected |
| Per-feature NaN and masks, no complete-vector requirement | `all_features_available` remains as an informational property only. Nothing requires it |
| Measure redundancy before deciding on `dist_prev_close` and others | Section 6. All 8 reference features are implemented; no retention decision is made |

## 2. Files changed

| File | Change |
|---|---|
| `src/features/market_structure_v2.py` | **New.** Session-scoped structure, previous-session levels, reference features, contiguity helper |
| `src/features/feature_builder_v2.py` | Uses the new module. Registry parameterised by window and by history scope. `FEATURE_SET_VERSION` bumped. 8 new features |
| `tests/test_feature_builder_v2.py` | Tests encoding the old stitched-structure semantics replaced or updated. 11 new Design C tests (a new `V2MarketStructureDesignCTests` class plus a registry/versioning test) |
| `reports/STAGE_1_3A_MARKET_STRUCTURE_IMPLEMENTATION.md` | This report |

Not changed: `src/features/market_structure.py` (v1), `feature_builder.py`, `candle_features.py`, `technical_indicators.py`, `session_context.py`, the Stage 0 gate, the model, the 75-feature schema, raw candles and the processed dataset. [M] SHA-256 prefixes are identical to those recorded before this stage: model `93B02124`, schema `D72300C8`, dataset `7E61143C`, raw `599578BC`, and the v1 feature modules.

## 3. Feature definitions

All formulas use only candles up to and including the decision candle. The existing `decision_time` / `data_available_at` filter still removes late and future candles before context building, so it applies to prior-session and current-session candles alike.

### 3.1 Intraday structure (session-only) [M, from code]

For today's candles only. A row is **ready** when `window + 1` contiguous five-minute bars, all with finite OHLC and all from the same session, end at it. Before that, every value below is NaN.

| Feature | Definition |
|---|---|
| `higher_high`, `higher_low`, `lower_high`, `lower_low` | Current high or low compared with the previous bar, which must be the same session's candle exactly five minutes earlier with finite OHLC. NaN otherwise (including 09:15) |
| `prior_high`, `prior_low` (internal) | Max high and min low of the `window` bars before the current bar, same session |
| `structure_trend` | NaN until ready. Then 0 means no break yet in this session; a close above `prior_high` sets +1; a close below `prior_low` sets -1 |
| `bullish_bos` / `bearish_bos` | Bullish: `close > prior_high` and trend before this bar `>= 0`. Bearish: `close < prior_low` and trend `<= 0` |
| `bullish_choch` / `bearish_choch` | Bullish: `close > prior_high` and trend before this bar `< 0`. Bearish: `close < prior_low` and trend `> 0` |
| `liquidity_sweep_high` | `high > prior_high` and `close <= prior_high` |
| `liquidity_sweep_low` | `low < prior_low` and `close >= prior_low` |

- No prior-session candle, level or trend state enters these features. Yesterday's trend is not carried.
- A hole or non-finite candle inside the session makes the window unready and **resets the trend state to NaN**; after the window is ready again the state restarts at 0.
- The two-candle patterns (`inside_bar`, engulfing) keep the semantics from the opening-pattern fix, now using the shared contiguity helper `previous_bar_available`.

### 3.2 Previous-session reference features [M, from code]

`PDH`, `PDL` and `PDC` are the raw high, low and last close of the most recent complete prior session in the validated chain (`prior_session_levels`, taken from the unshifted context before stitching). Today's prices are unchanged by the stitch, so all comparisons use raw prices.

| Feature | Formula | First available |
|---|---|---|
| `dist_prev_high` | `close / PDH - 1` | 09:15 |
| `dist_prev_low` | `close / PDL - 1` | 09:15 |
| `dist_prev_close` | `close / PDC - 1` | 09:15 |
| `prev_range_position` | `(close - PDL) / (PDH - PDL)`, not clipped | 09:15 |
| `prev_high_sweep` | `high > PDH` and `close <= PDH` | 09:15 |
| `prev_low_sweep` | `low < PDL` and `close >= PDL` | 09:15 |
| `prev_high_break` | `close > PDH` and previous same-session close `<= PDH` | 09:20 |
| `prev_low_break` | `close < PDL` and previous same-session close `>= PDL` | 09:20 |

**Invalid levels.** If the levels are missing, non-finite, not strictly positive, or the prior range is zero or negative (`PDH <= PDL`), **all eight values are NaN with false masks**. No infinity, no zero fill. [I] This is deliberately stricter than needed for the distance ratios; a zero-range session is a data fault and is not trusted for any level feature. The current candle's OHLC must also be finite.

### 3.3 Unchanged parts of v2

Indicators, returns, `distance_to_high_12/36` and `rolling_range_12/36` still run on the stitched series, as does the `overnight_gap_pct` feature. The Stage 1.3A opening-pattern fix is retained.

## 4. Availability

[M] Measured on the training-only prefix (first 20,000 raw rows, 2024-12-09 → 2026-01-05 11:55, asserted before the training cutoff 2026-04-22 14:15 IST; 259 days that the builder accepts; 19,166 decision rows).

| Group | 09:15 | 09:20 | 10:10 (bar 11) | 10:15 (bar 12) |
|---|---|---|---|---|
| Reference distances, range position, sweeps (6) | available | available | available | available |
| `prev_high_break`, `prev_low_break` | unavailable (NaN) | available | available | available |
| Bar-to-bar highs/lows and two-candle patterns | unavailable | available | available | available |
| BOS, CHoCH, sweeps, `structure_trend` (12-bar window) | unavailable | unavailable | unavailable | available |
| Same group with `structure_window=6` | unavailable | unavailable | available from 09:45 | available |

- The structure group's first available slot is bar 12 (the candle stamped 10:15) for the 12-bar baseline, and bar 6 (09:45) for the 6-bar experiment, matching the registry.
- A complete 60-feature vector first exists at 10:15 under the baseline. This is allowed: availability is per feature, and `V2FeatureResult.availability` lists exactly which features are usable.
- Every feature with a true mask was finite: 0 infinities and 0 NaN-with-true-mask rows across all 19,166 rows × 60 features.
- Reference break features are NaN on exactly the 259 opening rows, as designed.
- `FeatureSpec` gained a `scope` field. `context` features count bars in the stitched frame; `session` features count bars of today's session. Registry minimums: structure group `window + 1`, bar-to-bar and patterns 2, reference distances and sweeps 1, breaks 2.

## 5. Versioning and compatibility

- `FEATURE_SET_VERSION` is now `v2_session_context_structure_c` (was `v2_session_context`).
- v2 now has **60 features** (52 + 8 reference features). The names of the existing 52 are unchanged, but the **semantics of the structure group changed** (session-only, trend NaN until ready, no carried state). Do not mix datasets or artifacts built before and after this change.
- `build_feature_registry(structure_window)` returns the registry for a window. Names and order do not depend on the window; only the minimum history of the seven structure features does. A dataset built with a non-default window must store `structure_window` next to the feature-set version.
- `compute_v2_feature_frame` takes the keyword-only arguments `structure_window` and `prior_levels`. Existing positional calls still work, but reference features are unavailable unless `prior_levels` is passed. `build_v2_features` supplies them.
- `V2FeatureResult` gained `structure_window` and `prior_levels`, with defaults at the end, so existing construction is unaffected.
- The v1 `FeatureBuilder`, its 75-feature schema and the model are untouched, and the Stage 0 gate is unchanged.
- Training and live inference use the same function. [M] On the training-only prefix, a vectorised full-day computation matched the per-decision `build_v2_features` output for **25 of 25** randomly sampled decisions (0 mismatches). It confirms that the row for a decision does not depend on candles after it.

## 6. Redundancy measurement (decision 5)

[M] Training-only prefix, 259 days, 19,166 rows, Spearman correlations. **No feature has been removed or excluded.**

**Among the reference distances**

| | `dist_prev_high` | `dist_prev_low` | `dist_prev_close` | `prev_range_position` |
|---|---:|---:|---:|---:|
| `dist_prev_high` | 1.000 | 0.831 | 0.809 | **0.939** |
| `dist_prev_low` | 0.831 | 1.000 | 0.822 | **0.937** |
| `dist_prev_close` | 0.809 | 0.822 | 1.000 | 0.858 |
| `prev_range_position` | 0.939 | 0.937 | 0.858 | 1.000 |

- The only pairs at or above 0.9 involving a reference feature are `prev_range_position` with `dist_prev_high` (0.939) and with `dist_prev_low` (0.937).
- **`dist_prev_close` identity.** `close / PDC - 1 = (1 + overnight_gap_pct) × (close / open_today) - 1`, verified to a maximum absolute error of 2.2e-16 on every row. So it is a deterministic function of the overnight gap and today's move since the open. Its Spearman correlation with `overnight_gap_pct` is 0.547 overall and 0.802 at 09:15. The move-since-open is not itself a v2 feature, so it is not fully redundant. It adds the combined distance.
- Correlations of the reference distances with other existing features that reach 0.5 or more: `close_to_ema_50` (0.598 to 0.634), `distance_to_high_36` (0.545 to 0.570), `rsi_14` (0.526 and 0.548), `return_24` (0.510, `dist_prev_close` only).

**Event features** (rates are shares of available rows)

| Feature | Available rows | Rate | By band (09:15 / 09:20-10:15 / 10:20-12:15 / 12:20-15:20) |
|---|---:|---:|---|
| `prev_high_sweep` | 19,166 | 0.0188 | 0.0888 / 0.0261 / 0.0169 / 0.0158 |
| `prev_low_sweep` | 19,166 | 0.0206 | 0.0849 / 0.0293 / 0.0179 / 0.0178 |
| `prev_high_break` | 18,907 | 0.0095 | n/a / 0.0161 / 0.0097 / 0.0072 |
| `prev_low_break` | 18,907 | 0.0116 | n/a / 0.0193 / 0.0103 / 0.0099 |

Session-structure rates (16,058 available rows): bullish BOS 0.0649, bearish BOS 0.0570, bullish CHoCH 0.0126, bearish CHoCH 0.0137, sweep-high 0.0773, sweep-low 0.0688. `structure_trend` is 0 on 84.6% of days at 10:15 and 2.3% at 12:15 (10.7% over all available rows).

**Interpretation and recommendation.** [I] The measurements show moderate overlap, not duplication, except for `prev_range_position`, which is a near-linear combination of two other reference distances. [R] Treat `prev_range_position` as the first candidate to drop and `dist_prev_close` as the second (an exact function of two quantities), but make that choice in a training-only ablation, not from correlation alone. The break and sweep events are rare (about 1–2% of rows after the opening hour) and may carry little signal outside the open. The rates describe the feature behaviour only; no model was evaluated.

## 7. Tests

[M] `python -m unittest tests.test_feature_builder_v2 tests.test_session_context tests.test_prediction_availability_gate`: **57 tests passed**. Full offline suite: **240 tests passed** (the SmartAPI error line in the log comes from a mocked failure in an existing test). All new tests use synthetic candles; the redundancy and parity checks used the training-only prefix and were run from throwaway scripts in the session folder, not from the test suite.

Mapping to the 12 required tests:

| # | Required test | Covered by |
|---|---|---|
| 1 | Gap invariance of intraday structure | `test_intraday_structure_ignores_prior_sessions_entirely` (prior sessions replaced by different data, identical structure rows and masks), `test_structure_is_gap_invariant_while_reference_is_gap_sensitive`, `test_overnight_gap_does_not_leak_into_indicators` |
| 2 | Gap sensitivity of reference features | `test_structure_is_gap_invariant_while_reference_is_gap_sensitive` (−3%, 0, +3% gaps), `test_reference_sweep_and_break_semantics` (same candle moved by ±3% no longer sweeps) |
| 3 | Opening availability | `test_opening_availability_is_per_feature`, `test_two_session_context_and_availability_by_feature` |
| 4 | 12-bar contiguity | `test_twelve_contiguous_bars_required_and_hole_resets_state` (a hole or NaN bar blocks the window until 12 clean bars follow; bar-to-bar flags resume one bar after the hole) |
| 5 | Trend state initialisation | `test_trend_starts_nan_then_zero_and_follows_session_breaks` (NaN, then 0, BOS vs CHoCH transitions, no carry-over from a prior session ending at −1) |
| 6 | Missing candle rejection | `test_twelve_contiguous_bars_required_and_hole_resets_state`, `test_missing_current_candle` (`current_session_invalid`, empty features) |
| 7 | Prior-session validation | `test_prior_session_validation_blocks_reference_levels` (duplicate, special, incomplete prior sessions), `test_missing_prior_context` |
| 8 | Zero-range handling | `test_invalid_or_zero_prior_range_is_unavailable_never_zero_filled` (zero range, non-positive, NaN, infinite, inverted and missing levels) |
| 9 | Prefix invariance | `test_future_candles_excluded_and_prefix_invariant` (all 60 features and masks, tampered future prices), `test_six_bar_window_is_separate_and_default_is_unchanged`, `test_data_available_at_enforced` |
| 10 | Raw price correctness | `test_reference_levels_are_raw_prior_session_values_and_formulas` (levels equal the raw prior-session extremes; formulas match; the older session is not used), `test_overnight_stitching_and_original_today_preserved` |
| 11 | v1 regression | `test_v1_builder_unchanged` (75 columns, identical to the saved schema) |
| 12 | Registry and masks | `test_registry_matches_first_available_bar` (window 12 and 6), `test_registry_shape_and_versioning` (60 unique names, version, scopes), `test_design_c_availability_never_zero_fills`, `test_pseudo_valid_defaults_are_nan_and_unavailable` |

## 8. Unresolved risks and limitations

1. **Weekend special sessions are not recognised.** [M] The training-only data contains a 75-bar Saturday session (2025-02-01). The project calendar treats it as `non_trading_day`. For Monday 2025-02-03 the builder uses **Friday 2025-01-31** as the prior session (context dates 2025-01-30 and 2025-01-31), although the Saturday session intervened. So the overnight gap, the stitch and now `PDH`/`PDL`/`PDC` for that Monday refer to Friday, not to the most recent session. This is a Stage 1.1 calendar limitation that now also affects the reference levels. It needs an authoritative calendar (including special sessions) before dataset generation. It was not changed here.
2. **Holiday list dependency.** Unchanged from the validation report: without a complete holiday list, the first session after a holiday is refused (conservative).
3. **First hour has less structure information.** BOS, CHoCH, sweeps and `structure_trend` are unavailable until 10:15 (09:45 for the 6-bar experiment). The reference features partly cover this. Whether the 6-bar window is better is not decided.
4. **`structure_trend` = 0 dominates early in the day** (84.6% of days at 10:15). It is a genuine "no break yet" state, but a model will see a heavily one-sided value around 10:15.
5. **Rare events.** The breaks and sweeps occur in 1–2% of rows after the opening hour, so their value is uncertain and their count of positive samples is small.
6. **Stitched indicators remain.** `distance_to_high_12/36` and `rolling_range_12/36` still span the overnight boundary through the stitched series. They are gap-neutral and outside this task's scope, but their first-hour behaviour still needs review.
7. **Candle-close availability assumption.** Historical rows carry no `data_available_at`, so historical availability equals candle close. This is unchanged from the validation report.
8. **Older reports are stale.** `STAGE_1_2_V2_FEATURE_BUILDER_IMPLEMENTATION.md` (52 features), the Stage 1.3A validation report's feature counts and the opening-pattern report's statements about structure carry-over describe the previous behaviour. Their numerical findings were measured before this change and need re-measuring on the new feature set before dataset generation.
9. **No predictive claim.** All rates and correlations describe feature behaviour on one index over about 14 months of training-only data.

## 9. Confirmation

- No v2 dataset was created and no model was trained or evaluated.
- No validation or test data was read. The only raw data used was the first 20,000 rows, asserted to end before 2026-04-22 14:15 IST, opened read-only.
- No broker or API request was made, no scheduler was run, `.env` was not read or modified, and no package was installed.
- The v1 builder, the 75-feature schema, the model, raw candles and the processed dataset are unchanged (hashes above).
- Probe scripts (`design_c_redundancy.py` and earlier probes) are in the session folder and are not project files.
