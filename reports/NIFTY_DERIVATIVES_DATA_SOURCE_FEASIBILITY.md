# NIFTY Futures and Options Data-Source Feasibility

## Status

The existing Angel One SmartAPI integration can collect read-only NIFTY futures
OHLCV and historical OI for a selected NFO contract, and current NIFTY option
OI/volume snapshots for resolved CE/PE tokens. It does **not** provide a
documented bulk historical options-chain archive or a documented continuous
futures history with expiry-roll mapping. Therefore these sources do not
currently support a full-period 2024–2026 derivatives-enhanced backtest.

The current production index data, 75-feature schema, trained model, and
untouched test results remain unchanged. No order-placement, modification, or
cancellation methods are used.

## Verified SDK surface

The installed `smartapi-python` SDK is version 1.5.5. Its `SmartConnect`
exposes `getCandleData(historicDataParams)`,
`getMarketData(mode, exchangeTokens)`, `getOIData(historicOIDataParams)`,
`optionGreek(params)`, and `oIBuildup(params)`. This project uses only
`getCandleData`, `getOIData`, and `getMarketData` for read-only collection.
The installed SDK has no `optionChain` method.

## Endpoint matrix

| Data | Documented endpoint / SDK method | Request and response facts | Finding |
|---|---|---|---|
| Futures OHLCV | `/rest/secure/angelbroking/historical/v1/getCandleData`; `getCandleData` | Historical candle request uses `exchange=NFO`, a current-master `symboltoken`, `interval=FIVE_MINUTE`, `fromdate`, and `todate`. Candle rows are timestamp plus OHLC and volume. | Supported per contract. No continuous-roll series is supplied by the endpoint. |
| Futures OI | `/rest/secure/angelbroking/historical/v1/getOIData`; `getOIData` | Request uses `exchange=NFO`, `symboltoken`, interval, and date range. Response `data` records contain `time` and `oi`. Angel One describes availability for **live F&O contracts**. | Supported per live contract. Expired-token/back-history availability is not promised. |
| Live option-chain quote fields | `/rest/secure/angelbroking/market/v1/quote`; `getMarketData("FULL", exchangeTokens)` | FULL response contains `data.fetched` and `data.unfetched`. Contract fields include token/symbol, LTP/OHLC, `exchFeedTime`, `exchTradeTime`, `tradeVolume`, and `opnInterest`. The documented limit is 50 symbols/request and one request/second. | Supports current per-contract snapshots after resolving tokens from the current master. Does not provide a historical chain archive. |
| NIFTY spot for options context | Same quote endpoint; `getMarketData("FULL", {"NSE": [resolved_index_token]})` | Uses the current-master NIFTY index token; fetched item supplies `ltp` and `exchFeedTime`. | Captured separately and timestamped with its own request/market times; rejected when stale or future-dated. |
| Option Greeks | `/rest/secure/angelbroking/marketData/v1/optionGreek`; `optionGreek` | Official request example is `{name, expirydate}`. Response sample fields include expiry, strike, option type, delta, gamma, theta, vega, implied volatility, and trade volume. The sample does not provide a historical timestamp or OI. | Not used for OI or time-series features. |
| OI buildup / gainers-losers | Official Top Gainers/Losers documentation shows `/rest/secure/angelbroking/marketData/v1/gainersLosers`, with `datatype` and `expirytype` (`NEAR`, `NEXT`, `FAR`). Types include daily OI gainers/losers and long-build/short-build states. Sample fields include `opnInterest` and `netChangeOpnInterest`. | Current derivatives screening output, not timestamped per-strike historical options data. | Not used for candle-aligned historical features. The SDK's `oIBuildup` helper is not required by this collector. |

Documentation sources:

- [SmartAPI Historical API](https://smartapi.angelone.in/docs/Historical)
- [SmartAPI Market Data API](https://smartapi.angelone.in/docs/MarketData)
- [SmartAPI Option Greeks](https://smartapi.angelone.in/docs/OptionGreeks)
- [SmartAPI Top Gainers/Losers and OI Buildup](https://smartapi.angelone.in/docs/TopGainers)

The source documentation is a JavaScript-rendered portal; endpoint details
above were verified in its official bundled documentation content and the
installed SDK, not inferred from similarly named methods.

The installed SDK route table maps `oIBuildup(params)` to
`/rest/secure/angelbroking/marketData/v1/OIBuildup`, while the official
Top Gainers/Losers documentation describes the `gainersLosers` endpoint and
its daily summary fields. Because those routes/semantics do not establish a
timestamped per-strike historical chain, neither endpoint is called here.

## Instrument-master validation

Contracts are selected from the current Angel One instrument master, never
from hardcoded tokens. Futures use `exch_seg=NFO`, `name=NIFTY`, and
`instrumenttype=FUTIDX`. Options use `exch_seg=NFO`, `name=NIFTY`, and
`instrumenttype=OPTIDX`; CE/PE type and strike are parsed from the symbol and
checked against the master. The cached master currently lists 268 option
contracts for its nearest expiry, in both CE and PE types. The strike field
uses the master scale divided by 100; the resolved strike is checked against
the strike encoded in the contract symbol.

## Collection and alignment rules

- Futures candles and historical OI are stored separately under
  `data/raw/futures/`; rows carry contract token, symbol/expiry, candle/OI
  market timestamps, actual retrieval timestamps, and `data_available_at`.
  Historical rows retrieved later are not treated as available at their old
  candle close.
- Options FULL quotes are requested in groups no larger than 50. A snapshot is
  saved only if every resolved token has a valid quote; an incomplete request
  is rejected as a whole.
- A resolved NIFTY index FULL quote is captured for underlying spot. Each option
  record preserves exchange feed/trade time and request retrieval time;
  underlying price, underlying feed/retrieval time, and snapshot completion
  are separate fields. Sources older than the configured maximum or later than
  full capture completion are rejected. `data_available_at` is the completion
  time of the validated capture.
- SmartAPI's FULL option response documents `opnInterest` and `tradeVolume`,
  but not a historical per-contract OI-change series. The collector records
  `change_in_open_interest` only as the difference from the preceding complete
  prospective snapshot for the same expiry/token set and also stores the
  actual elapsed minutes. It does not derive missing historical changes.
- Features for an index candle at timestamp `t` use the decision time
  `t + 5 minutes`. A chain snapshot is eligible only if its recorded
  availability is no later than that decision and both the option and
  underlying feed times are fresh. Futures features are backward/as-of aligned
  only after both price and OI data (when present) were actually available, and
  only within the configured staleness limit. No data are forward-filled
  beyond that limit, no missing candle/OI is fabricated, and contract
  rollovers are not guessed.

The `collect-derivatives` command schedules prospective collection on
five-minute boundaries during market hours by default, with a configurable
post-boundary delay. Weekends and comma-separated `NSE_HOLIDAYS` are skipped.
It reuses the authenticated client, bounded retries, and one-request-per-second
throttle (three retries by default, hard maximum five). Collection errors are
logged by type without logging credentials.
Mixed source success is reported as `partial`; the cycle is `failed` only when
both source collections fail.
CSV appends and schema migrations make timestamped backups before atomic
replacement and reject conflicting duplicate keys.

Output files and current CSV schemas:

- `data/raw/futures/nifty_futures_5min.csv`: `timestamp, open, high, low,
  close, volume, contract_token, contract_symbol, expiry, retrieved_at,
  data_available_at`.
- `data/raw/futures/nifty_futures_oi_5min.csv`: `timestamp, open_interest,
  contract_token, contract_symbol, expiry, retrieved_at, data_available_at`.
- `data/raw/options/nifty_options_snapshots.csv`: `snapshot_id, symbol_token,
  symbol, expiry, strike, option_type, expected_contract_count,
  source_timestamp, source_trade_timestamp, retrieved_at, open_interest,
  trade_volume, last_price, capture_completed_at, data_available_at,
  underlying_price, underlying_source_timestamp, underlying_retrieved_at,
  change_in_open_interest, oi_change_interval_minutes`.
- `reports/nifty_derivatives_data_quality.json`: per-source retrieval and
  quality summaries, including the latest scheduled-cycle status.
- `data/raw/instrument_master.json` is a reference-metadata cache, not
  additional market-candle history. The collector also requests one current
  NIFTY index quote to timestamp the options underlying; it does not append
  index candles or alter the production index files.
- `logs/application.log` is the rotating application log (up to five 5 MB
  backups).

Availability timestamps are conservative. Futures are no earlier than both
the recorded retrieval and candle completion. Option snapshots are no earlier
than the latest recorded market/feed/trade time, request retrieval, underlying
retrieval, or full-snapshot completion across the chain. Existing availability
metadata that predates those timestamps is advanced with a backup; malformed
non-empty timestamps fail validation instead of being guessed.

## Limitations

1. Historical futures data is tied to a single resolved expiry. A continuous
   series requires a real historical contract/roll map; stitching current
   tokens by expiry alone would be an unverified assumption.
2. Historical OI is documented only for live contracts. The current master
   contains live/future tokens, not a complete archive of past expired
   contracts.
3. Option-chain FULL quotes are current snapshots. They cannot be backfilled
   into the production history, even if a later quote reports a prior trade
   time, because retrieval availability at the old decision time is unknown.
4. The options Greek and OI-buildup feeds are not substitutes for historical,
   per-strike, point-in-time OI snapshots.
5. Any validation/model comparison remains blocked until genuinely
   time-aligned derivative coverage passes the predeclared coverage gate.

## Live read-only verification

On 2026-12-07 the project authenticated through the existing environment-backed
client and made read-only calls only:

- NIFTY29DEC26FUT: 307 five-minute OHLCV bars and 307 OI records for
  2026-12-01 through 2026-12-04.
- NIFTY options expiry 2026-12-08: all 268 resolved CE/PE tokens returned
  FULL quotes in six requests.

The prospective scheduler was added and verified offline; it was not started
during the latest audit. The refreshed development-only audit found no usable
overlap: all 307 historical futures bars were retrieved after their market
timestamps, and the sole options snapshot is later than the development
period. The legacy options rows lack saved underlying quote timestamps and
observed inter-snapshot OI changes, which remain missing. No model or test
evaluation was performed.

No order-placement, modification, or cancellation method was invoked. See
[nifty_derivatives_data_quality.json](./nifty_derivatives_data_quality.json)
and [NIFTY_DERIVATIVES_EXPERIMENTS.md](./NIFTY_DERIVATIVES_EXPERIMENTS.md)
for actual quality and chronology coverage.
