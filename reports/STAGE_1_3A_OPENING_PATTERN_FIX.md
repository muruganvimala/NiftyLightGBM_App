# Stage 1.3A: v2 opening-pattern semantics

## Result

Corrected the three v2 two-candle patterns to use the current session only. At the 09:15 candle they are unavailable, not zero. From 09:20 they use the preceding contiguous five-minute candle in the same session. This behavior was selected by the user. No v1 calculation or production feature schema was changed.

The earlier [v2 implementation report](STAGE_1_2_V2_FEATURE_BUILDER_IMPLEMENTATION.md) and [validation report](STAGE_1_3A_V2_FEATURE_VALIDATION.md) describe the behavior at the time of those reports; their statements about all 52 v2 features being available at 09:15 no longer apply.

## Original behavior

- The v2 builder shifted each prior session by a constant so its final adjusted close equaled the next session's opening price. Today's OHLC was unchanged. For the first current-session candle, the previous candle in the stitched frame was the adjusted last candle of the prior session.
- `inside_bar` compared the current high and low with the previous high and low inclusively. Both engulfing flags compared the current body with the previous body inclusively but checked only the direction of the **current** candle, not the previous one.
- Those comparisons crossed the session boundary. The adjusted previous close equals today's open by construction, satisfying one engulfing boundary mechanically. This can create a synthetic pattern even though the unadjusted prior candle is at a different price.
- The prior training-only audit observed 6 bullish and 4 bearish engulfing flags among 12 sampled 09:15 candles. Those are **pre-fix observations**, not post-fix measurements.
- Synthetic regression cases confirmed that the old implementation flagged same-direction candles and a prior doji as engulfing. These results established a semantic defect under the definitions below; they do not establish that every historical flagged event was false.

## Corrected definitions

The predecessor must be the immediately preceding five-minute candle, in the same session, with finite open, high, low and close for both candles. Otherwise all three patterns are NaN and their availability mask entries are false.

| Pattern | Conditions when the predecessor is available |
|---|---|
| `inside_bar` | Current high <= previous high and current low >= previous low. Equal highs and lows count as inside. |
| `bullish_engulfing` | Previous close < previous open; current close > current open; current open <= previous close; current close >= previous open. |
| `bearish_engulfing` | Previous close > previous open; current close < current open; current open >= previous close; current close <= previous open. |

Equal body boundaries are allowed, including an exactly equal-sized opposite-direction body. A doji or same-direction pair cannot be engulfing. A valid pair that does not match a pattern returns 0; a missing, non-finite, non-contiguous or cross-session predecessor returns NaN with a false mask.

The first current-session candle has no same-session predecessor, even when complete historical context exists. The second candle can have a valid pattern. The session-context builder independently rejects missing or out-of-order current candles; the lower-level feature-frame function also masks patterns across a gap.

## Availability and compatibility

- `build_v2_features` can return `status="available"` for a valid context while `all_features_available` is false. At 09:15 exactly the three pattern fields are unavailable when all other features are finite. A consumer requiring the complete 52-feature vector must check the mask; on a normal valid session its earliest complete vector is now the candle stamped **09:20**, closing at 09:25 IST.
- V2 feature names and the v1 model/schema remain unchanged. V2 feature **semantics** have changed; any later v2 dataset or model must record and use matching revised definitions and masks. Do not mix pre-fix and post-fix feature artifacts.
- Existing filtering still excludes future and late-available candles before building context. This fix uses no future candle, does not fill unavailable values, and does not change indicator calculations.

## Structure features and stitched boundaries

`structure_trend`, bullish/bearish BOS, bullish/bearish CHoCH and high/low liquidity sweeps retain their existing **carried, stitched-context** semantics. They are not current-session-only candle patterns:

- The prior 12-bar high and low and the trend state can include previous sessions. BOS/CHoCH compare the current close with those adjusted levels; liquidity sweeps compare the current high/low and close with them.
- Therefore these are signals relative to *synthetic adjusted levels*, not necessarily breakouts or sweeps of the real, unadjusted prior-session market levels. An opening signal, or the absence of one, can be caused by the adjustment. This is a material cross-session interpretation risk, not future-data leakage.
- A synthetic test with a prior bearish trend and a large positive opening gap produced a bullish CHoCH on unadjusted prices but no bullish CHoCH on stitched prices; the stitched result produced a high sweep where the unadjusted result did not. A flat-trend case likewise produced bullish BOS on raw prices but not on stitched prices. These tests demonstrate sensitivity; they do not prove which definition is preferable.
- The `higher_high`, `higher_low`, `lower_high`, and `lower_low` features also continue comparing with the stitched prior candle at the open. Rolling indicators and ranges retain their documented stitched-context behavior; consecutive-direction counters remain session-only.

No structure-feature formulas were changed in this task. Before generating a v2 dataset, explicitly approve whether synthetic stitched structure or real-level/session-scoped structure is desired and validate its boundary behavior. The calendar and historical data-availability issues in the validation report also remain unresolved; this fix alone is not a dataset-generation approval.

## Files changed

- `src/features/feature_builder_v2.py`: same-session, contiguous, finite-input pattern availability and opposite-direction engulfing.
- `tests/test_feature_builder_v2.py`: synthetic pattern, boundary, gap, structure-sensitivity and mask-invariance tests.
- This report.

## Verification

- Before the fix, the new targeted regression tests reproduced six assertion failures across opening availability, same-direction/doji engulfing, missing history and stitched-open cases.
- After the fix: `python -m unittest tests.test_feature_builder_v2 tests.test_session_context tests.test_prediction_availability_gate` — **47 tests passed**. Tests use synthetic candles; the v1 gate uses a stub classifier, not LightGBM.
- Tests cover bullish and bearish engulfing, equal and non-enclosing boundaries, same-direction and doji cases, first and second session candles, missing/incomplete predecessors, a stitched overnight boundary, carried structure sensitivity, prefix/future-price and mask invariance, and existing session-context and v1 serving-gate behavior.
- Pylance syntax checks: no syntax errors in the modified Python source or test file.
- Current model and production schema hashes match the previously recorded hashes. No historical raw or processed data was read or modified for this task; no dataset was generated, no LightGBM model was trained or evaluated, and no broker request was made. No `.env` file was read.
