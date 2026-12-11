# Stage 2.6: Angel One SDK transport integration feasibility

## Decision

**No production integration is cleared.** Source inspection identifies a
feasible design, but not a proven safe drop-in connection to the SDK's raw
response boundary. Recommend a **separate, opt-in, read-only historical HTTP
client** that captures each response before decoding, rather than modifying,
monkeypatching or replacing the existing SDK client. Keep it disabled and
unwired until its authentication, transport, retry, redirect and provenance
contracts have been approved and validated offline.

This is an assessment only. No transport, SDK, collector, dependency or
production code was changed.

## Source evidence

| Source | Finding |
|---|---|
| [requirements.txt](../requirements.txt) | `smartapi-python>=1.4.8` and `requests>=2.31` have no upper bounds or exact pins in this manifest. |
| Installed `SmartApi\smartConnect.py`, lines 189-253 | `SmartConnect._request` calls the module-level `requests.request`, receives a response, then calls `json.loads(r.content.decode("utf8"))`. For the normal JSON path, `getCandleData` returns decoded data, not the response object. |
| Installed `SmartApi\smartConnect.py`, lines 112-145, 210 | Although the constructor configures `self.reqsession`, `_request` calls `requests.request` directly. Supplying or mounting a session there is therefore not a demonstrated injection point for this code path. |
| Installed `SmartApi\smartConnect.py`, lines 70-79 | Class initialization contains a public-IP network lookup. The file was read as text; the SDK was not imported or executed. |
| Installed `SmartApi\smartConnect.py`, lines 460-465 | `getCandleData` forwards parameters to `_postRequest`; wrapping its returned value is too late to capture original HTTP bytes. |
| [angel_client.py](../src/angel/angel_client.py) | `AngelClient.request` accepts only bound methods of its read-only wrapper, applies a shared lock/rate limit and bounded retries, and handles SDK exceptions and API error dictionaries. |
| [historical_data.py](../src/angel/historical_data.py) | The fetcher combines windows, converts timestamps and numeric values, and returns a DataFrame without raw bodies or per-response retrieval times. |
| [provenance_transport.py](../src/angel/provenance_transport.py) | Stage 2.5 captures an already-supplied response; it does not issue requests, intercept SDK calls, or automatically collect redirects/retries. |

The installed distribution metadata identifies `smartapi-python` **1.5.5**
in the terminal Python 3.12 site-packages inspected previously. This does
not establish which SDK version an editor-selected interpreter, deployment
or past run uses. An upgrade or another allowed version may behave
differently. No SDK code was executed.

The inspected `requests` source shows that module-level `requests.request`
creates its own session. The installed SDK passes `allow_redirects=True`.
The inspected `requests` session handles redirect resolution before
returning the final response and exposes earlier responses in `history`;
response hooks run during session processing. These are source observations
for the inspected versions, not a cross-version compatibility guarantee.

## Options

| Option | Feasibility and risks |
|---|---|
| **Separate read-only client — recommended direction** | Can capture the exact response entity bytes exposed by its HTTP library before JSON decoding, associate each response with request context and feed Stage 2.5. It can leave `AngelClient`, the fetcher and V1 callers untouched. However, endpoint/authentication behavior, error semantics and shared throttling must be explicitly designed and verified; it is not a drop-in replacement. |
| Wrap `getCandleData` or the returned DataFrame | Insufficient: the SDK has already decoded JSON, and the fetcher transforms timestamps and merges windows. Re-serialization cannot recover exact response bytes or per-response observation times. |
| Inject a configured SDK session | Not supported by the inspected `_request` path: it invokes module-level `requests.request`, not `self.reqsession`. Other SDK versions may differ. |
| Subclass/override private `_request` | Technically conceivable, but requires duplicating or changing private SDK behavior and intercepting a method used by many routes. SDK updates, auth/session hooks, exceptions, redirects and logging create compatibility and maintenance risks. An isolated fork still needs its own review and version discipline. |
| Monkeypatch `requests.request` globally | Not recommended: affects unrelated requests and potentially other threads and credentials; attribution and cleanup are unsafe. It can change V1 behavior and does not provide a stable SDK contract. |
| Upstream SDK raw-response hook | Potentially preferable if the vendor later provides a documented, versioned per-response hook. No such hook was established by this source inspection; do not assume one exists. |

The custom-client option is a **design recommendation, not authorization or
proof that implementation is currently safe**. In particular, the project
does not yet have an approved way for that independent client to receive and
refresh the correct authenticated session without modifying or bypassing the
existing client's protections.

