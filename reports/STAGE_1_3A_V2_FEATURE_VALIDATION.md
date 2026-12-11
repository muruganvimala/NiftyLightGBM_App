# Stage 1.3A: v2 feature validation

## Decision

**FAIL for dataset generation at this stage.** The pipeline produces finite, fully masked rows in the small training-only sample, but opening-bar pattern semantics are suspect, a reliable exchange calendar and actual historical availability times have not been established, and the original audit crossed its permitted data boundary. Resolve and independently retest these issues before generating a dataset. This is a feature-quality decision, not a model-performance result.

**[M]** indicates a measured or code-inspected finding; **[R]** indicates a recommendation or interpretation. Rounded values are displayed below.

## Boundary incident and scope

- **[M] Boundary violation:** the original `v2val.py` read the first 30,000 raw candles through **2026-07-22 14:00 IST**. The previously verified v1 training partition ends at **2026-04-22 14:15 IST**, with validation ending on 2026-08-06. Therefore, the original sample included validation-period candles, contrary to the Stage 1.3A restriction. The earlier check against the *end* of validation did not enforce the *start* of validation. Its saved results were also loaded during inspection. These events cannot be undone. No test-period candles were intentionally read.
- **[M]** The earlier saved sample and the initial summary derived from it are **not used as evidence for the numerical feature findings below**. The replacement audit reads only the first **20,000** raw rows, from 2024-12-09 09:15 through **2026-01-05 11:55 IST**, strictly before the verified training cutoff. No processed dataset or model was loaded, no model was trained or evaluated, and no dataset was created.
- **[M]** The 20,000-row prefix contains 268 observed dates: 266 dates with 75 candles, 2025-10-21 with 17 candles, and 2026-01-05 with 33 candles because of the row cutoff. The latter is not evidence of an incomplete market session.
- **[M]** Fourteen complete sample dates were selected: eight spread through the prefix, the first observed complete days after three inferred holidays, and the first three complete dates after an incomplete date. The sample is deliberately small and non-random; dates are 2024-12-19, 2024-12-26, 2025-02-07, 2025-02-27, 2025-03-17, 2025-04-04, 2025-05-30, 2025-07-22, 2025-09-12, 2025-10-23, 2025-10-24, 2025-10-27, 2025-11-10, and 2026-01-01. Every date has 74 candidate decision stamps from 09:15 through 15:20.
- **[M]** Fourteen weekday dates with no rows anywhere in this prefix were *inferred* as holidays for this retrospective experiment. This is not an authoritative exchange calendar: a missing session may be an outage, and the inference uses information collected after earlier decision times. The special-session list was empty. These measurements do not certify a production calendar.
- **[M]** Observations were selected from raw candles without a `data_available_at` column. The default assumes availability at candle close. Thus the real-time availability and late-arrival behavior of these historical observations cannot be established by this audit.

### Saved files

- **[M]** Original completed generator output: `C:\Users\acer\.copilot\session-state\f498ee94-0670-428f-88cd-b2c0a59b19f0\files\v2val.pkl`. It includes validation-period sample results and is not a training-only artifact.
- **[M]** Original generator and initial descriptive analysis: `v2val.py`, `v2analyze.py`, `v2_analysis_output.txt`, and `v2_quality.csv` in the same session directory. The latter two also reflect the boundary-crossing sample.
- **[M]** Replacement training-only audit script and aggregate output: `train_only_feature_audit.py` and `train_only_feature_audit.txt` in the same session directory. They are session artifacts, not project data; the replacement stores its feature rows only in memory.
- **[R]** Do not reuse the original pickle or its derived quality CSV in a restricted train-only analysis. Session artifacts are not durable project deliverables and may expire.

## Variant coverage and numerical integrity [M]

All variants used the same 1,036 candidate timestamps. S2 = stitched two-session context; S2e = S2 with an empty holiday list; S4/S6 = stitched four/six-session context; U2 = unadjusted two-session context using an analysis-only replacement of the stitch function, with all other code unchanged.

