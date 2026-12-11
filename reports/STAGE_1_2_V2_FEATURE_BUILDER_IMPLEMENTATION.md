# Stage 1.2: v2 Feature Builder Implementation

Scope: offline v2 feature builder only. No v2 dataset, training, evaluation or model change.

## Files
- New: `src/features/feature_builder_v2.py`
- New: `tests/test_feature_builder_v2.py` (16 tests)
- New: this report
- Unchanged: v1 `FeatureBuilder` and indicator modules, Stage 0 gate, `session_context.py`, model, schema, processed dataset, raw candles (SHA-256 identical to the earlier recorded values).

## How it works
`build_v2_features(candles, decision_timestamp, *, decision_time=None, data_available_at=None, required_sessions=2, max_gap_days=5, holidays=None, special_sessions=())` returns a `V2FeatureResult` (status, reason_code, one-row `features`, boolean `availability`, `overnight_shift`, `session_context`).

1. Candles whose close (stamp + 5 min) or `data_available_at` (a column or the argument) is later than `decision_time` are dropped. `decision_time` defaults to the close of the decision candle. A candle with unknown availability is dropped when an availability source is supplied.
2. `build_session_context` selects today's prefix and the two prior complete sessions. Any failure returns `unavailable` with its reason code and an empty feature frame.
3. `stitch_overnight` shifts each prior session by a constant so every session boundary is continuous (prior last close = next session's open). Today's candles are never changed. Shifts depend only on today's first open and earlier data.
4. `compute_v2_feature_frame` computes features on the stitched series and returns the last row. The same function is used for training and live inference. There is no persisted state.

## v2 features (52, ratio/distance based)
Session: `overnight_gap_pct`, `bars_since_open`, `minute_of_day`, `day_of_week`, `session_progress`. Candle: body/wick/range as percentages, bullish/bearish, session-scoped consecutive counters, inside bar, engulfing patterns. Returns: `return_1/3/6/12/24`, `previous_candle_return`. Trend and momentum: `close_to_ema_5/9/20/50`, MACD line/signal/histogram divided by close, `rsi_7/14`, `adx_14`. Volatility: `atr_pct`, Bollinger width and %B. Structure: distance to 12/36-bar high/low and range, higher/lower high/low, structure trend, BOS, CHoCH, liquidity sweeps.

## Formulas and differences from v1
- EMA, RSI, ATR, ADX, MACD and Bollinger are computed by calling the existing `build_technical_features` on the stitched series. Rolling-window and structure features come from the existing `build_market_structure_features`. Formulas are therefore unchanged, including `adjust=False` EMAs with `min_periods`.
- Differences, all deliberate: stitched prior sessions; price-level columns (OHLC, EMA, Bollinger bands, support/resistance, absolute candle sizes) removed in favour of ratios; MACD divided by close; duplicate features removed (`roc_k` = `return_k`, `distance_to_support` = `distance_to_low`); `consecutive_*` counters restart each session; pattern and structure features are NaN until real history exists instead of a default 0; BOS/CHoCH state runs over context plus today.
- The overnight gap enters only `overnight_gap_pct`. Test: shifting both prior sessions by a large constant changes only that feature, so ATR, RSI, rolling ranges and the other features are unaffected.

## Availability registry
`FEATURE_REGISTRY` gives each feature a minimum number of real bars. A feature is available when that history exists and its value is finite. Unavailable values stay NaN, with no zero or forward fill. A test confirms each feature first becomes available at the registry bar (for example `ema_50` at 50, `adx_14` at 27, BOS family at 13). With a 2-session context, history is 150 or more bars, so all 52 features are available at 09:15 in normal operation.

## Tests (all offline, synthetic candles)
16 tests in `tests/test_feature_builder_v2.py`, all passing. They cover: two-session context; overnight stitching continuity; today's OHLC preserved; gap not leaking into indicators; EMA, MACD, ATR, RSI, ADX and Bollinger against reference formulas; registry against actual first-valid bars; pseudo-valid defaults as NaN; session-scoped counters; missing prior or current candles; future candles excluded and prefix invariance (including tampered future prices); `data_available_at` enforcement (column and argument, late current and late prior sessions); `decision_time` must cover the candle close; finite values for available features and no input mutation; determinism and live `decision_time` equivalence; v1 output unchanged and equal to the saved 75-name schema (read-only).
Full offline suite: **226 tests, OK** (210 before plus 16).

## Limitations
- Indicators are computed on only 150 prior bars plus today. EMA50 seed weight is about 0.2% at the open, but this is not tuned or validated against longer context.
- The constant (additive) shift is a modelling choice and ratio features at today's early bars mix stitched prior prices; its value for prediction is not evaluated.
- Rows are built one decision at a time; large-scale dataset generation (Stage 1.3) may need batching for speed.
- Volume features are excluded (index volume is zero).
- Calendar, special-session and complete-session limitations from Stage 1.1 apply.

Not done, by instruction: v2 dataset, training, evaluation, schema file.
