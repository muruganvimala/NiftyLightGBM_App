# NIFTY 50 Processed Feature Documentation

The processed dataset is saved at
`data/processed/nifty_ml_dataset.csv`. It contains 75 features plus
`timestamp` and numeric `target`.

## Target

- `0 = DOWN`
- `1 = SIDEWAYS`
- `2 = UP`

A target is the next completed candle close relative to the current close:

- UP: next close / current close - 1 > 2 bps
- DOWN: next close / current close - 1 < -2 bps
- SIDEWAYS: absolute next return <= 2 bps

No target is created when the next timestamp is missing or is not exactly five
minutes after the current timestamp. Overnight and missing-intrabar transitions
therefore have no label.

## Causality

All features are built from OHLC and timestamp data through candle `t`.
The feature builder processes contiguous five-minute blocks separately, resetting
indicators and rolling structures at overnight and missing-candle boundaries.
It does not forward-fill OHLCV or invent missing intervals. Raw source index
volume is never used as a feature.

## Price action

- Open, high, low, close
- Candle body and body percentage
- Upper wick and lower wick
- High-low range and range percentage
- Bullish/bearish state
- Consecutive bullish/bearish run counts
- Inside bar
- Bullish and bearish engulfing patterns
- Previous close return
- Causal returns over 1, 3, 6 and 12 candles

## Technical indicators

- EMA 5, 9, 20 and 50
- Distance from each EMA
- RSI 7 and 14
- MACD 12/26
- MACD signal 9-period
- MACD histogram
- ATR 14 and ATR percentage
- ADX 14
- Bollinger middle, upper, lower, width and percent-b
- Rate of change over 3, 6, 12 and 24 candles

## Market structure

- 12-candle and 36-candle rolling support/resistance
- Distance to rolling support/resistance
- Rolling range
- Higher high/lower high
- Higher low/lower low
- Break of Structure (BOS)
- Change of Character (CHoCH)
- Liquidity sweeps of prior rolling highs/lows
- Structure trend state

## Warm-up and gaps

Indicator-specific warm-up rows are removed because they lack complete feature
values. This is the only row removal applied for unavailable feature values.
The processed dataset is chronological and contains no source volume or VWAP
features because Angel One returns zero index volume for every downloaded candle.

## Separate derivatives research features

These features are experimental and are not added to the 75-feature production
schema.

### Futures

Futures OHLCV is retrieved for one current-master NIFTY `FUTIDX` token at a
time. Exact five-minute timestamps are required to align a completed futures
bar to an index bar. Price return, high-low range percentage, prior-20-bar
relative volume, and session VWAP distance are computed from the futures
contract's own data. VWAP uses that contract's actual traded volume and
resets at the session boundary; it never uses zero-volume index data.

When historical OI exists, additional features are the change and percentage
change in OI and two price-up/OI-up or price-down/OI-up flags. Missing OI stays
missing; it is not interpolated. Rolling state resets at timestamp gaps and
contract changes. Contract-specific bars are not joined across expiries unless
an explicit roll schedule and contract history are available.

### Options

The collector stores current `FULL` quotes for CE and PE contracts in one
expiry. The feature builder derives total call/put OI, put/call OI ratio,
change in OI from the preceding approximately five-minute complete snapshot,
the highest-OI call/put strike, top-three strike OI concentration, and
spot-relative distances to the two OI walls. The OI change is unavailable
unless both adjacent snapshots cover the same contract at a five-minute
cadence. Totals and ratios are not fabricated for partial option-chain
snapshots.

For each index candle timestamp `t`, the decision time is `t + 5 minutes`.
An options snapshot is eligible only when its full collection completed by
that decision time, every quote was retrieved by collection completion, each
request retrieval time and exchange feed time are retained, and the oldest
contract feed time is within five minutes of the conservative availability
time. That availability time is the later of collection completion and the
newest exchange feed timestamp, so a feed timestamp later than its individual
request-return time is not used prematurely. `merge_asof` is backward-only
with a five-minute tolerance. Missing, stale, future, or incomplete snapshots
yield unavailable features; they are not forward-filled. Since collection
retrieval time is recorded, a snapshot captured later cannot be
retrospectively attached to the production history.

### Known availability constraints

SmartAPI documents historical OI for live F&O contracts, with one token per
request and response records containing `time` and `oi`. It does not document
a bulk historical options-chain archive or a continuous futures history that
resolves contract rolls. Current FULL quotes expose contract-level
`opnInterest`, `tradeVolume`, and exchange timestamps, but are snapshots only.
Consequently, a historical derivatives-enhanced model cannot be trained
honestly over the full 2024–2026 index dataset unless a point-in-time archive
or sufficiently complete contract history is collected.