| Variant | Available rows | Available dates | Unavailable reason, rows | NaN / inf among emitted features | Rows with incomplete mask |
|---|---:|---:|---|---|---:|
| S2 | 888 / 1,036 (85.7%) | 12 / 14 | session_incomplete: 148 | 0 / 0 | 0 |
| S2e | 666 / 1,036 (64.3%) | 9 / 14 | insufficient_history: 370 | 0 / 0 | 0 |
| S4 | 814 / 1,036 (78.6%) | 11 / 14 | session_incomplete: 222 | 0 / 0 | 0 |
| S6 | 814 / 1,036 (78.6%) | 11 / 14 | session_incomplete: 222 | 0 / 0 | 0 |
| U2 | 888 / 1,036 (85.7%) | 12 / 14 | session_incomplete: 148 | 0 / 0 | 0 |

**[M]** At **each of the 74 five-minute decision stamps**, S2 returned all 52 features for 12 of 14 sampled dates; the other two emitted no feature row. Thus coverage is 12/14 at 09:15, 09:20, and every five minutes through 15:20, inclusive. For emitted S2 rows, each individual feature was available in 888/888 rows. The unavailable rows must not be interpreted as zero-valued features.

**[M]** The infinity count is for returned values only: `compute_v2_feature_frame` converts infinities to NaN before masking, so this audit does **not** establish that no intermediate infinities occurred. A result can have status `available` with an incomplete feature mask on other inputs; consumers must check the mask, not just status.

**[R]** The sample overrepresents holiday and chain-break dates. Its percentages are not estimates of annual or production coverage. A 16-calendar-day input window was used; longer-context coverage can depend on that truncation and the calendar.

## Per-feature quality [M]

S2 emitted rows only, n = 888. Each feature has **0 returned NaNs and 0 returned infinities**. `unique` counts unrounded values, `top` is the frequency of the most common value after rounding to 12 decimals, and `z>6` counts observations more than six sample standard deviations from the sample mean. Quantiles and ranges are observed values, not validity limits. Ratios are fractions, not percentages.