## Retry, redirect and failure capture

The following are requirements for a future design, not existing behavior:

* **Each request attempt:** record request/window identity, attempt number,
  mapping context and actual local observation time. For every HTTP response,
  capture its entity bytes, status and allowlisted headers before JSON
  parsing or status/error classification. Keep each capture separately,
  including unsuccessful and malformed responses. Do not log request
  authentication headers, session tokens or raw sensitive content.
* **Retries:** retain every attempt's response or explicit transport-failure
  event before deciding whether to retry. Document attempt limits, jitter,
  retryable statuses and API errors. Existing `AngelClient` uses its own
  lock, minimum spacing, bounded retries and backoff. A separate client
  must not silently bypass or race that quota: use a separately approved
  shared limiter or prohibit concurrent use until coordination is designed.
* **Redirects:** the SDK currently requests automatic redirects. Stage 2.5
  receives only the response passed to it; calling it on the final response
  alone does not capture each hop at its original observation time.
  `Response.history` inspected later cannot reconstruct those times. A
  conservative new client could capture the first redirect and stop, with
  following redirects disabled until an explicit, bounded, allowlisted
  same-origin policy is approved. That intentionally differs from current
  SDK behavior. If redirect following is later permitted, record every hop
  separately and specify method/body handling and credential forwarding.
* **HTTP and API errors:** capture before raising or interpreting status;
  preserve both HTTP and decoded API status without assuming they agree.
  The inspected SDK checks `error_type` and API `status`, but does not
  generally call `raise_for_status` in `_request`. The wrapper's retry
  classification sees exceptions or decoded error fields; an HTTP status is
  not guaranteed to survive in every returned error dictionary. A new
  client's classification must be explicitly specified rather than assumed
  identical.
* **Transport exceptions:** if no complete HTTP response exists, retain a
  separate sanitized failure event with request/attempt identity and local
  observation time; do not invent a status, body or response hash. If an
  exception carries a response or only partial bytes, record their actual
  availability and completeness explicitly; do not label partial bytes as a
  complete response. Retrying or aborting must remain explicit.
* **Byte and time meaning:** `requests.Response.content` can be a
  content-decoded entity body, not the compressed wire representation.
  Stage 2.5 timestamps observation after its body read; if the object was
  buffered earlier, that time is not the actual network-arrival time.
  Neither timestamp implies vendor publication or candle finality.

The present Stage 2.4/2.5 model retains one supplied response and its request
context, but does not itself assign attempt/hop identifiers, capture
transport-only failures, persist records, or coordinate retries. Those are
open design items, not capabilities of the existing layer.

## Compatibility, blockers and next action

Keeping the proposed client separate can preserve existing `AngelClient` and
`HistoricalDataFetcher` behavior **by not routing their calls through it**.
That is architectural isolation, not evidence that the new client would
match their request/response behavior. `AngelClient.request` also restricts
calls to bound methods of its own wrapper, so a separate transport cannot
simply be passed into that method as-is.

Before any implementation or production activation:

1. Obtain an approved, scoped session/credential integration and confirm
   the official historical endpoint, headers, entitlements, terms and
   supported SDK/API versions. Do not extract private tokens or duplicate
   authentication as an undocumented shortcut.
2. Define per-attempt/hop and transport-failure provenance, persistence,
   redaction, response-body limits, TLS/proxy/timeout behavior and a
   fail-closed redirect policy. Explicitly protect credentials across hops.
3. Design shared rate limiting and bounded retries compatible with other
   collectors; confirm date-window and instrument mapping policies without
   altering V1. Compare intentional behavioral differences with the SDK.
4. Pin or otherwise constrain reviewed dependencies as part of a separately
   approved change and verify the actual target interpreter. Use synthetic
   mocked transport tests for each error, redirect, retry, concurrency,
   decoding and raw-byte case before any separately authorized connection.
5. Resolve the outstanding NIFTY timestamp, index-series, publication,
   revision and CAS semantics and calendar coverage. Capability remains
   `UNKNOWN`; transport provenance alone does not clear V2.

**Recommended next action:** approve a design for the isolated read-only
client and its authentication/rate-limit boundary, then implement and test
it offline in a separate stage. Do not enable collection based on this
assessment.

## Verification and scope

Source and metadata inspection only; no tests were run for this report-only
assessment. No SDK import or execution, broker/network request, credentials
or `.env` access, package installation, production-code or collector change,
calendar/raw-data/model/dataset change, V2 dataset generation or model
training occurred.
