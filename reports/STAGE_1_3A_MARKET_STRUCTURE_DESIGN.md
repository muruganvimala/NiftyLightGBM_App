# Stage 1.3A: v2 market-structure boundary design

Status: **design and analysis only.** No production code, v1 builder, model, schema, dataset or raw data was changed. No v2 dataset was generated and no model was trained or evaluated.

Labels: **[M]** measured or read from code in this analysis. **[I]** interpretation. **[R]** recommendation.

## 0. Scope and evidence

- **Read:** `reports/STAGE_1_3A_V2_FEATURE_VALIDATION.md`, `reports/STAGE_1_3A_OPENING_PATTERN_FIX.md`, `src/features/feature_builder_v2.py`, `src/features/session_context.py`, `src/features/market_structure.py`, `tests/test_feature_builder_v2.py`.
- **Synthetic candles:** deterministic random-walk sessions built inside throwaway probe scripts (session folder, outside the project). They call the existing `build_market_structure_features` and `stitch_overnight` unchanged.
- **Training-only fixture:** the first 20,000 raw rows (2024-12-09 → 2026-01-05 11:55 IST). The script asserted that the last timestamp is before the training cutoff 2026-04-22 14:15 IST. The probe read the file only, with no writes. From it, 262 complete days with two complete prior sessions were used. No validation or test candle was read in this task. The earlier boundary incident in the Stage 1.3A validation report is unrelated to this probe and remains documented there.
- **Limits:** all rates below are descriptive counts on one index over about 14 months. They describe how the features behave, not whether they help prediction. No model was evaluated.

## 1. What the code does today (design A) [M]

