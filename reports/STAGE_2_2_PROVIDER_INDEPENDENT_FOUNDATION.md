# Stage 2.2: Provider-independent market-data foundation

## Scope and files

* [src/market_data.py](../src/market_data.py): independent candle model,
  provider protocol, capability statuses and offline batch validation.
* [tests/test_market_data.py](../tests/test_market_data.py): synthetic candles
  and mocked-provider tests.
* This report.

The existing Angel One fetcher, feature pipeline, calendar and datasets were
not changed. There are no broker adapters, network calls or production
call-site changes in this stage. In particular, this foundation is not yet
wired into V1 or V2 and does not clear either provider for V2 use.

The design follows the constraints in
[Stage 1.9](STAGE_1_9_DUAL_PROVIDER_DESIGN.md) and
[Stage 2.0](STAGE_2_0_SAMCO_FIVE_MINUTE_VERIFICATION.md). Existing
`DataCleaner` and session validation were inspected. They are not reused here
because the cleaner assumes IST for naive timestamps and rejects missing
volume; the V2 helper operates on dataframes and has session-specific
dependencies. This layer preserves unknown semantics and missing volume
without changing either existing behavior.

## Contracts

`IMarketDataProvider` is a Python protocol with a capability query scoped to
instrument, series and interval, and a historical-fetch method. It defines
no broker implementation, credential handling, order operations or live
stream implementation. `ProviderCapabilities` defaults native historical,
native live candles and live quotes to `UNKNOWN`; `NOT_SUPPORTED` is
distinct from unknown. `require_native_history` rejects anything other than
`VERIFIED`. Callers must invoke this gate before fetching: the protocol cannot
enforce it on arbitrary implementations. Even a verified capability is not
proof that timestamps, completeness or point-in-time semantics are verified.

No capability for Samco five-minute candles is asserted. The verified Angel
One documentation identified in Stage 1.9 likewise is not represented as an
implemented adapter or as proof of production readiness.

`Candle` is immutable and preserves provider, instrument, series, interval,
raw timestamp, timezone and its evidence status, start/end convention and
its evidence status, optional normalized timestamp, OHLC, optional volume,
retrieval time and response SHA-256. `None` volume is retained separately
from zero. Raw records with unknown or assumed timestamp semantics may be
represented, but cannot pass batch validation for use on an expected grid.
Retrieval time records an observation, not first publication or finality.

## Validation behavior

`validate_candles` raises `CandleValidationError` instead of repairing data:

* OHLC must be finite and positive, with valid high/low relationships;
  present volume must be finite and non-negative, while `None` remains absent.
* Timestamp timezone and start/end convention must be marked verified,
  normalized timestamps and retrieval times must be timezone-aware, and
  response hashes must have SHA-256 hexadecimal shape.
* Duplicate instants, out-of-order observations, mixed provider/instrument/
  series/interval/convention and malformed provenance are rejected.
* The supplied, ordered expected grid is compared exactly to observed
  instants, detecting missing and unexpected timestamps, including missing
  first or last rows and empty batches. No candle or volume is fabricated.

The caller must supply the **complete authoritative expected grid** for the
intended scope, using the existing verified calendar and its relevant session
policy. The validator does not infer a calendar, sessions, breaks or a grid
from observed data. A partial or incorrectly supplied grid cannot certify
completeness. Expected instants and observations are compared in UTC; a grid
may include explicitly supplied separate sessions without assuming overnight
candles.

## Limitations

Evidence status is supplied by the eventual adapter; validation does not
independently authenticate vendor documentation, verify a timezone name or
prove that a normalized timestamp matches the raw timestamp. The SHA-256
field's format is checked, but this module does not receive raw response bytes
and cannot recompute the hash. Adapters must verify these associations and
record actual observation times.

No automatic gating is applied to direct calls to a provider's protocol
method. No calendar lookup, session eligibility check, instrument resolution,
revision store, publication-delay guarantee, CAS policy or historical/live
availability policy is implemented here. Those must be integrated and
tested before production use. Unknown vendor timestamp, index-series,
revision and CAS behavior and the existing calendar-coverage limitation remain
unresolved; this work does not change the V2 readiness decision.

## Tests and verification

Executed from the project root:

```text
python -m unittest -v tests.test_market_data
Ran 13 tests
OK
```

Tests cover invalid prices and OHLC relationships, invalid and missing/zero
volume, duplicate timestamps including equivalent instants in different
offsets, out-of-order data, missing and unexpected grid entries, separate
session grids, malformed grids and provenance, unknown timestamp semantics,
mixed identities, and mocked unknown/verified capability handling. All data
is synthetic; no provider connection was made.

The Pylance file-syntax tool could not locate the newly created files in its
user-file view. The focused unittest run successfully imported and executed
both files. No full suite was run, as only relevant offline tests were
requested. No credentials or `.env`, broker APIs, raw candles, production
datasets, model training, calendar modification or package installation were
used.
