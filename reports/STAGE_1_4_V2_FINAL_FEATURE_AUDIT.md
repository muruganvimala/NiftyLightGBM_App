# Stage 1.4: final V2 feature audit

## Decision

**Not yet cleared for production or unrestricted dataset generation.** The three
confirmed correctness defects below have been corrected and tested. The 60
features can be retained as a research baseline, with per-feature masks, but a
future dataset job must enforce the same context and decision-time gates,
persist its configuration, and resolve the limitations in section 8. This
audit does not select a model or a structure-window winner.

## 1. Scope and data boundary

The existing v1 split is chronological. The verified training end is
**2026-04-22 14:15 IST**; validation starts **2026-04-22 14:30 IST** and the
test period starts **2026-08-06 13:40 IST**. These boundaries were inspected
in the existing split implementation and prior verification reports before
opening candle data. The split is a v1 sample split, not a newly created v2
partition; it must not be reinterpreted as a v2 performance estimate.

The only historical candle data parsed was the already approved first **20,000
raw rows**, 2024-12-09 09:15 through **2026-01-05 11:55 IST**. An assertion
checked that timestamps are strictly ordered, unique and all before the
training cutoff. The report's numerical feature analysis used only 262
calendar-accepted complete decision days within the verified calendar:
**19,388 decisions** from 09:15 through 15:20, inclusive. Two earliest dates
were refused for missing calendar coverage of earlier context; three were
refused due to the Muhurat session in the strict context chain; the partial
2026-01-05 date was outside coverage and not built. The sample is not a
representative estimate of future performance.

For efficiency, feature rows were computed in memory, one accepted session at a
time, from its two prior complete sessions and that session's prefix. Nothing
was saved as a dataset. **24** single-decision builds at opening, 09:45, 10:15
and 15:20, over six days, matched the corresponding vectorised values and masks
exactly. Synthetic tests separately check prefix invariance, future tampering,
late arrivals and gaps. Historical candles have no availability timestamps:
the builder assumes availability at candle close. This assumption is not proof
of real historical arrival times.

The older Stage 1.3A validation report explicitly documents an earlier
boundary-crossing run. Its contaminated results were **not** used here.
Synthetic offline tests that exercise partitioning use synthetic rows; no
actual validation or test partition was opened in this task.

## 2. Feature registry and definitions

The existing `v2_session_context_structure_c` registry has **60 unique
features**, all numerical: continuous ratios or indicators, integer-valued
clock/counts, binary 0/1 flags, and `structure_trend` in {-1, 0, 1}.
Outputs are floating-point-compatible, with NaN for unavailable values and a
separate Boolean mask. Names and version are unchanged by this audit.

`t` below is the **start stamp** of the completed decision candle, not its
close time. Ratios are fractions. Context features use two validated complete
prior sessions plus today's prefix, with constant additive stitching at each
overnight boundary. Session-only features never compare with yesterday.

