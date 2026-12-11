# Independent Verification of the LightGBM Interpretation Report

Target: `reports/WHAT_LIGHTGBM_LEARNED_FROM_HISTORICAL_DATA.md` (not edited). Date: 2026-12-10.

**[M]** = measured in this verification. **[I]** = interpretation.

## 0. Method and data-access limits

- Model, schema and importances come from the saved bundle `models/nifty_lightgbm.joblib` via the LightGBM `Booster` (`feature_importance`, `trees_to_dataframe`, `predict(pred_contrib=True)`).
- Data: `pd.read_csv(data/processed/nifty_ml_dataset.csv, nrows=10245)`. This parses only the first 10,245 rows, the last being the final validation row (`2026-08-06 13:25 IST`; printed by the script). The row cut comes from the saved split logic in `src/training/train.py::chronological_split`: 70%/85% of 12,055 rows, with one sample purged on each side of a boundary. File order was asserted to be strictly increasing and duplicate-free. Rows after 13:25 on 2026-08-06 were never parsed, and no test row was used in any statistic below.
- Limitation: the total of 12,055 rows is taken from the training report's `total_samples`. The file is not read past row 10,245, so I did not independently count its rows.
- The warm-up experiment used the first 8,000 rows of `data/raw/nifty_5min.csv` (last row 2025-05-15, inside the train period).
- Test-partition metrics cannot be checked under the constraints. Every test-derived statement in the original report is `NOT VERIFIED`.
- No retraining, no writes to production files, no `.env` read, no network or broker calls, no packages installed. Helper scripts and CSVs are session files, outside the project.

## 1. Comparison table

