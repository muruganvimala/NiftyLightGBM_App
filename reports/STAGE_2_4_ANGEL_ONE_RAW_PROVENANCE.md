# Stage 2.4: Angel One historical response provenance

## Result and scope

Added an offline-only response-capture model and parser. It retains each
response independently, including HTTP or API failures and malformed bodies.
There is **no transport implementation, broker connection, production fetch
path or collector integration**. The Stage 2.3 adapter's fetch gate remains
unchanged and disabled.

Changed files:

* [src/angel/raw_historical_response.py](../src/angel/raw_historical_response.py)
* [tests/test_angel_raw_historical_response.py](../tests/test_angel_raw_historical_response.py)
* This report.

## Lowest-level response boundary

The existing [AngelClient](../src/angel/angel_client.py) wraps the SDK's
read-only market-data calls and receives their decoded result. The existing
[HistoricalDataFetcher](../src/angel/historical_data.py) combines returned
rows and transforms timestamps before returning a DataFrame. Neither exposes
the original HTTP body or per-response observation time.

For the `smartapi-python` **1.5.5** distribution installed for the terminal
interpreter, inspected as source without importing it, `SmartConnect._request`
calls `requests.request`, receives `r`, and then performs
`json.loads(r.content.decode("utf8"))`. The identifiable boundary is the
HTTP response body exposed as `r.content`, after the body has been received
and before JSON decoding. A future approved transport must capture the bytes,
HTTP status, safe response metadata and a timezone-aware local observation
time at that boundary, once per response. It must not infer the timestamp
from the candle. The installed SDK was **not executed**: its source also
contains a public-IP network lookup, which is not appropriate for this
offline task. The SDK dependency is not pinned to that exact version, so
another runtime must be inspected separately.

`requests.Response.content` represents the entity-body bytes exposed by
`requests`, which may already have undergone HTTP content decoding. This is
the exact byte sequence this design hashes; it is **not** a claim to preserve
compressed wire packets or HTTP framing. No response bytes can be recovered
from an already-decoded SDK object by re-serializing it.

## Model and behavior

* `HistoricalRequestContext` retains the instrument, series, exchange,
  numeric symbol token, mapping source and optional mapping observation time,
  plus the exact supplied interval and `from_date`/`to_date` request strings.
  These are caller-supplied context, not independently authenticated mappings
  or interpretations of date-range inclusivity.
* `CapturedHTTPResponse` takes immutable body bytes, HTTP status, a
  timezone-aware retrieval observation and an immutable allowlisted header
  tuple. It computes SHA-256 from the exact supplied bytes on construction,
  before parsing. Body and headers are excluded from its representation.
  Response headers are restricted to `content-type`, `content-encoding`,
  `date` and `x-request-id`; callers must filter other headers, including
  credentials, before constructing the record.
* `record_response` associates the capture with its request context,
  records provider identity and API status, and extracts the original
  timestamp strings only when a successful envelope has structurally valid
  rows. Parse failures are explicitly marked while retaining the exact
  bytes and hash. API failures remain distinct from parse failures.
* `record_responses` preserves each supplied request/response pair in order;
  it does not merge windows, discard failures or create observations for
  requests with no response. Empty input is rejected.
* `require_success` rejects HTTP failures, malformed responses and API
  failures. HTTP/API success, including an empty data list, does **not**
  certify data completeness, price validity, session coverage or finality.

The model does not read a clock or perform I/O. The future transport is
responsible for recording the actual time immediately after receiving the
body; this design cannot independently prove a caller's supplied time or
mapping. If transport fails before a response is captured, the future caller
must surface that failure rather than manufacture a response record.

No timestamp timezone or candle start/end convention is inferred. Retrieval
time is neither vendor publication time nor proof of candle finality. Any
future storage and logging of raw bodies must apply access controls and
avoid exposing sensitive response content; persistence is not implemented.

## Later Stage 2.3 integration

After separate authorization and unresolved provider semantics are addressed,
a provenance-aware transport could create one capture per request attempt,
associate it with its own request context, and retain every outcome. The
caller would check HTTP/API and parse status before passing the **same**
captured bytes, instrument, series, interval and retrieval time to
`map_raw_response`; it would also verify the resulting candle hash matches
the response hash. The existing mapper still marks timezone and candle
convention `UNKNOWN`, so those records cannot pass the neutral grid validator.
Calendar/session validation, request boundaries, rate limiting, retries,
revisions, entitlements and point-in-time semantics require a separate
design and approval. No current capability gate is relaxed here.

## Offline verification

```text
python -m unittest -v tests.test_market_data tests.test_angel_market_data_provider tests.test_angel_raw_historical_response
Ran 30 tests
OK
```

Tests use synthetic entity bytes and a mocked transport result. They cover
separate windows and observation times, exact-byte hashes, unchanged original
timestamp strings, immutable captures, restricted headers, API/HTTP errors,
malformed responses, retained failed windows and offline mapping into the
Stage 2.3 mapper. The module itself has no network operations. Pylance
reported no diagnostics for the new module or test file before the final
additional test; the final focused suite imported and executed both.

No broker or other network requests, credentials, `.env`, package installs,
raw historical data, V1 dataset/model, calendar changes, V2 dataset
generation or model training were used.