| Family | Features and implemented definition | Earliest valid stamp given valid two-session context |
|---|---|---|
| Clock/session (5) | `overnight_gap_pct` = today's raw open / prior raw close - 1; `bars_since_open` = zero-based bar count; `minute_of_day`; `day_of_week` = Monday 0; `session_progress` = minutes since 09:15 / 375 | 09:15 |
| Candle geometry (6) | `candle_body_pct` = (close-open)/open; `upper_wick_pct` = (high-max(open,close))/close; `lower_wick_pct` = (min(open,close)-low)/close; `candle_range_pct` = (high-low)/close; `is_bullish` and `is_bearish` compare close with open, with both false for a doji | 09:15 |
| Runs (2) | `consecutive_bullish`, `consecutive_bearish`: current same-direction run length, reset at the open and on other candle types | 09:15 |
| Two-bar patterns (3) | `inside_bar`: current high <= prior high and low >= prior low; `bullish_engulfing` / `bearish_engulfing`: opposite prior body direction, current body encloses prior body, equal body boundaries accepted | 09:20, contiguous same-session predecessor |
| Returns (6) | `return_1`, `return_3`, `return_6`, `return_12`, `return_24` = stitched close / close k bars ago - 1; `previous_candle_return` is the preceding one-bar close return | 09:15 with validated history |
| EMA (4) | `close_to_ema_5`, `close_to_ema_9`, `close_to_ema_20`, `close_to_ema_50` = close/EMA - 1; adjust=False, min periods equal span | 09:15 with validated history |
| MACD (3) | `macd_pct`, `macd_signal_pct`, `macd_histogram_pct`: EMA12-EMA26, its EMA9 and their difference, respectively, each divided by current close | 09:15 with validated history |
| Momentum (2) | `rsi_7`, `rsi_14`: exponentially smoothed gains and losses with alpha 1/period; flat gains and losses give 50, zero loss with gains gives 100 | 09:15 with validated history |
| Volatility (3) | `atr_pct`: EMA alpha 1/14 of true range / close; `bollinger_width`: four 20-close sample standard deviations / 20-close mean; `bollinger_percent_b`: close's location between mean +/- two sample standard deviations, unclipped | 09:15 with validated history; zero denominators can make values unavailable |
| Trend strength (1) | `adx_14`: Wilder-style exponentially smoothed directional movement, true range and DX, alpha 1/14 | 09:15 if finite; flat/degenerate data can delay it |
| Rolling extremes (6) | `distance_to_high_12`, `distance_to_low_12`, `rolling_range_12`, and their `_36` counterparts: using the rolling maximum high H and minimum low L, respectively close/H - 1, close/L - 1 and (H-L)/close | 09:15 with validated history |
| Bar structure (4) | `higher_high`, `higher_low`, `lower_high`, `lower_low`: strict comparisons with the immediately preceding same-session high/low; ties are false in both directions | 09:20 |
| Intraday structure (7) | `structure_trend`, `bullish_bos`, `bearish_bos`, `bullish_choch`, `bearish_choch`, `liquidity_sweep_high`, `liquidity_sweep_low`: current close/high/low versus the preceding `window` same-session highs/lows; trend starts 0 only when ready, then follows last close break. BOS continues or starts trend, CHoCH reverses it; a sweep crosses a level intrabar and closes back inside | 10:15 for 12 prior bars; 09:45 for 6 |
| Previous-session levels (8) | `dist_prev_high`, `dist_prev_low`, `dist_prev_close` = close/PDH, PDL, PDC - 1; `prev_range_position` = (close-PDL)/(PDH-PDL); `prev_high_sweep` and `prev_low_sweep` cross the raw level and close back inside; `prev_high_break` and `prev_low_break` close beyond the raw level after the prior same-session close was on the other side | Distances, range and sweeps 09:15; breaks 09:20 |

PDH, PDL and PDC are computed from the most recent **complete raw** prior
calendar session, not stitched prices. All eight reference features are
unavailable if levels are non-finite, non-positive or PDH <= PDL. Prior-session
and current-session timestamps must match their calendar grid; missing,
duplicate, unordered or late candles cause refusal. The default 12-bar
structure setting is separate from the optional six-bar experiment.

## 3. Rolling and boundary findings

* Each 12/36-bar rolling extreme includes the **current candle** plus the
  preceding 11/35 candles, not 12/36 previous candles. Synthetic tests compare
  all six values against independently calculated window extrema at 09:15,
  09:30 and 12:00.
* These features, returns and indicators intentionally span the session
  boundary on **additively stitched** OHLC, not raw yesterday/today levels.
  At the opening stamp, the 12-bar window contains the opening candle and 11
  prior-session bars; the 36-bar window contains it and 35 prior-session bars.
  At 09:30 these contain four current-session bars and 8/32 prior bars.
  At 10:10 the 12-bar window is all today; at 12:10 the 36-bar window is all
  today. Recursive EMA, RSI, ATR, ADX and MACD retain decaying earlier state
  beyond those times. Stitch offsets use opens and closes already known at
  the decision; today's prices are unchanged.