| # | Finding | Original report | Independently reproduced | Status |
|---|---|---|---|---|
| 1 | Feature count and names | 75 (bundle = schema) | 75. Bundle = schema = booster = dataset columns (same order) | VERIFIED |
| 2 | Trees / best iteration | 138 trees, iteration 46 | 138 trees = 46 × 3 classes; `best_iteration_` 46 | VERIFIED |
| 3 | Total gain / splits | about 27,830 / 4,140 | 27,829.32 / 4,140. `trees_to_dataframe` gives the same sums | VERIFIED |
| 4 | Splits per class | 1,380 each | 1,380 / 1,380 / 1,380 | VERIFIED |
| 5 | Class gain share | DOWN 28.4%, SIDE 38.6%, UP 32.9% | 7,910.26 / 10,753.57 / 9,165.49 = 28.42 / 38.64 / 32.93% | VERIFIED |
| 6 | 75-row gain/split importance table (71 rows listed plus 5 zero rows) | Section 2 | Gain, gain %, splits, split % and gain rank match for all 71 listed rows (to the printed 2 decimals). The 5 omitted rows are the zero-gain features | VERIFIED |
| 7 | `models/nifty_feature_importance.csv` equals the booster | Matches | Max abs difference 0.0 (gain and split) | VERIFIED |
| 8 | Top-20 gain share | 69.8% | 69.80% | VERIFIED |
| 9 | 7 volatility/range features share | 34.2% | 34.15% | VERIFIED |
| 10 | ATR pair share and its SIDEWAYS portion | 20.1%; 70.5% of ATR gain in SIDEWAYS trees | 20.09%; 70.48% (SIDE 3,940.4 of 5,590.4) | VERIFIED |
| 11 | Zero-gain / zero-split features | `is_bullish, is_bearish, higher_low, bearish_choch, bullish_choch` | Same five. They are the only features with zero gain or zero splits | VERIFIED |
| 12 | "Under 0.1% of gain, at most 4 splits": ema_9, structure_trend, lower_low, inside_bar, liquidity_sweep_low, bullish_bos, bearish_bos | All seven have gain < 0.1% and ≤ 4 splits | True, but the group is incomplete: `bullish_engulfing` (5 splits) and `higher_high` (5 splits) are also below 0.1% of gain | VERIFIED, incomplete |
| 13 | Per-class gain table (7a), 9 features | Values listed | 8 of 9 rows identical. `candle_range` DOWN: report 102, reproduced 101 (rounding difference only) | DIFFERENT (immaterial) |
| 14 | Price-level group gain | 6.2% | 6.22% | VERIFIED |
| 15 | Thresholds: n, min / median / max, highest-gain threshold, class, train percentile for the top-20 features | Section 6 table | All 20 rows reproduce (threshold within 2%, class exact, percentile within 1 pt). Examples: atr_pct 0.000717, gain 165.12, SIDEWAYS, 38.2th; atr_14 17.678, SIDEWAYS, 37.4th; minute_of_day 882.5, UP, 68.0th; adx_14 44.70, UP, 93.7th; bollinger_width 0.001551, SIDEWAYS, 13.7th | VERIFIED |
| 16 | ATR quintile class shares (train) | Q1 51.1% SIDEWAYS ... Q5 19.5% | Q1 24.82 / 51.13 / 24.05; Q2 30.59 / 39.83 / 29.58; Q3 34.80 / 32.25 / 32.96; Q4 35.33 / 29.76 / 34.91; Q5 38.39 / 19.49 / 42.12 (DOWN / SIDE / UP, %) | VERIFIED |
| 17 | `previous_candle_return` quintiles | DOWN 30.1% (Q3) to 36.1% (Q5); UP highest 36.8% in Q1 | 30.11 (Q3) to 36.08 (Q5); UP 36.85 in Q1 | VERIFIED |
| 18 | "By time slot, class shares stay within 29.7–35.9%, so `minute_of_day` carries little direct class information" | 29.7–35.9% | 25 slots of 337–338 samples each: **18.4%–43.0%** (e.g. 15:05 UP 18.4%, 15:15 SIDEWAYS 43.0%, 13:55 DOWN 41.4%). Binomial noise per cell has SD about 2.6 pts, so part of the spread is sampling noise, but the stated range is wrong | DIFFERENT |
| 19 | Pairs with \|Spearman\| ≥ 0.95 (train) | 125 | 125 | VERIFIED |
| 20 | Price-level group of 15, \|ρ\| 0.996–1.000 | as stated | min 0.9959, max 0.99995 | VERIFIED |
| 21 | "Exact duplicates (ρ = 1.000)": return_k/roc_k (k = 3, 6, 12); candle_body/candle_body_pct; minute_of_day/session_progress; distance_to_high_k/resistance_k; distance_to_low_k/support_k | all called exact | **Value-identical** (allclose): return_k/roc_k (×3), distance_to_low_k/support_k (×2) only. `candle_body`/`candle_body_pct` ρ = 0.9997, not identical. `minute_of_day`/`session_progress` ρ = 1.0 (rank-identical, linear, not value-identical). `distance_to_high_k`/`resistance_k` ρ = −1.0 (rank-reversed, not identical) | DIFFERENT (overstated) |
| 22 | Specific near-duplicate ρ values | atr 0.992, range 0.996, return_1/body_pct 0.997, bull/bear 0.994, HH/LH 0.996, HL/LL 0.995, rsi_7/%b 0.965, ema9/rsi7 0.955, ema20/rsi14 0.953, macd/signal 0.950 | 0.9918, 0.9963, 0.9966, −0.9943, −0.9957, −0.9946, 0.9648, 0.9552, 0.9531, 0.9502. Several are negative, which the report omits (is_bullish/is_bearish, HH/LH, HL/LL) | VERIFIED (sign omitted) |
| 23 | `is_bullish + is_bearish == 1` | 99.7% of rows | 99.72% | VERIFIED |
| 24 | Rare binaries in train | CHoCH 1.7–1.8%, BOS 6.0 / 6.3% | bearish_choch 1.78, bullish_choch 1.65, bullish_bos 6.01, bearish_bos 6.33 | VERIFIED |
| 25 | SHAP is on the log-odds (raw score) scale | base about −1.1 | `pred_contrib` shape (2000, 228) = 3 × (75 + 1). Row sums equal `raw_score` (max error 2.7e-15), softmax of raw equals `predict_proba` (error 0.0), base means −1.1091 / −1.1147 / −1.1114 | VERIFIED |
| 26 | Mean \|SHAP\| top features (2,000 train rows) | atr_pct 0.029 / 0.107 / 0.027; atr_14 0.045 / 0.081 / 0.022; others | Reproduced with `train.sample(2000, random_state=42)`: atr_pct 0.030 / 0.109 / 0.026; atr_14 0.046 / 0.083 / 0.022. minute_of_day, rolling_range_36, previous_candle_return, bollinger_width, candle_range_pct, rolling_range_12, candle_range match; others differ by ≤ 0.002. Feature ranking is the same. The original sampling procedure is not documented, so exact equality is not demonstrable | VERIFIED (qualitative); minor numeric differences |
| 27 | SHAP value–feature Spearman signs | listed | All signs and ordering reproduce. Magnitude differences up to 0.06: close_to_ema_5 DOWN 0.44 vs 0.39; previous_candle_return SIDE 0.29 vs 0.22; bollinger_width UP 0.03 vs 0.09; candle_range SIDE −0.51 vs −0.54. Sample-dependent | VERIFIED (qualitative) |
| 28 | "Typical SHAP magnitudes are 0.01–0.1 log-odds" | stated | Mean \|SHAP\| of the top ~12 features is 0.005–0.109 per class. Across all 450,000 sample×class×feature cells, the median \|SHAP\| is 0.0013, the 99th percentile 0.057 and the maximum 0.302 | DIFFERENT (needs qualification) |
| 29 | "Complete SHAP table is in the session files" | cited | Not in the project and not reproducible by a reader | NOT REPRODUCIBLE |
| 30 | Split sizes and dates | train 8,437 (→ 2026-04-22 14:15), validation 1,806 (→ 2026-08-06 13:25) | 8,437 and 1,806; same first and last timestamps | VERIFIED |
| 31 | "My slice had 1,808 validation rows against the report's 1,806" | statement in Section 8 | Applying the saved split logic gives exactly 1,806. The 1,808 figure was an error in the earlier analysis | DIFFERENT (statement wrong) |
| 32 | Train / validation accuracy | 59.6% / 36.8% | 59.58% / 36.77% | VERIFIED |
| 33 | Validation log-loss, balanced accuracy, macro-F1 | 1.0882 / 36.76% / 0.366 | 1.0882 / 36.76% / 0.3661 | VERIFIED |
| 34 | Validation predicted class share vs actual | UP predicted 40.5% vs 33.7% actual | predicted 31.51 / 28.02 / 40.48%; actual 34.88 / 31.45 / 33.67% | VERIFIED |
| 35 | Top-class probability, validation and train | median 0.385 (p5–p95 0.348–0.475); train median 0.396 | validation 0.3854 (0.3481–0.4746); train 0.3957 (0.3483–0.5119) | VERIFIED |
| 36 | Per-class performance on validation | not given | recall 0.322 / 0.340 / 0.441; precision 0.357 / 0.381 / 0.367 (DOWN / SIDE / UP); matches the training report's validation block | [M] new |
| 37 | Training window 13:20–15:20, 25 slots | stated | `minute_of_day` 800–920; 25 distinct slots; decision times 13:20–15:20 in both train and validation | VERIFIED |
| 38 | "410 days in train+validation, about 25 rows/day" | stated | **411** distinct days (the last, 2026-08-06, holds only 2 rows because the validation cut falls mid-day). Rows per day: mean 24.93, median 25, max 25, min 2. Aside from that day, three other days are short (22–23 rows: 2026-08-03, 08-04, 08-05) | DIFFERENT (minor) |
| 39 | All days start at 13:20 | implied | 411 of 411 days have first decision candle 13:20 | VERIFIED |
| 40 | `ema_50` causes the 13:20 start | stated | On a full 75-bar day (2025-02-03) from the raw candles, `ema_50` and `close_to_ema_50` first become valid at bar index 49, which is 09:15 + 49×5 min = 13:20. All features valid together: 13:20. With the two `ema_50` columns removed the first valid bar is 12:10 | VERIFIED |
| 41 | Other warm-up requirements | not stated | None longer than `ema_50`. Next: the seven 36-bar features (rolling_range_36, rolling_support/resistance_36, distance_to_high/low/support/resistance_36) at index 35 (12:10); macd_signal and macd_histogram at 33; adx_14 at 26. No feature never becomes valid | VERIFIED [M] new |
| 42 | Test metrics, per-class test results, baselines, test confusion matrix, ±2.3-point interval, "4.4-point lead", "DOWN below chance on test" | Sections 8 and 11 | Cannot be checked without the test partition | NOT VERIFIED |
| 43 | Missing-interval counts (281 total, 58 on 2025-10-21) | Section 10 | Not examined here | NOT VERIFIED |
| 44 | "Redundancy splits importance: return_3 gain 901.8 vs roc_3 165.2" | stated | Gains reproduce (901.79 and 165.23). The causal wording ("splits importance") is an interpretation | VERIFIED [M]; [I] untested |
| 45 | "A reduced set of ~40–45 non-duplicate features would perform about the same" | [I] | Not tested | NOT VERIFIED |

