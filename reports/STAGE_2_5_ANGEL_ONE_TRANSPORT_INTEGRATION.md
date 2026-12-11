# Stage 2.5: Angel One provenance-aware transport integration

## Result

Added an offline-testable response-boundary capture layer. It accepts a
response object supplied by its caller; it does **not** create requests,
connect to a broker, import or execute the SDK, or enable production
fetching. Existing collectors and the Stage 2.3 capability gate are
unchanged.

Changed files:

* [src/angel/provenance_transport.py](../src/angel/provenance_transport.py)
* [tests/test_angel_provenance_transport.py](../tests/test_angel_provenance_transport.py)
* This report.

## Integration boundary

Inspection of installed `smartapi-python` 1.5.5 source, without importing
or executing it, confirms that `SmartConnect._request` receives a
`requests.Response` and JSON-decodes `r.content`. The appropriate future
integration point is after the response body is available and before that
decoding. The existing [AngelClient](../src/angel/angel_client.py) and
[HistoricalDataFetcher](../src/angel/historical_data.py) see decoded SDK
results and cannot recover the original body. See
[Stage 2.4](STAGE_2_4_ANGEL_ONE_RAW_PROVENANCE.md) for the boundary and
SDK-version limitations.

This stage does not intercept or modify the SDK. No request transport,
credential handling, retries, rate limiting, persistence or SDK hook is
provided. A future integration needs separate authorization and must call
the capture layer once for every actual returned HTTP response, including
failed attempts; redirects and retries are not automatically intercepted.
A transport failure without an HTTP response must be surfaced separately:
the layer does not fabricate a response or status.

## Capture and parsing

`capture_attempt` accepts the Stage 2.4 request context and a response
object with `content`, `status_code` and `headers`:

1. Reads the response body as bytes once, then immediately records the
   current UTC time by default. A clock can be injected for offline tests.
   The time is the local observation after reading the body, not the
   provider's first publication time. If the response was already buffered
   before this call, it is not necessarily the actual network-arrival time.
2. Selects only the Stage 2.4 allowlisted response headers and creates one
   immutable `CapturedHTTPResponse`, which hashes those exact supplied body
   bytes. Authentication headers and cookies are not retained.
3. Returns a `CapturedAttempt` associating that capture with its request.
   It does not decode JSON or call a response's `json()` method.
4. `CapturedAttempt.parse()` passes the **same capture** to the existing
   Stage 2.4 parser. Failed HTTP/API responses and malformed bodies remain
   represented; the capture remains available even if parsing raises.
5. For a request explicitly labeled `FIVE_MINUTE`,
   `map_five_minute_candles()` checks HTTP/API and parse status, maps the
   same bytes using the Stage 2.3 mapper, and rejects a mismatch between
   any candle's response hash and the captured response hash.

The five-minute mapping records the **requested** interval; it does not
verify that the provider actually supplied correct five-minute candles or
enable the unknown native capability. Mapped candle timezone and start/end
semantics remain `UNKNOWN`. No publication time, finality, session coverage,
series identity or missing candles are inferred.

The captured byte boundary is the response entity body as exposed by the
HTTP client. With `requests`, content decoding may already have occurred;
the hash is not a hash of compressed wire packets. Accessing `.content` on a
streaming live response could itself read from the network: this stage used
only mocks and does not provide or activate such a response source.

## Verification

```text
python -m unittest -v tests.test_angel_provenance_transport tests.test_angel_raw_historical_response tests.test_angel_market_data_provider tests.test_market_data
Ran 39 tests
OK
```

Tests use synthetic bytes and mocked responses/transport. They verify
body-before-clock ordering, UTC observation time, allowlisted headers,
separate attempts, HTTP/API failures, malformed bodies, capture retention on
parser exceptions, same-byte parser/mapper use, hash mismatch rejection,
unknown candle semantics and no fabricated HTTP response for a transport
exception. Pylance reported no diagnostics for the two new Python files.

No broker or other network requests, SDK execution, credential or `.env`
access, package installations, raw-data or V1/calendar changes, V2 dataset
generation or model training occurred.