* Intraday BOS/CHoCH/sweeps instead use the **preceding** 12 or 6 same-session
  bars plus the current bar for the comparison. State is not carried overnight;
  holes reset the lower-level structure calculation. High/low predecessor
  flags need only two contiguous same-session bars.
* The decision builder rejects a missing timestamp in either the current
  prefix or required prior sessions, rather than compressing a rolling window
  across a hole. The newly added non-finite OHLC guard also refuses NaN and
  infinity before pandas rolling/EWM can skip or fill observations.
* The low-level `compute_v2_feature_frame` API by itself is **not** a
  session-validation boundary. Do not feed it unvalidated arbitrary frames.
  Final returned infinities are converted to NaN and the masks are false;
  intermediate infinities are not separately counted.

## 4. Morning availability

Counts are features available out of 60. The 12-bar columns are measured on
all 262 accepted training-prefix days; the six-bar columns were verified on a
separate synthetic session, not selected by predictive performance.
Every measured day had the count shown. Actual decision time is at least five
minutes after the stamp and can be later when arrival metadata is used.

| Candle stamp IST | Decision no earlier than | 12-bar total | 6-bar total, synthetic | Structure group 12 / 6 | Reference level / break features |
|---|---|---:|---:|---:|---|
| 09:15 | 09:20 | 44 | 44 | 0 / 0 of 7 | 6 / 0 |
| 09:20 | 09:25 | 53 | 53 | 0 / 0 | 6 / 2 |
| 09:30 | 09:35 | 53 | 53 | 0 / 0 | 6 / 2 |
| 09:45 | 09:50 | 53 | 60 | 0 / 7 | 6 / 2 |
| 10:15 | 10:20 | 60 | 60 | 7 / 7 | 6 / 2 |
| 12:00 | 12:05 | 60 | 60 | 7 / 7 | 6 / 2 |
| 13:20 | 13:25 | 60 | 60 | 7 / 7 | 6 / 2 |
| 15:20 | 15:25 | 60 | 60 | 7 / 7 | 6 / 2 |

The first potentially complete 60-feature vector is at 09:45 for six bars or
10:15 for twelve, contingent on finite nondegenerate indicators and valid
levels. A complete vector is **not** required: a caller may use an earlier
row if its model explicitly supports the missing values and masks. At 15:25 a
feature row may exist, but there is no next standard-session candle to label.

## 5. Numerical integrity and redundancy

Across 19,388 x 60 in-memory values, **24,366** were unavailable NaNs and
**0** returned infinities. Every NaN had a false mask; every true mask had a
finite value. Availability:

| Features | Available rows | Share |
|---|---:|---:|
| 44 opening-ready features | 19,388 each | 100% |
| Three patterns, four bar-comparison features, two prior-level break events | 19,126 each | 98.65% |
| Seven baseline intraday-structure features | 16,244 each | 83.78% |

No feature was constant or entirely unavailable in this sample, and no pair
was exactly equal including its missing-value pattern. This is a sample result,
not a guarantee. There were 26 pairwise Spearman correlations with absolute
value >= 0.90, ten >= 0.95. Strong relationships include:

| Pair | Spearman rho |
|---|---:|
| `bars_since_open` / `minute_of_day` / `session_progress` | 1.000000 pairwise |
| `candle_body_pct` / `return_1` | 0.997239 |
| `higher_high` / `lower_high` | -0.996242 |
| `is_bullish` / `is_bearish` | -0.995984 |
| `higher_low` / `lower_low` | -0.994458 |
| `close_to_ema_20` / `rsi_14` | 0.962241 |
| `rsi_7` / `bollinger_percent_b` | 0.962190 |
| `macd_pct` / `macd_signal_pct` | 0.950564 |
| `dist_prev_high` / `prev_range_position` | 0.939581 |
| `dist_prev_low` / `prev_range_position` | 0.936960 |
| `dist_prev_high` / `dist_prev_low` | 0.832827 |
| `dist_prev_close` / `dist_prev_high` / `dist_prev_low` | 0.812289 / 0.821434 |
| `dist_prev_close` / `prev_range_position` | 0.858193 |