## 2. Corrected / confirmed measured results

### 2.1 Volatility findings (all reproduce)

- ATR features: `atr_pct` 11.20% and `atr_14` 8.89% of gain; ranks 1 and 2.
- Seven volatility/range features: 34.15% of gain.
- 70.5% of the two ATR features' gain is in SIDEWAYS-class trees.
- SIDEWAYS share by train ATR quintile: 51.13 → 39.83 → 32.25 → 29.76 → 19.49%. The base rate is 34.49%.
- SHAP direction: for `atr_pct`, ρ(value, SHAP) is DOWN +0.87, SIDEWAYS −0.94, UP +0.85. For `atr_14` it is +0.79 / −0.91 / +0.90. Higher volatility raises DOWN and UP scores and lowers SIDEWAYS.
- [I] The SIDEWAYS label is defined by a fixed |next return| ≤ 0.0002, so a volatility-to-SIDEWAYS link is expected mechanically. It is persistence of volatility, not directional skill. Not tested for causality.

### 2.2 Corrected importance ranking

The ranking in the original is exact. Top 20 by gain (gain, % of total, splits):

| # | Feature | Gain | % | Splits |
|---|---|---|---|---|
| 1 | atr_pct | 3116.54 | 11.20 | 173 |
| 2 | atr_14 | 2473.87 | 8.89 | 156 |
| 3 | minute_of_day | 1177.96 | 4.23 | 202 |
| 4 | previous_candle_return | 1031.74 | 3.71 | 185 |
| 5 | lower_wick | 987.27 | 3.55 | 181 |
| 6 | rolling_range_36 | 944.22 | 3.39 | 135 |
| 7 | return_3 | 901.79 | 3.24 | 162 |
| 8 | upper_wick | 888.64 | 3.19 | 153 |
| 9 | candle_range_pct | 867.72 | 3.12 | 103 |
| 10 | bollinger_width | 832.38 | 2.99 | 113 |
| 11 | distance_to_low_12 | 827.70 | 2.97 | 140 |
| 12 | adx_14 | 816.04 | 2.93 | 146 |
| 13 | candle_range | 673.32 | 2.42 | 92 |
| 14 | return_6 | 638.46 | 2.29 | 120 |
| 15 | macd_histogram | 595.89 | 2.14 | 109 |
| 16 | rolling_range_12 | 594.51 | 2.14 | 103 |
| 17 | close_to_ema_5 | 549.32 | 1.97 | 93 |
| 18 | candle_body | 534.63 | 1.92 | 98 |
| 19 | roc_24 | 493.46 | 1.77 | 92 |
| 20 | distance_to_low_36 | 479.18 | 1.72 | 87 |