| Feature | Unique | Top share | Median | p1 | p99 | Min | Max | z>6 |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| overnight_gap_pct | 12 | 0.0833 | 0.00105544 | -0.0139399 | 0.00292309 | -0.0139399 | 0.00292309 | 0 |
| bars_since_open | 74 | 0.0135 | 36.5 | 0 | 73 | 0 | 73 | 0 |
| minute_of_day | 74 | 0.0135 | 737.5 | 555 | 920 | 555 | 920 | 0 |
| day_of_week | 4 | 0.3333 | 3 | 0 | 4 | 0 | 4 | 0 |
| session_progress | 74 | 0.0135 | 0.486667 | 0 | 0.973333 | 0 | 0.973333 | 0 |
| candle_body_pct | 885 | 0.0045 | 0 | -0.00208348 | 0.00177587 | -0.00413749 | 0.00668810 | 2 |
| upper_wick_pct | 844 | 0.0507 | 0.000125340 | 0 | 0.000892618 | 0 | 0.00339471 | 2 |
| lower_wick_pct | 853 | 0.0405 | 0.000136851 | 0 | 0.00105273 | 0 | 0.00174164 | 2 |
| candle_range_pct | 888 | 0.0011 | 0.000621992 | 0.000225968 | 0.00327167 | 0.000177157 | 0.00668144 | 3 |
| is_bullish | 2 | 0.5023 | 0 | 0 | 1 | 0 | 1 | 0 |
| is_bearish | 2 | 0.5023 | 0 | 0 | 1 | 0 | 1 | 0 |
| consecutive_bullish | 10 | 0.5023 | 0 | 0 | 6 | 0 | 9 | 1 |
| consecutive_bearish | 9 | 0.5023 | 0 | 0 | 5 | 0 | 8 | 1 |
| inside_bar | 2 | 0.8727 | 0 | 0 | 1 | 0 | 1 | 0 |
| bullish_engulfing | 2 | 0.8131 | 0 | 0 | 1 | 0 | 1 | 0 |
| bearish_engulfing | 2 | 0.8086 | 0 | 0 | 1 | 0 | 1 | 0 |
| return_1 | 888 | 0.0011 | -0.000008759 | -0.00208904 | 0.00176258 | -0.00413749 | 0.00668810 | 2 |
| previous_candle_return | 888 | 0.0011 | -0.000001931 | -0.00208904 | 0.00176258 | -0.00413749 | 0.00668810 | 2 |
| return_3 | 888 | 0.0011 | 0.000004145 | -0.00310541 | 0.00276511 | -0.00723401 | 0.00831203 | 2 |
| return_6 | 888 | 0.0011 | -0.000013728 | -0.00450048 | 0.00427822 | -0.00732385 | 0.00894952 | 1 |
| return_12 | 888 | 0.0011 | -0.000092069 | -0.00623688 | 0.00707256 | -0.0107135 | 0.00925346 | 0 |
| return_24 | 888 | 0.0011 | -0.000143182 | -0.0100544 | 0.00655830 | -0.0118288 | 0.00709147 | 0 |
| close_to_ema_5 | 888 | 0.0011 | -0.000007180 | -0.00161837 | 0.00164177 | -0.00368278 | 0.00409017 | 2 |
| close_to_ema_9 | 888 | 0.0011 | 0.000002536 | -0.00254422 | 0.00226128 | -0.00494507 | 0.00482219 | 1 |
| close_to_ema_20 | 888 | 0.0011 | 0.000008219 | -0.00426198 | 0.00352347 | -0.00616799 | 0.00612914 | 0 |
| close_to_ema_50 | 888 | 0.0011 | 0.000093669 | -0.00675402 | 0.00439937 | -0.00855015 | 0.00650986 | 0 |
| macd_pct | 888 | 0.0011 | -0.000022631 | -0.00239970 | 0.00164387 | -0.00293078 | 0.00186187 | 0 |
| macd_signal_pct | 888 | 0.0011 | -0.000014503 | -0.00219126 | 0.00135350 | -0.00258275 | 0.00151374 | 0 |
| macd_histogram_pct | 888 | 0.0011 | -0.000015332 | -0.000554746 | 0.000637584 | -0.000769786 | 0.00106539 | 0 |
| rsi_7 | 887 | 0.0023 | 49.7365 | 19.9173 | 84.9427 | 7.14876 | 91.6586 | 0 |
| rsi_14 | 887 | 0.0023 | 49.7739 | 25.9037 | 77.0018 | 13.6757 | 84.1510 | 0 |
| atr_pct | 888 | 0.0011 | 0.000736542 | 0.000362444 | 0.00151257 | 0.000341028 | 0.00159278 | 0 |
| bollinger_width | 888 | 0.0011 | 0.00261783 | 0.000859166 | 0.0156715 | 0.000681517 | 0.0173280 | 0 |
| bollinger_percent_b | 888 | 0.0011 | 0.504926 | -0.170185 | 1.11059 | -0.521297 | 1.41709 | 0 |
| adx_14 | 888 | 0.0011 | 22.8216 | 11.3325 | 46.8529 | 9.50136 | 52.0654 | 0 |
| distance_to_high_12 | 884 | 0.0023 | -0.00110799 | -0.00727955 | -0.000035645 | -0.0117490 | 0 | 3 |
| distance_to_low_12 | 886 | 0.0023 | 0.00101294 | 0.000015585 | 0.00766867 | 0 | 0.00979541 | 0 |
| rolling_range_12 | 888 | 0.0011 | 0.00238986 | 0.000834152 | 0.0101026 | 0.000575312 | 0.0119323 | 0 |
| distance_to_high_36 | 878 | 0.0023 | -0.00191450 | -0.0111176 | -0.000062018 | -0.0129862 | -0.000009765 | 0 |
| distance_to_low_36 | 880 | 0.0023 | 0.00189584 | 0.000043113 | 0.00847258 | 0.000002110 | 0.0101101 | 0 |
| rolling_range_36 | 883 | 0.0023 | 0.00477159 | 0.00135279 | 0.0128852 | 0.00129000 | 0.0131832 | 0 |
| higher_high | 2 | 0.5068 | 0 | 0 | 1 | 0 | 1 | 0 |
| higher_low | 2 | 0.5045 | 1 | 0 | 1 | 0 | 1 | 0 |
| lower_high | 2 | 0.5034 | 1 | 0 | 1 | 0 | 1 | 0 |
| lower_low | 2 | 0.5068 | 0 | 0 | 1 | 0 | 1 | 0 |
| structure_trend | 2 | 0.5090 | 1 | -1 | 1 | -1 | 1 | 0 |
| bullish_bos | 2 | 0.9550 | 0 | 0 | 1 | 0 | 1 | 0 |
| bearish_bos | 2 | 0.9572 | 0 | 0 | 1 | 0 | 1 | 0 |
| bullish_choch | 2 | 0.9797 | 0 | 0 | 1 | 0 | 1 | 18 |
| bearish_choch | 2 | 0.9775 | 0 | 0 | 1 | 0 | 1 | 20 |
| liquidity_sweep_high | 2 | 0.9189 | 0 | 0 | 1 | 0 | 1 | 0 |
| liquidity_sweep_low | 2 | 0.9257 | 0 | 0 | 1 | 0 | 1 | 0 |