All structure features come from `build_market_structure_features(frame, structure_window=12)`, applied by `compute_v2_feature_frame` to the **stitched** series (two prior sessions plus today's prefix).

| Feature | Exact definition |
|---|---|
| `higher_high` / `lower_high` | `high` greater / less than the previous row's high |
| `higher_low` / `lower_low` | `low` greater / less than the previous row's low |
| `prior_high`, `prior_low` | rolling 12-row max of high / min of low, shifted by one row (window = the 12 rows **before** the current one) |
| `bullish_break`, `bearish_break` | `close > prior_high`, `close < prior_low` |
| `structure_trend` | a state machine over the whole series, starting at 0 at the **first context bar** (150 bars before today's open). It becomes +1 on a bullish break and −1 on a bearish break. It is recorded **after** the current bar updates it |
| `bullish_bos` / `bearish_bos` | break in the direction of, or with, a neutral or same-direction trend (`trend >= 0` / `trend <= 0` **before** this bar) |
| `bullish_choch` / `bearish_choch` | break **against** the trend held before this bar |
| `liquidity_sweep_high` | `high > prior_high` and `close <= prior_high`; `_low` is the mirror |

Facts that matter for the design:

1. **There is no swing detection.** `higher_high` and the other three are bar-to-bar comparisons, not swing pivots. "Swing structure" in this project means the 12-bar rolling breakout and the trend state. A true pivot needs bars after the pivot to confirm it, which adds delay.
2. **Boundary windows.** At today's bar index *k* (k = 0 is 09:15), the 12-row prior window contains `12 − k` prior-session bars and `k` bars of today. At 09:15 all 12 rows are the prior session's last hour. At 09:20, 11 are prior-session bars and one is today's 09:15 bar. From bar 12 (10:15 stamp) the window lies entirely inside today.
3. **Constant shift.** Prior sessions are moved so that the last prior close equals today's open (`stitch_overnight`). Today's prices are unchanged. Every prior level used by the windows is therefore the real prior level plus the overnight move.
4. **Carried state.** `structure_trend` carries the prior session's final state into the open. A bar can be a CHoCH at 09:15 only because of what happened yesterday.
5. **Open-bar bar-to-bar flags.** The Stage 1.3A pattern fix made inside-bar and engulfing session-only. `higher_high`, `higher_low`, `lower_high` and `lower_low` still compare the 09:15 bar with the **adjusted** last bar of the prior session, and are still available at 09:15.
6. **Missing candles.** The functions use **row-based** windows, with no contiguity check. In the synthetic probe, dropping one bar made the 12-row window span 65 wall-clock minutes instead of 60. The `rolling_range_12` value was unchanged in that example, so no claim of a value change is made. The production path never reaches this: `build_session_context` rejects a current session with a missing candle (`current_session_invalid`) and a prior session that is not the exact 75-bar grid. [I] The lower-level function is only safe because of that gate. Any new structure code must carry its own contiguity guard, as the pattern fix did.

## 2. Measurements

### 2.1 Design A is invariant to the real prior level (synthetic) [M]

The same prior session (PDH 100.287, PDL 99.579, close 99.993, range 0.71%) was followed by the same relative opening path, with the overnight gap varied.

| Gap | Open | A at 09:15 (bull BOS, bear BOS, bull CHoCH, bear CHoCH, sweep-high, sweep-low) | A trend | A at 09:20 | Close vs real PDH | Close vs real PDL |
|---:|---:|---|---:|---|---:|---:|
| −3% | 96.99 | (0, 0, 0, 0, 1, 0) | +1 | (0, 0, 0, 0, 1, 0) | −3.23% | −2.55% |
| −1% | 98.99 | (0, 0, 0, 0, 1, 0) | +1 | (0, 0, 0, 0, 1, 0) | −1.24% | −0.54% |
| 0% | 99.99 | (0, 0, 0, 0, 1, 0) | +1 | (0, 0, 0, 0, 1, 0) | −0.24% | +0.47% |
| +1% | 100.99 | (0, 0, 0, 0, 1, 0) | +1 | (0, 0, 0, 0, 1, 0) | +0.75% | +1.47% |
| +3% | 102.99 | (0, 0, 0, 0, 1, 0) | +1 | (0, 0, 0, 0, 1, 0) | +2.75% | +3.48% |

The A flags are **identical for a −3% and a +3% gap**, including a high sweep at 09:15 on every row. In the −3% and +3% rows, price is far below or above the real prior range, and A says nothing about it.

A second synthetic case used the same candle shape: open just inside the real PDH, intrabar wick above it, close back inside. A reported `liquidity_sweep_high = 1`, and a real-level sweep also fired. When the **same shape** was moved by −3% or +3%, A still reported `liquidity_sweep_high = 1`, while the real PDH had not been touched (real-level sweep = 0).

### 2.2 How often the boundary changes A's signals (training-only prefix, 262 days) [M]

Rates are shares of the 262 days. A = stitched, U = raw concatenation with no adjustment, B = current-session-only.

| Slot (stamp) | A bull BOS | A bear BOS | A bull CHoCH | A bear CHoCH | A sweep-high | A sweep-low |
|---|---:|---:|---:|---:|---:|---:|
| 0 (09:15) | 0.107 | 0.168 | 0.141 | 0.103 | 0.233 | 0.179 |
| 1 (09:20) | 0.103 | 0.115 | 0.019 | 0.023 | 0.134 | 0.111 |
| 2 (09:25) | 0.076 | 0.073 | 0.019 | 0.019 | 0.118 | 0.118 |
| 11 (10:10) | 0.042 | 0.050 | 0.011 | 0.004 | 0.057 | 0.076 |
| 12 (10:15) | 0.065 | 0.069 | 0.004 | 0.015 | 0.053 | 0.061 |
| 36 (12:15) | 0.088 | 0.053 | 0.031 | 0.015 | 0.069 | 0.076 |

- A's sweep-high rate at 09:15 is 23.3%, against 5–7% mid-session. The same flag is therefore firing mostly against a window of synthetic prior-session levels at the open.
- **A differs from raw concatenation U** on 43 to 72 of 262 days at 09:15 depending on the flag (for example sweep-high 72 days, `structure_trend` 73 days). At 09:20 the counts are 8 to 23 per flag, and `structure_trend` still differs on 81 days. By slot 12 flags differ on 0 to 3 days, and `structure_trend` on 48 days (17 at slot 20). [I] This shows the flags are sensitive to the choice of adjustment at the open. It does not show that A or U is correct; neither is a real market level.
- From slot 12 the **bar-level flags of A and B are almost identical**: the disagreement rate on slots 12 or later is 0.0% for the two sweeps and about 0.35% for BOS and CHoCH. The only larger difference is `structure_trend`, which differs on 10.6% of those slot-days (the share of slot-days where B has had no break yet).
- **Trend carry-over.** `structure_trend` in A is non-zero in 100% of slots 12 or later and is +1 at 09:15 on 48.5% of days. In B the state is 0 ("no break yet in this session") in 84.7% of days at slot 12, 2.3% at slot 36 and 10.6% over all slots 12 or later.

### 2.3 Real prior-session levels (design C, training-only prefix) [M]

- The open was **outside the previous session's high/low range** on 35.5% of days (above 19.8%, below 15.6%). Median absolute gap is 0.181% and the maximum is 5.04%. The correlation between absolute gap and "opened outside range" is 0.404.
- Close outside the prior range, as a **state**, held in 50.7% of all 74 decision slots, but 70.1% on days that opened outside the range against 40.0% on days that opened inside.
- Real-level event rates by slot: at 09:15, 19.8% above PDH and 14.1% below PDL; sweep of PDH 9.2% and sweep of PDL 8.4%. At 09:20: sweeps 4.6% / 3.1%. At 12:15 (slot 36): sweep of PDH 0.0% and of PDL 1.1%.
- At 09:15 a "cross above PDH" event computed against the real previous close equals the above-PDH state (0.198 in both), since the previous close is always at or below the prior high. [I] The event adds nothing at the open; the state already carries it.

## 3. The three designs

Common terms: PDH, PDL and PDC are the high, low and close of the most recent complete prior session, taken from **raw, unadjusted** prices. A "level" is real if a trader could read it off a chart of actual prices.

### Design A: stitched historical structure (current)

| Aspect | Behaviour |
|---|---|
| **Meaning** | Break, change of character and sweep **relative to the recent 12-bar range shifted by the overnight move**. Equivalent to asking: after removing the overnight jump, did price break the range? |
| **09:15** | Available. The windows contain only prior-session bars. `structure_trend` carries yesterday's state. 23.3% of days have `liquidity_sweep_high = 1` (section 2.2) |
| **09:20** | Available. The window has 11 prior-session bars and one of today's |
| **Overnight gap impact** | The gap is **removed** from every comparison. Flags are identical for any gap size (section 2.1). The gap appears only in `overnight_gap_pct` |
| **Availability** | Two complete prior sessions (150 bars) in the chain. Full availability from the first bar |
| **Missing candles** | Handled only by the upstream gate. Lower-level code is row-based and would silently span a hole (65 min against 60 in the probe) |
| **Real market level?** | **No.** Levels are real prior prices plus a gap offset. No chart shows these levels. An open far above yesterday's high is reported as no break |
| **Other** | `structure_trend` depends on the first bar of the context (two sessions back); it was identical for four- and six-session contexts on the training-only sample |

### Design B: current-session candles only

Every structure feature is computed from today's candles from 09:15 up to the decision candle. State starts at the session open.

| Aspect | Behaviour |
|---|---|
| **Meaning** | Intraday structure: breaks, changes of character and sweeps of **today's own** trailing 12-bar range. Real levels, since all prices are today's actual prices. No reference to yesterday |
| **09:15** | **Unavailable** for all BOS, CHoCH and sweep flags (no 12-bar window). The bar-to-bar flags are also unavailable, since there is no earlier bar in the session |
| **09:20** | Bar-to-bar flags (`higher_high` and the other three) become available. BOS, CHoCH and sweeps remain unavailable until 12 prior bars exist: first available at bar index 12, the candle stamped **10:15** |
| **Overnight gap impact** | None. The gap is not in the structure. It remains an explicit separate feature |
| **Availability** | Current session only. The context chain is not needed for these features. A missing 09:15 or any intraday candle voids the session (existing `current_session_invalid` rule) |
| **Missing candles** | Rolling windows count rows, not time. The function must check that every row in its window is contiguous; it must return NaN across a hole |
| **Real market level?** | **Yes, for today's range.** It says nothing about yesterday's levels |
| **State value** | `structure_trend` starts at 0 ("no break yet"), which is a genuine state once the window is ready: 84.7% of days at 10:15, 2.3% at 12:15 |
| **Cost** | The opening hour has no BOS, CHoCH or sweep information. The first hour is the most volatile and the one the morning-session work is meant to cover |

### Design C: current-session structure plus unadjusted previous-session reference levels

B for intraday structure, plus a **separate** group that compares today's raw prices with the raw prior-session levels. Nothing is shifted.

| Aspect | Behaviour |
|---|---|
| **Meaning** | Two questions kept apart. (1) Intraday structure, as in B. (2) Where price stands relative to **yesterday's actual high, low and close**, and whether it breaks, rejects or sweeps them |
| **09:15** | **Reference features are available**, because the prior session is complete and known. They use only today's open-bar prices and prior prices. Session-structure features (B group) are unavailable |
| **09:20** | Reference features available. Break events (which need the previous same-session close) become available. B-group bar-to-bar flags are available; BOS, CHoCH, sweeps still wait for bar index 12 |
| **Overnight gap impact** | **Preserved and visible.** A +3% gap puts the close +2.75% above PDH; a −3% gap puts it −2.55% below PDL (section 2.1). The result is informative, and also partly collinear with `overnight_gap_pct` (section 5) |
| **Availability** | One complete prior session for the levels. v2 already requires two for the indicators. Today's candles to the decision stamp, contiguous |
| **Missing candles** | Prior session must remain the exact 75-bar grid, otherwise PDH and PDL could be understated and are refused (existing context rule). Current session must be contiguous |
| **Real market level?** | **Yes.** PDH, PDL and PDC are visible prices. A sweep of PDH means the real high was exceeded and rejected |

### Side-by-side per feature

| Feature group | A | B | C |
|---|---|---|---|
| `higher_high`, `higher_low`, `lower_high`, `lower_low` | Bar-to-bar against the **adjusted** prior bar at 09:15 | Unavailable at 09:15; available from 09:20 | As B |
| `bullish_bos`, `bearish_bos` | Range relative to the gap-neutral window; available at 09:15 | Today's trailing 12-bar range; first at 10:15 | B group, plus `prev_high_break` / `prev_low_break` against raw PDH / PDL from 09:20 |
| `bullish_choch`, `bearish_choch` | Against yesterday's carried trend; 14.1% / 10.3% at 09:15 | Against today's trend; needs a prior break in the session | As B |
| `liquidity_sweep_high`, `_low` | Against adjusted prior window; 23.3% / 17.9% at 09:15 | Against today's trailing window; first at 10:15 | B group, plus `prev_high_sweep` / `prev_low_sweep` against raw PDH / PDL, valid from 09:15 |
| `structure_trend` | Always non-zero from the open; carried | 0 until the first break in the session | B state; the previous-session relation is carried by distance features |

## 4. Evaluation of design C

**C is the best long-term v2 approach of the three on semantics, with B as its intraday component.** This conclusion is an interpretation of what the features mean; it is not a statement about predictive value. [I]

Reasons:

1. **Every signal in C is anchored to a real price.** A trader can point to PDH, PDL, PDC and today's trailing range. In A the levels exist only after an arithmetic shift, and the same candle shape produces the same sweep whether or not the real level was touched.
2. **C removes the overnight gap from intraday structure but keeps it as information.** A removes the gap everywhere except one scalar. C retains how far the open and each close sit from yesterday's actual range, which is the information traders use at the open.
3. **C avoids stale state.** Yesterday's trend does not decide today's CHoCH. Yesterday's information enters only as levels.
4. **C preserves morning availability** where B alone does not. At 09:15 and 09:20 the reference features exist and are meaningful; only the 12-bar intraday flags wait until 10:15.
5. **The A-versus-B difference after 10:15 is small** (section 2.2: flags differ on about 0.35% of slot-days, `structure_trend` on 10.6%). Moving the intraday part to B costs little after the opening hour, and the opening hour is exactly where A's values are least interpretable.

Risks and costs of C that should be weighed before approving it [M/I]:

- **Collinearity with the gap.** Open-outside-range correlates 0.404 with absolute gap; outside-range state holds in 70.1% of slots on gap-outside days. Binary above/below flags are partly redundant with `overnight_gap_pct`. [R] Prefer continuous distances (`close / PDH − 1`, `close / PDL − 1`, position inside the prior range) to state flags, and check redundancy on training data before keeping flags.
- **State against event.** The break event at 09:15 duplicates the state (0.198 in both). [R] Define events from the previous same-session close, so they begin at 09:20. Keep sweeps, which need only the current candle and the level, valid from 09:15.
- **Rarity.** Real-level sweeps are rare after the opening hour (PDH 0.0% at 12:15; PDL 1.1%). Their usefulness for a model must be tested on training data, and they may be dropped.
- **Level definition.** PDH and PDL depend on the complete-session chain, so they inherit the calendar problems noted in the validation report: an unlisted holiday or special session can change which session is "previous", or cause a refusal. The refusal is conservative; the mislabelling cannot be excluded without an authoritative calendar.
- **One session only.** Two-session levels (the context already has them) could be added later. They multiply features and correlation, so they are not recommended in the first version.
- **Intraday window length.** B's BOS, CHoCH and sweep features wait for 12 bars (10:15). A shorter window (for example 6 bars, from 09:45) would reduce the delay but changes the definition, and the choice should be made from a training-only experiment, not assumed here.
- **Full-vector availability.** Under B or C, a complete 52-feature vector has features unavailable until 10:15 in the structure group. Whether Stage 2 trains with native missing values, a morning model without the group, or a shorter window is a separate decision that this design does not make.

## 5. Recommended v2 specification (for approval, not implemented)

**Replace A's structure group with the B group plus the C reference group.** All formulas use only candles up to and including the decision candle, and the existing availability filter (`decision_time`, `data_available_at`) applies to prior and current candles.

### 5.1 Intraday group (design B) [R]

- `higher_high`, `higher_low`, `lower_high`, `lower_low`, `inside_bar`, engulfing flags: same-session, contiguous, finite predecessor required. Unavailable at 09:15. (The patterns part already exists; the four bar-to-bar flags are the change.)
- `structure_trend`, `bullish_bos`, `bearish_bos`, `bullish_choch`, `bearish_choch`, `liquidity_sweep_high`, `liquidity_sweep_low`: computed on today's candles only, with the 12-row window required to be 12 contiguous five-minute bars from the same session. Unavailable until bar index 12.
- `structure_trend` is NaN before the window exists. After that, 0 means "no break since the window became ready" and is a real state, documented as such. +1 and −1 follow the last break.
- Consecutive-direction counters keep their current session-only behaviour.

### 5.2 Reference group (design C) [R]

Computed with raw prices, with `PDH`, `PDL`, `PDC` from the most recent complete prior session in the validated chain:

| Feature | Formula | Availability |
|---|---|---|
| `dist_prev_high` | `close / PDH − 1` | 09:15 |
| `dist_prev_low` | `close / PDL − 1` | 09:15 |
| `dist_prev_close` | `close / PDC − 1` | 09:15 |
| `prev_range_position` | `(close − PDL) / (PDH − PDL)`; not clipped; unavailable if the range is zero | 09:15 |
| `prev_high_sweep` | `high > PDH` and `close <= PDH` | 09:15 |
| `prev_low_sweep` | `low < PDL` and `close >= PDL` | 09:15 |
| `prev_high_break` | `close > PDH` and the previous same-session close `<= PDH` | 09:20 |
| `prev_low_break` | `close < PDL` and the previous same-session close `>= PDL` | 09:20 |

`dist_prev_close` is nearly the sum of `overnight_gap_pct` and the return since the open, and is likely redundant; it is listed so the redundancy can be measured on training data before the feature is kept. `above/below` state flags are deliberately not proposed.

### 5.3 Parts of v2 not changed by this design

The rolling range and distance-to-high/low features (12 and 36 bars) are also computed on the stitched series. They are gap-neutral volatility and position measures and are not market-structure flags, so they are outside the scope of this report. Their first-hour behaviour at the boundary should be reviewed separately.

## 6. Files proposed for a later implementation task

- `src/features/feature_builder_v2.py`: add the B group (session-only structure with contiguity guard) and the C group; update the registry minimum-history entries; bump `FEATURE_SET_VERSION`.
- `src/features/market_structure.py`: **do not modify** (v1). If the session-only structure needs a different entry point, put it in a new v2 module, for example `src/features/market_structure_v2.py`, so the v1 function stays untouched.
- `src/features/session_context.py`: expose PDH, PDL and PDC from the validated chain, or compute them in the v2 builder from `context`. No change to chain rules.
- `tests/test_feature_builder_v2.py` (or a new `tests/test_market_structure_v2.py`): tests below.
- A report documenting original, corrected semantics and test results, in the style of the opening-pattern report.

## 7. Required tests for the implementation

1. Gap invariance of B: a constant shift of the prior session leaves all B features unchanged.
2. Gap sensitivity of C: the same candle shape after −3% and +3% gaps gives different reference features; a sweep fires only when the real PDH or PDL is exceeded and rejected.
3. Opening availability: B features unavailable at 09:15 and 09:20 as specified, available from bar index 12; reference features available at 09:15; break events unavailable at 09:15.
4. Bar-to-bar flags at 09:15 unavailable, 09:20 available; equal-boundary cases.
5. Trend state: starts unavailable, 0 after window readiness, flips on breaks, BOS versus CHoCH classification, independent of yesterday's trend.
6. Missing candle: a hole inside a 12-bar window yields NaN and a false mask at the lower level; production path still returns `current_session_invalid`.
7. Prior session incomplete, duplicated or special: C refused through the existing chain rule.
8. Zero or degenerate prior range, and NaN OHLC in the prior session: no infinity, masks false.
9. Prefix invariance and future leakage: tampered later prices and `data_available_at` later than the decision time do not change the row.
10. Raw prices only: PDH and PDL equal the raw prior-session extremes; today's OHLC unchanged; no input mutation.
11. v1 regression: `FeatureBuilder` output and the saved 75-feature schema are unchanged.
12. Registry: every feature first becomes available at its declared bar; no unavailable value is zero-filled.

## 8. Open decisions for the user

1. Approve design C (B group plus reference group) as the v2 structure semantics, or choose A or B.
2. Intraday window length: keep 12 bars (first signal 10:15) or evaluate a shorter window on training data only.
3. Whether a complete 52-feature vector is required at every decision time, or per-feature masks with native missing values are acceptable in Stage 2.
4. Whether the redundant reference features (`dist_prev_close`, and any state flags) should be measured before inclusion.

## 9. Confirmation

No production file, v1 builder, model, schema, raw data or processed dataset was changed. No dataset was created, no LightGBM model was trained or evaluated, no validation or test data was accessed, no broker or API request was made and `.env` was not read. Probe scripts remain in the session folder (`structure_design_probe.py`, `structure_design_probe2.py`) and are not project files.