Total gain 27,829.32; total splits 4,140. Split-count ranking: `minute_of_day` is first (202 splits), above `atr_pct` (173).

### 2.3 Class-specific findings

- Gain by class: SIDEWAYS 38.64%, UP 32.93%, DOWN 28.42%.
- SIDEWAYS trees are dominated by ATR (atr_pct 2,305, atr_14 1,636).
- UP trees lean on range and wick features: candle_range_pct 520, candle_range 408, upper_wick 457, minute_of_day 546.
- DOWN gain is spread out: atr_14 475, atr_pct 352, adx_14 351, return_3 359.
- Validation per class (train-period model, [M]):

| Class | Recall | Precision |
|---|---|---|
| DOWN | 0.322 | 0.357 |
| SIDEWAYS | 0.340 | 0.381 |
| UP | 0.441 | 0.367 |

  Validation confusion (rows actual DOWN / SIDE / UP; columns predicted): [203, 154, 273], [185, 193, 190], [181, 159, 268].
- Training accuracy by class is 0.536 / 0.638 / 0.612 recall. This confirms the overfit gap of about 23 points (59.58% vs 36.77%).
- [I] On validation, SIDEWAYS is not the best-predicted class (recall 0.340, precision 0.381, F1 about 0.36). UP recall is highest (0.441), while the model over-predicts UP (40.5% of predictions vs 33.7% actual). The original report's "SIDEWAYS is the only class clearly above chance" rests on test numbers that are `NOT VERIFIED`. On the validation partition, all three classes are only modestly above 33%, and no class stands out as robust.

## 3. Discrepancies and limitations