**[M]** No feature was constant across the emitted rows of any variant. With a >95% modal-share definition, S2 near-constant flags were `bullish_bos`, `bearish_bos`, `bullish_choch`, and `bearish_choch`; they are rare binary events, not necessarily useless features. Their large z-score counts are a consequence of rarity, not evidence of bad ticks. Bollinger %B can legitimately be outside [0, 1].

**[R]** Investigate extreme raw observations and feed quality before clipping or discarding them. The 12-day sample cannot establish population tails or per-slot distributions reliably.

## Time-of-day distributions [M]

S2 medians; band counts are 156, 252, 192, and 288 respectively. Each includes the same 12 available dates.

| Feature | 09:15-10:15 | 10:20-12:00 | 12:05-13:15 | 13:20-15:20 |
|---|---:|---:|---:|---:|
| candle_range_pct | 0.000996 | 0.000620 | 0.000519 | 0.000565 |
| return_1 | -0.000088 | 0.000014 | 0.000018 | -0.000020 |
| return_12 | 0.000429 | 0.000249 | -0.000296 | -0.000142 |
| atr_pct | 0.000964 | 0.000807 | 0.000636 | 0.000627 |
| rolling_range_12 | 0.004887 | 0.002645 | 0.001947 | 0.002046 |
| close_to_ema_50 | 0.000426 | 0.000378 | -0.000143 | -0.000028 |
| rsi_14 | 51.6253 | 50.8421 | 48.7345 | 49.4720 |
| adx_14 | 26.1839 | 26.4884 | 21.0386 | 19.1767 |

**[M]** `return_1` sample standard deviations by those bands are 0.001114, 0.000517, 0.000409 and 0.000499. These are descriptive statistics on dependent, repeated intraday observations, not evidence of predictive power.

## Correlation and redundancy [M]

On the 888 S2 rows, Spearman |rho| is at least 0.90 for 22 pairs, at least 0.95 for 9, and at least 0.99 for 7. Values below are sample correlations, not causal relationships.

| Pair | Spearman rho |
|---|---:|
| bars_since_open / minute_of_day | 1.0000 |
| bars_since_open / session_progress | 1.0000 |
| minute_of_day / session_progress | 1.0000 |
| candle_body_pct / return_1 | 0.9968 |
| higher_low / lower_low | -0.9955 |
| higher_high / lower_high | -0.9933 |
| is_bullish / is_bearish | -0.9910 |
| close_to_ema_20 / rsi_14 | 0.9608 |
| rsi_7 / bollinger_percent_b | 0.9525 |

**[M]** The three clock features are exact affine transformations on the regular five-minute grid, not identical numerical columns. The negatively correlated directional flags are not strict complements when values tie. The strong candle-body/return correlation is not proof of equality, particularly around session boundaries.

**[R]** Consider retaining one clock feature. Treat the other correlated pairs as candidates for later train-only feature selection, not automatic removals; ties, gaps, nonlinearity and predictive contributions matter. Do not change the production schema.

## Overnight stitching and context comparisons

**[M]** Across the 12 available sample days, median absolute overnight gap was 0.0019043 and the largest was 0.0139399 (1.394%). The largest sampled gap was on 2024-12-19. At that day's 09:15 stamp:

| Measurement | Stitched S2 | Unadjusted U2 |
|---|---:|---:|
| overnight_gap_pct | -0.0139399 | -0.0139399 |
| return_1 | 0.00177576 | -0.01218888 |
| atr_pct | 0.00111924 | 0.00175814 |

**[M]** On all 888 common S2/U2 rows, mean absolute differences were 0.00003804 for `return_1`, 0.00045726 for `return_12`, 0.00090038 for `close_to_ema_50`, 3.60182 RSI points, and 4.04735 ADX points. `structure_trend` differed on 55 rows. Fourteen of 52 features differed by less than 1e-9 everywhere. These results demonstrate that stitching materially changes feature semantics; they do not prove either variant is more predictive.

**[M]** S2 versus S4 and S2 versus S6 each had 814 common rows. For S2/S4, mean absolute difference was 0.000000921 for `close_to_ema_50`, 0.00016248 RSI points, and 0.00127354 ADX points. S2/S6 differences were 0.000000920, 0.00016248, and 0.00127357 respectively. In each comparison 44 of 52 features differed by less than 1e-9 everywhere. Availability was 888 versus 814 rows on this sample; this is not an estimate of the full-history coverage cost.

**[R]** Two sessions give similar values to longer contexts in this small sample, but neither closeness nor a low EMA seed weight guarantees equivalence in rare market conditions. Independently validate longer contexts with an authoritative calendar and sufficient lookback.

## Patterns, chain breaks, and determinism

**[M] Opening-pattern concern.** Stitching makes the adjusted prior close equal today's opening price. On the 12 sampled 09:15 bars, `bullish_engulfing` was 1 on 6, `bearish_engulfing` on 4, and `inside_bar` on 0. At 09:20 the corresponding counts were 1, 2 and 2. The engulfing code compares against the *adjusted* previous candle and does not require the prior candle to have the opposite direction. This is a potential semantic defect for a conventional engulfing-pattern interpretation; it also exists in the reused v1-style formula. The stitched boundary can mechanically affect first-bar comparisons. It is not evidence of future leakage.

**[M]** Across 888 S2 rows, no consecutive bullish/bearish counter exceeded `bars_since_open + 1`; the observed maxima were 9 and 8. `structure_trend` and BOS/CHoCH state are carried across the stitched context, unlike the session-reset consecutive counters. This is a design choice that needs explicit acceptance.

**[M]** In an in-memory training-only experiment, removing 2025-06-09 11:00 gave `available` at 10:55, `current_session_invalid` at 11:05 and 15:20, `session_incomplete` at the opens on June 10 and 11, and `available` again on June 12. The input file was not modified.

**[M]** On 12 sampled training-only timestamps, repeated calculation, prefix-only calculation and modification of later OHLC values each produced 0 feature-row mismatches; there were 0 incomplete masks. This is a finite sample check, not a proof for all inputs. The existing offline `tests.test_feature_builder_v2` and `tests.test_session_context` suites passed **31/31** tests, including synthetic late availability, missing candles and session boundaries.

## Required follow-up [R]

1. Establish and version an authoritative exchange holiday/special-session calendar; distinguish holidays from absent feed data. Verify recovery and input lookback at holiday clusters.
2. Decide and document the intended meaning of first-bar inside/engulfing and structure patterns. Fix and test any approved v2 semantic changes separately, including opposite-direction and equality edge cases; do not silently alter v1.
3. Validate historical observation availability or explicitly document and approve the candle-close availability assumption. Test late current and context candles in an end-to-end train/serve path.
4. Repeat the feature audit on a larger, predeclared **training-only** sample, with an explicit training-start/validation-start boundary assertion. Preserve the untouched validation and test partitions. Inspect intermediate non-finite values and verify full masks at consumption.
5. Recheck prefix invariance, gap/holiday chain behavior, longer-context sensitivity and opening features after any changes. Review sampled outliers before making decisions about cleaning or feature reduction.

No broker/API requests, scheduler, model retraining, production code changes, schema changes, or data-file writes were performed for this report. `.env` was not read.