Clock values are exact affine transformations on the standard grid, not
identical columns. Binary opposing flags are not strict complements on ties or
dojis. `prev_range_position` is an algebraic function of the two prior-range
distances, but is not a fixed linear combination across sessions because
PDH/PDL changes. `dist_prev_close` = (1 + overnight gap) x (current close /
today's open) - 1; the second factor is not itself a registered feature.

Rare-event modal shares among available observations were 98.738% for
`bullish_choch`, 98.633% for `bearish_choch`, 98.107% / 97.927% for prior
high/low sweeps, and 99.059% / 98.839% for prior high/low breaks. These are
not constant and rarity alone is not a defect. Observed maximum absolute
overnight gap was 0.0503512, candle range ratio 0.0164151, 36-bar range ratio
0.0247630, and prior-range position 5.47231. Values beyond six sample standard
deviations occurred, for example 74 overnight-gap rows, 46 candle-range rows
and 30 Bollinger-width rows. Overnight gap repeats within each day; these are
not independent events. None proves a bad candle. Review raw quality before
clipping; Bollinger %B and prior-range position can legitimately exceed 1.

**Later ablation candidates, not removals:** one of the three clock features;
`prev_range_position` relative to the prior-high/low distances;
`dist_prev_close`; one of closely correlated EMA/RSI or MACD pairs; and rare
CHoCH/reference-break flags. Use an explicitly predeclared training-only
ablation, then evaluate once on an untouched validation period. No feature
selection or LightGBM training or evaluation occurred here.

## 6. Leakage audit and fixes

1. **Confirmed late-arrival alignment defect, corrected.** The builder formerly
   assigned an explicit `data_available_at` Series by position, ignoring its
   timestamp index. With four synthetic sessions, swapping the opening row of
   an old unused session with a late decision candle caused the late decision
   candle to be accepted. Availability is now aligned by candle timestamp;
   mismatched or ambiguous indexes raise `ValueError`. A synthetic regression
   verifies that reordered metadata cannot admit that late candle.
2. **Confirmed invalid-history defect, corrected.** A synthetic NaN close in
   a complete prior session or current prefix previously produced an
   `available` V2 row, including a finite `return_12`. Session selection now
   refuses missing/non-numeric/non-finite OHLC in required sessions, with
   `session_incomplete` or `current_session_invalid`, before feature
   calculation. No zero fill is used. This is an input-validity correction,
   not an indicator formula change.
3. **Confirmed target-boundary defects, corrected in decision alignment.**
   A synthetic 15:25 decision followed by an invalid 15:30 bar previously
   received a target and was usable. Both decision and target bars must now
   be inside the regular session and have finite positive closes. Moreover,
   with a permitted long delay, a 10:00 decision executed at 10:10:30 was
   formerly usable even though its 10:05 target candle had already closed at
   10:10 and had not yet arrived. Such decisions are now marked superseded at
   target close, independently of target-data arrival. Synthetic tests cover
   just before, exactly at, and after the close.

The target generator assigns DOWN=0, SIDEWAYS=1, UP=2 based on **next close /
current close - 1** versus the configured threshold. It is not explicitly the
next candle's close versus its own open; that distinction matters across
intra-session open gaps. The decision table requires an exact five-minute
successor on the same day and now requires both bars within the supported
standard hours. Existing missing-candle and overnight tests cover these
boundaries. Labels intentionally use the future target only as supervision; no
target value is placed in the V2 feature frame.

`build_v2_features` filters by completed-candle time and recorded availability
before selecting a decision prefix. Existing prefix/tampering tests and the
24 parity checks found no feature leakage in their cases. This is evidence,
not a universal proof. The standalone V2 builder does not enforce that a
delayed decision has not been superseded; consumers must apply the corrected
decision alignment. Its context calendar rejects unsupported dates, whereas
the decision table alone uses standard hours and does not validate exchange
session dates. A future join must enforce both gates.

## 7. Calendar, files and tests

The resolved verified calendar ID measured during the audit was
`nse-verified-2024-12-09_2026-01-02-r2:c531174167a9`. The V2 result exposes
`calendar_id`, `calendar_verified` and `structure_window` via its context and
result; the standalone feature DataFrame does not persist these. There is no
V2 dataset artifact in this task. A future generator must persist the actual
calendar ID, verification status, `FEATURE_SET_VERSION`, structure window,
availability policy and relevant code revision, and refuse mismatches.
Saturday 2025-02-01 is included in calendar-based context; Muhurat and
unsupported shortened sessions are refused and never skipped. Dates after
2026-01-02 remain uncovered.

Code inspected included `session_context.py`, `feature_builder_v2.py`,
`market_structure_v2.py`, `market_structure.py`, `technical_indicators.py`,
`candle_features.py`, `decision_alignment.py`, `target_generator.py`,
`trading_calendar.py`, feature documentation, relevant split code and related
tests and prior reports.

Changed files: `src/features/session_context.py`,
`src/features/feature_builder_v2.py`, `src/features/decision_alignment.py`,
`tests/test_session_context.py`, `tests/test_feature_builder_v2.py`,
`tests/test_decision_alignment.py`, and this report. V1 feature code, model,
schema, raw candles, processed dataset, collectors, scheduler, and calendar
were not modified.

New/extended synthetic tests cover non-finite session values; exact 12/36
rolling formulas including the stitched boundary; timestamp-aligned late
availability; the invalid post-close target; non-finite/non-positive target
closes; and a decision at or after target close. Existing tests cover
six/twelve-bar readiness, masks, zero range, session gaps, future tampering,
calendar identity, special sessions and v1 regression.

With `PYTHON_DOTENV_DISABLED=1` and `PYTHONDONTWRITEBYTECODE=1`,
`python -m unittest discover -s tests -t .` passed **305 tests** in 39.981
seconds. The suite uses synthetic market fixtures and fake or patched broker
clients. Pylance reported no diagnostics for the changed builder and decision
alignment modules; its session-context result contained only an existing
unused-import hint for the intentional `parse_dates` re-export.

## 8. Remaining limitations and actions

* Calendar coverage ends 2026-01-02; current live use cannot be validated.
  Calendar verification covers the cited circulars, not every later revision
  or unforeseen special session. A separately approved extension and review
  are necessary.
* Historical arrival time is assumed at candle close; the decision-time
  alignment component instead refuses historical rows lacking availability
  metadata. This difference must be explicitly resolved in any dataset/live
  protocol. Decisions made after the target candle opens but before it closes
  may still be allowed and have a shortened prediction horizon.
* Session validation now checks finite numerical OHLC, but does not itself
  enforce positive prices or high/low geometry; use validated cleaned inputs.
  Low-level frame helpers must not be called on unvalidated, gapped data.
* A strict two-session chain drops dates after unsupported/incomplete sessions.
  Existing calendar-pipeline integration limitations described in Stage 1.3C
  remain, including ungated direct derivatives collection, historical
  response filtering and historical dataset-builder selection. They were out
  of scope and were not altered.
* The sample does not prove robustness across all markets, overnight gaps,
  missing-arrival patterns or zero-denominator conditions. Structure window
  and feature subsets remain unselected; no predictive or trading claim is
  made. Revalidate exact configuration and decision/target joins before any
  separately approved dataset generation.

No broker calls, package installation, calendar extension, `.env` read, V2
dataset generation, or LightGBM training/evaluation was performed.
