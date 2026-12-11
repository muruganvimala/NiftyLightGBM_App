# NIFTY Index Collection Failure Investigation

**Incident:** 2026-12-10, approximately 09:34 Asia/Kolkata  
**Scope:** Offline code, application log, quality report, local instrument-master
cache, and existing quote data review. No authentication or broker request was
made for this investigation. `.env` was not inspected.

## Sources inspected

- [`index_data.py`](../src/angel/index_data.py)
- [`angel_client.py`](../src/angel/angel_client.py)
- [`historical_data.py`](../src/angel/historical_data.py)
- [`instrument_master.py`](../src/angel/instrument_master.py)
- [`derivatives_scheduler.py`](../src/angel/derivatives_scheduler.py)
- [`settings.py`](../config/settings.py)
- [`test_pipeline.py`](../tests/test_pipeline.py)
- [`application.log`](../logs/application.log)
- [`nifty_derivatives_data_quality.json`](./nifty_derivatives_data_quality.json)
- [`nifty_options_snapshots.csv`](../data/raw/options/nifty_options_snapshots.csv)

## Executive summary

The index failure happened during the SDK call to `getCandleData`, before
historical response parsing or candle validation. The 09:34 application log
records three retry warnings and then an `AngelAPIError`; it does not record
the SDK exception type, message, HTTP status, or response body. The next
futures candle request also logged an SDK-call failure, but succeeded on retry.

The evidence supports a **transient or request-specific exception raised by
the SmartAPI SDK during the index candle request** as the most likely failure
class. The subsequent futures retry makes a transient transport/service issue
plausible. It does **not** establish whether the index request was rejected
because of its exchange/token, or whether the exception was network-, HTTP-,
or server-side. The exact underlying root cause is not recoverable from the
current logs.

The local instrument-master cache maps NIFTY 50 to NSE / AMXIDX / token
`99926000`; the incident log independently confirms that the resolver selected
NSE and symbol `Nifty 50`. Both index and futures use the same historical
candle fetcher and interval/date formatting. The futures request uses NFO and
the futures token `58875`, and the 09:34 quality report says that it completed.

Separately, options rows contain `1970-01-01T05:30:00+05:30` trade times.
`_parse_quote_timestamp` parses this as a real date; missing or zero/unset
trade values should remain missing rather than become an epoch observation.
This sentinel is not used for quote-feed freshness, but it inflates stale
trade-time diagnostics and should be normalized at parsing.

## Evidence and request comparison

The prospective index collector calls `HistoricalDataFetcher.fetch()` with the
resolved index token, the current local trading date as both start and end,
and the resolved exchange. That fetcher calls the read-only facade's
`getCandleData` with:

| Request field | Index request for this incident |
|---|---|
| SmartAPI method | `getCandleData` |
| exchange | `NSE` |
| token | `99926000` in the local instrument-master cache |
| symbol/instrument type | `Nifty 50` / `AMXIDX` |
| interval | `FIVE_MINUTE` |
| fromdate | `2026-12-10 09:15` |
| todate | `2026-12-10 15:30` |

`fromdate` and `todate` are formed using Asia/Kolkata datetimes, then formatted
as `%Y-%m-%d %H:%M` without an explicit UTC offset. The API response timestamps
are subsequently parsed and normalized to Asia/Kolkata; naive response
timestamps are localized to IST.

The successful futures request uses the same `HistoricalDataFetcher`,
`getCandleData` method, interval, date window, and time formatting. It differs
in instrument: exchange `NFO`, futures token `58875`, symbol
`NIFTY29DEC26FUT` / `FUTIDX`. The quality report records four futures rows
received, three complete rows accepted, one incomplete row rejected, and
successful retrieval/availability at `09:34:36.138004+05:30`.

The record establishes the configured request and cached token, but the
incident log does not include the serialized request. The cached instrument
master is not itself proof that Angel One accepted the token on the incident
request.

## Failure stage and loss of the underlying error

At `09:34:17.801`, `09:34:20.364`, and `09:34:24.502`, the application log
records `SmartAPI request failed (1/3)`, `(2/3)`, and `(3/3)`. At
`09:34:30.992`, the index collector records only
`fetch_index_candles (AngelAPIError)`. This wording corresponds to the
exception branch in `AngelClient.request`, where the SDK call raised an
exception. It is not the log wording used when the SDK returns a dictionary
with `status: false`.

The incident log shows an effective retry limit of three, so the loop makes up
to four total attempts (the first call plus three retries). Each raised
exception is retried and the final one is wrapped as
`AngelAPIError("SmartAPI request failed after retries.")` with the
original exception chained as `__cause__`.

The original error is not visible because:

1. `AngelClient.request` does not log the exception type/message and replaces
   the final exception message with a generic one.
2. `ProspectiveIndexCandleCollector.collect` logs the stage and top-level
   exception type only; it does not include the exception or traceback.
