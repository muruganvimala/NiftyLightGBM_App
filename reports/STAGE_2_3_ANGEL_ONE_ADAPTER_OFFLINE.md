# Stage 2.3: Angel One adapter offline integration

## Result

Implemented a **fail-closed adapter shell and offline response mapper**.
The adapter structurally implements `IMarketDataProvider` and accepts an
injected object with the existing historical fetcher's call shape, but it does
**not** call that fetcher. A complete fetch integration is blocked by
unverified provider semantics and missing raw-response provenance; it would
be misleading to claim that data retrieval is connected or V2-ready.

Changed files:

* [src/angel/market_data_provider.py](../src/angel/market_data_provider.py)
* [tests/test_angel_market_data_provider.py](../tests/test_angel_market_data_provider.py)
* This report.

Existing collectors, feature code and production artifacts are unchanged.
The new module does not import the existing client, its settings or the
fetcher at runtime.

## Existing fetcher and mapping

[HistoricalDataFetcher](../src/angel/historical_data.py) invokes
`client.request(client.client.getCandleData, params)` with the configured
interval and resolved symbol token. It collects response `data` rows in
`[timestamp, open, high, low, close, volume]` order, combines request
windows, parses timestamps, localizes naive values to IST or converts aware
values to IST, converts numeric columns, and returns a DataFrame. Its
date-oriented request interface also does not by itself guarantee the exact
arbitrary datetime range and interval in the provider-neutral interface.

Critically, the returned DataFrame does not retain the original timestamp
strings, exact response bytes, or per-response retrieval times. A single
returned frame can combine multiple responses. Hashing that frame or a
re-serialized SDK response would not be a hash of the raw response bytes,
and inventing retrieval timestamps would be incorrect. The adapter therefore
does not call the existing fetcher even if its capability check is bypassed.
Future integration requires a provenance-preserving data path that leaves
existing collector behavior intact, plus the outstanding vendor evidence.

For supplied **raw response bytes**, `map_raw_response` performs this
offline mapping:

| Angel field / supplied context | `Candle` field |
|---|---|
| Caller-supplied instrument, series and requested interval | `instrument`, `series`, `interval`; these are context, not independently verified mappings |
| Constant adapter identity | `provider = "angel_one"` |
| Original row timestamp string | `raw_timestamp` unchanged |
| No verified timestamp rule | `timestamp_timezone = None`, timezone status `UNKNOWN`, convention `UNKNOWN`, convention status `UNKNOWN`, normalized `timestamp = None` |
| Row open, high, low, close | Validated finite positive numeric values with valid OHLC relationships |
| Row volume | Finite non-negative numeric value, or `None` when explicitly null; zero remains zero |
| Explicit caller-supplied timezone-aware observation time | `retrieved_at`; not a claimed first-publication time |
| SHA-256 of exact input bytes | `raw_response_sha256` for each row in that response |

The mapper requires a successful response, a nonempty data list and six fields
per row. Malformed or invalid rows raise `AngelAdapterError`; they are not
silently repaired. It does not authenticate the bytes, independently validate
the instrument/series mapping, establish a timestamp rule, verify session
coverage or prove publication time. It does not fabricate a timestamp,
candle or volume.

## Capability and readiness gates

`capabilities()` returns `UNKNOWN` for native historical, native live candle
and live quote capabilities for every requested instrument, series and
interval. In particular, five-minute native historical capability remains
`UNKNOWN`. This conservative runtime status does not contradict the
documented availability of five-minute requests in
[Stage 1.8](STAGE_1_8_ANGEL_ONE_CANDLE_CAS_AUDIT.md): precise NIFTY candle
semantics, point-in-time behavior and safe provenance are still unverified.

`fetch_history()` calls the capability gate before touching the injected
fetcher. Unknown capability raises `CapabilityError`. If that gate is
artificially made verified, a separate `AngelAdapterError` still prevents
fetching because the current fetcher cannot provide the required provenance.
There is no production override in this stage. Offline-mapped candles also
fail the neutral grid validator because timestamp timezone and convention
remain unknown.

The existing calendar coverage, session-context and CAS restrictions remain
unchanged. This stage does not clear dataset generation or live predictions.

## Tests

Executed:

```text
python -m unittest -v tests.test_market_data tests.test_angel_market_data_provider
Ran 22 tests
OK
```

Tests use only synthetic response bytes and a mocked fetcher. They check
interface compatibility, unknown capability gating before fetch, the
independent provenance blocker, exact-byte hashing, timestamp uncertainty,
zero versus missing volume, invalid OHLC/volume, malformed/error responses,
and timezone-aware retrieval metadata. Pylance reported no diagnostics for
the test file; the adapter had only informational unused-argument diagnostics
for interface parameters that are deliberately unused while fetching is
disabled.

Only the relevant offline tests were run. No broker request, credential or
`.env` access, network connection, order operation, package installation,
dataset generation or model training occurred.