1. Time-slot claim wrong (row 18). Measured 18.4–43.0%, not 29.7–35.9%. The conclusion "little direct class information" is unsupported; per-slot samples are only about 337 each, so noise is large and no significance test was run.
2. "Exact duplicate" overstated (row 21). Only five pairs are value-identical. Three others are linear or rank-equivalent (ρ = 1 or −1) but not identical, and `candle_body`/`candle_body_pct` is 0.9997.
3. 1,808 vs 1,806 validation rows (row 31). Corrected: 1,806.
4. Day count 410 → 411 (row 38), including a one-day partial at the validation edge.
5. SHAP sampling unspecified (rows 26–29). The values depend on the sample drawn. Reproduced with `DataFrame.sample(2000, random_state=42)`; differences are small and ranking and signs are unchanged. The saved SHAP table was not shipped with the project.
6. "Typical magnitude 0.01–0.1" applies to top-feature means, not the overall distribution (row 28).
7. Gain and split importance reproduce exactly. They remain training-set loss-reduction counts, not evidence of out-of-sample predictive value or causality.
8. Spearman co-movement across price-level features is partly inflated by the shared trend. The grouping is correct, but "no separate information" is an [I].
9. The 13:20 window finding rests on `ema_50` (index 49). The experiment used a single full raw-candle day, with all 411 days of the dataset confirming the first candle at 13:20.
10. Test-partition statements cannot be verified under the constraints.
11. Spearman and quintile results were computed on the training partition only. Validation-period behaviour was not examined for these relationships (not requested).

## 4. Statements in the original report to remove or qualify

| Location | Action |
|---|---|
| Section 7c: "By time slot, class shares stay within 29.7–35.9%, so `minute_of_day` carries little direct class information." | Remove. Replace with: per-slot shares range 18.4–43.0% (n ≈ 337 per slot); not tested for significance. |
| Section 8, overfitting bullet: "my slice has 1,808 rows against the report's 1,806" | Remove. The saved split logic gives 1,806. |
| Section 1: "410 days" | Correct to 411 (last day has only 2 rows). |
| Section 9: "Exact duplicates (ρ = 1.000)" list | Qualify. Value-identical: return_k/roc_k (3 pairs), distance_to_low_k/support_k (2 pairs). `candle_body`/`candle_body_pct` ρ = 0.9997; `minute_of_day`/`session_progress` linear; `distance_to_high_k`/`resistance_k` ρ = −1. |
| Section 9: negative near-duplicate correlations (bull/bear, HH/LH, HL/LL) | Add the sign. |
| Section 7a: `candle_range` DOWN = 102 | Change to 101 (rounding). |
| Sections 7b, 10: "Typical SHAP magnitudes are 0.01–0.1 log-odds" | Qualify: top-feature means are 0.01–0.11; median \|SHAP\| across all cells is 0.0013, p99 0.057, max 0.302. |
| Section 7b: "The complete table is in the session files" | Remove, or ship the table in the project. |
| SHAP numbers and ρ values | Note that they depend on the 2,000-row sample and may differ by ≤ 0.002 (mean \|SHAP\|) and ≤ 0.06 (ρ). |
| Section 4: list of "nearly unused" features | Add `bullish_engulfing` and `higher_high` (also below 0.1% of gain, 5 splits). |
| Section 8 and Section 11, all test-derived statements ("SIDEWAYS the only class clearly above chance", "DOWN below chance", "4.4-point lead", ±2.3 interval, baselines) | Mark as unverified and sourced from the stored training report. The first two are also not supported by the validation per-class results. |
| Section 10: "281 recorded missing intervals (58 on 2025-10-21)" | Mark as not verified in this audit. |
| Section 9: "A reduced set of ~40–45 non-duplicate features would perform about the same" | Keep as a flagged hypothesis only. Not tested. |
| Section 11 bottom line "mainly learned a volatility-to-SIDEWAYS relationship" | The measured parts reproduce (gain share, quintiles, SHAP direction). The "DOWN below chance, UP marginally above" part rests on test numbers; on validation UP recall is 0.441, DOWN 0.322, SIDEWAYS 0.340. |

## 5. Summary

- Reproduced exactly: model structure, all 75 importances, per-class gain splits, thresholds, ATR quintiles, redundancy counts, train and validation accuracy, and the training-window and `ema_50` warm-up explanation.
- Reproduced approximately: SHAP magnitudes and correlations (sample-dependent).
- Different: the time-slot range, exact-duplicate wording, the 1,808 row-count error, the day count, one table cell, and the SHAP magnitude statement.
- Not verified: all test-partition results and the missing-interval counts.

Nothing in the project was modified other than creating this report.