3. `DerivativesCollectionScheduler.collect_once` also logs only the exception
   type for the index source and does not include chained exceptions.
4. The index quality record keeps the stage and top-level exception type, not
   the cause or safe diagnostic message.

The JSON quality record confirms index status `failed`, stage
`fetch_index_candles`, and type `AngelAPIError`; no raw response/error is
stored. The application log also shows the following futures candle call
encountering one SDK-call exception and succeeding on retry. That supports a
transient failure hypothesis, but cannot distinguish transport failure from a
request-specific SDK/HTTP error.

## Input and response validation assessment

- The date window is one date, so it is within the existing maximum seven-day
  request-window rule.
- The interval is the shared setting `FIVE_MINUTE`.
- The request is built with a timezone-aware IST datetime and a timezone-free
  string, consistent with the existing historical fetcher and successful
  futures path.
- The NIFTY index is resolved by exchange, name, and instrument type rather
  than a hardcoded token. The local cache contains one matching NSE / NIFTY /
  AMXIDX record, token `99926000`.
- The historical fetcher validates the response `data` field and candle-row
  width, then normalizes timestamps. The prospective collector independently
  validates date, time alignment, ordering, duplicates, completion, OHLCV, and
  availability.
- These response checks could not have caused this specific failure: the
  recorded failing stage is `fetch_index_candles`, before those checks execute.
- An empty but syntactically valid candle result would reach the fetcher's
  `No candles` `HistoricalDataError`, not produce this `AngelAPIError`.

## Retry policy risk

The retry policy is broader than is safe:

- All exceptions raised by the SDK operation are retried, without distinguishing
  connection/timeouts or server failures from permanent client-side failures
  such as HTTP 4xx or malformed request errors.
- Returned `status: false` responses not matching the substring checks for
  authentication/token/API-key or rate/limit are also marked retryable.
- Error classification by searching message text for `"auth"`, `"token"`,
  `"invalid api"`, `"rate"`, or `"limit"` can misclassify new or ambiguous
  provider messages.

The incident's retry log indicates the raised-exception path, so the exact
retry classification cannot be assessed without the original exception class
and status code. Retries are appropriate for transient timeouts, connection
resets, 429s, and selected 5xx responses; permanent validation/authentication
and other 4xx errors should fail promptly. Use bounded retries and preserve the
existing request throttle.

## Safe diagnostic logging recommendation

Record a sanitized, structured diagnostic at the API boundary and propagate
it to the index failure quality record. Useful fields:

- Operation name (`getCandleData`), attempt number, and configured retry limit.
- Exchange, public instrument token, interval, and requested date/time window.
- Exception class and a credential-redacted message.
- HTTP status and provider error code/message, if available and safe.
- Whether the error was classified retryable and why.
- Final failure stage and collection timestamp.
- A redacted traceback for the final failure.

Do not log SDK objects, request/response headers, cookies, authorization
headers, JWT/feed/refresh tokens, API keys, PINs, TOTP values, or raw request
payloads that could contain credentials. Use an allowlist for response fields
and redact secrets from exception text and traceback before logging or writing
quality JSON. Keep the chain for debugging, but do not emit its unfiltered
representation.

## Options trade-time epoch finding

The active options CSV includes `1970-01-01T05:30:00+05:30` for PE contracts in
the Dec 7 and Dec 10 snapshots. The 09:34 quality report shows the minimum
`option_trade` timestamp as `1970-01-01T00:00:00+00:00`, counts it as a valid
timestamp, and consequently reports a very large stale-trade age.

In the collector, `exchTradeTime` is parsed only when it is a nonempty string.
`_parse_quote_timestamp` first tries `%d-%b-%Y %H:%M:%S`, then generic pandas
parsing; the epoch-formatted string is successfully localized as IST and
returned as a valid `Timestamp`. An absent or non-string numeric zero currently
becomes `NaT` because the collector skips parsing; the stored epoch string is
therefore consistent with an upstream string sentinel or a zero converted to
that string by the SDK/provider. The raw quote payload was not retained, so
which producer encoded it cannot be proven from the CSV alone.

Treat known unset sentinels (including the epoch date) as missing **for the
trade-time field only**. Preserve legitimate older trade timestamps, since
they describe last trade time and do not by themselves make a fresh feed quote
stale. Do not substitute retrieval time or current time. Continue to require a
valid feed timestamp for quote freshness.

## Recommended offline regression tests

Existing focused tests cover retrying a returned rate-limit response,
historical timestamp conversion, stale trade time not invalidating a fresh
feed, and missing trade-time diagnostics. Four selected offline tests passed
during this investigation. They use fakes/mocks; no broker request occurred.

Add these tests before applying the recommended logging/retry/parser changes:

1. **Raised SDK exception diagnostics:** fake `getCandleData` raises a synthetic
   timeout; assert the original safe type/message and attempt count are
   recorded after bounded retries, with sensitive header/token fixtures
   redacted.
2. **Non-retryable exception:** fake a permanent HTTP 4xx/validation exception;
   assert only one attempt and safe diagnostics.
3. **Retryable exception:** fake a timeout or 5xx followed by success; assert
   retry and throttle behavior.
4. **Returned error response:** cover explicit rate-limit, authentication, and
   unknown `status: false` responses, asserting classification and retry
   counts.
5. **Index request contract:** inject a fake historical API and fake
   instrument master; assert the exact exchange, token, interval, and
   `fromdate`/`todate` arguments, without authentication or network access.
6. **Option trade-time sentinels:** test the epoch-formatted string, numeric
   zero, string `"0"`, empty/missing value, and a legitimate older date.
   Sentinels should become missing, while valid historical trade times remain
   recorded and never affect feed-freshness validation.

## Offline test results

Command run with `PYTHON_DOTENV_DISABLED=1`:

```powershell
python -m unittest tests.test_pipeline.AngelClientTests.test_request_throttling_and_retryable_status tests.test_pipeline.DataValidationTests.test_historical_parser_converts_timestamp_and_rejects_bad_rows tests.test_pipeline.DerivativesFeatureTests.test_old_trade_time_does_not_make_fresh_option_feed_stale tests.test_pipeline.DerivativesFeatureTests.test_missing_feed_is_rejected_but_missing_trade_time_is_reported
```

**Result: 4 tests passed.** A separate offline parser probe confirmed that
`"01-Jan-1970 05:30:00"` currently parses as `1970-01-01T05:30:00+05:30`,
while `"0"` and an empty string raise a timestamp parsing error if passed
directly. The collector skips parsing non-string and blank trade values.

No source code, production model, or production dataset was modified. No
collector or scheduler was run.

## Original investigation conclusion

**Most likely failure class:** a transient or request-specific exception from
the SDK while executing the index `getCandleData` request. Supporting facts
are the SDK-exception retry log wording and a subsequent futures candle call
that succeeded after one SDK-exception retry. The exact exception and root
cause remain unproven because the original exception details were discarded
from operational logs.

## Implemented changes and verification

The two confirmed improvements were implemented without making a broker
request, invoking a collector or scheduler, training a model, changing
production datasets/model artifacts, or inspecting `.env`.

### SmartAPI diagnostics and retries

- Added shared redaction and safe exception-formatting helpers in
  [`diagnostics.py`](../src/utils/diagnostics.py). They redact credential-like
  assignments, authorization/cookie headers, bearer tokens, and configured
  sensitive environment values from exception messages and tracebacks.
- `AngelClient.request` now records structured diagnostics for SDK exceptions
  and provider error responses. Candle diagnostics include only allowlisted
  public request parameters (`exchange`, `symboltoken`, `interval`, `fromdate`,
  `todate`); headers and other request fields are excluded.
- Retryable transport errors (timeouts and connection failures) and selected
  transient HTTP statuses (408, 425, 429, and 5xx) retain bounded retries.
  Permanent HTTP statuses, authentication/validation responses, and unknown
  SDK/provider failures do not retry. The original SDK exception remains
  chained as `__cause__`; the final diagnostic contains its safe type,
  message, traceback, retry classification, and attempt metadata.
- The index collector writes the attached safe API diagnostic alongside the
  failure stage and collection timestamp in its quality result and structured
  log. The scheduler's options failure logging uses the same safe traceback
  formatter.

### Options trade timestamp parsing

- Optional `exchTradeTime` values that are zero-like, empty, missing,
  malformed, or on the Unix epoch date now become `NaT`.
- Valid trade timestamps remain preserved. Trade-time age remains diagnostic
  only; feed and underlying timestamps continue to determine quote freshness.
- Required exchange-feed timestamps remain strict, and no timestamp is
  substituted with retrieval or current time.

### Offline verification

Ran the focused tests with `PYTHON_DOTENV_DISABLED=1`; all 9 passed. The cases
cover:

- Timeout exception retries, preserved safe diagnostics, allowlisted candle
  request parameters, and redaction of API-key, bearer-token, and header
  fixtures.
- Non-retryable HTTP 400 and validation responses stop without retrying;
  transient rate-limit responses retry and succeed.
- Index failure quality output retains stage, collection time, and the
  attached diagnostic.
- Valid trade timestamps are preserved; zero, blank, missing, malformed, and
  epoch-sentinel values become missing.
- A fresh complete option snapshot remains valid when trade timestamps are
  missing, and a valid older trade timestamp does not make a fresh feed stale.

The following changed Python files also passed `py_compile`:
`src/utils/diagnostics.py`, `src/angel/angel_client.py`,
`src/angel/index_data.py`, `src/angel/derivatives_data.py`,
`src/angel/derivatives_scheduler.py`, and `tests/test_pipeline.py`.

The new tests use fake SDK responses and local fixtures only. No live behavior
was verified; the original incident's exact cause remains unknown because its
original SDK exception was not retained.
