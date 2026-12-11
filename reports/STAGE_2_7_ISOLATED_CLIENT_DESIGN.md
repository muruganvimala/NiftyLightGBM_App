# Stage 2.7: Isolated Angel One read-only client design

## Status and decision

**Design only; not approved for implementation or production fetching.**
The proposed client is a separate historical-candle client, not a
replacement for the existing V1 collector. It must remain disabled until
the session, quota coordination and data-semantics blockers below are
resolved. No order, quote, account-management or live-stream operations are
in scope.

The design builds on
[Stage 2.6](STAGE_2_6_ANGEL_ONE_TRANSPORT_FEASIBILITY.md) and the existing
[Stage 2.3 adapter](../src/angel/market_data_provider.py),
[Stage 2.4 provenance model](../src/angel/raw_historical_response.py),
[Stage 2.5 capture layer](../src/angel/provenance_transport.py),
[AngelClient](../src/angel/angel_client.py),
[HistoricalDataFetcher](../src/angel/historical_data.py) and
[Candle contract](../src/market_data.py).

## Existing facts and blockers

* `AngelClient.login()` owns authentication, and `close()` terminates its
  session. Its public `request()` accepts only bound methods from its own
  read-only SDK wrapper; it does not expose a documented authenticated
  raw-HTTP session to a separate client. A separate client cannot safely
  obtain one through current public interfaces. Do not read private token
  fields, duplicate login, or reconstruct authentication as a workaround.
* `AngelClient`'s lock and last-request time belong to **each instance**.
  They do not coordinate other instances or processes. The scheduler's
  `_ProcessLock` protects its own `run_forever` execution; it is not a
  shared per-request quota manager for all Angel traffic.
* The existing fetcher returns converted, combined DataFrames, not raw
  response bytes or per-attempt provenance. Stage 2.5 accepts an already
  returned response; it does not issue requests, bound body size, assign
  retry/hop identifiers or capture transport-only failures.
* Stage 2.3 reports native historical capability as `UNKNOWN`, including
  five-minute requests. Its mapper retains raw timestamp strings but marks
  timezone and candle convention unknown. A response capture does not
  establish the NIFTY series, candle completeness, publication delay,
  revision policy or CAS behavior.

These are source observations, not live API or entitlement verification.

## Proposed boundaries

```text
Caller -> readiness/permission gates -> request-window planner
       -> approved session boundary + shared quota coordinator
       -> single-attempt read-only transport -> durable provenance sink
       -> explicit response classification -> bounded retry controller
       -> Stage 2.4 parser -> Stage 2.3 mapper -> Candle validation
```

The proposed session boundary, shared coordinator, transport, durable sink
and retry controller **do not currently exist as approved shared interfaces**.
The arrows describe a future design, not an available execution path. The
client must not be added to existing V1 routes. Use the existing
`HistoricalRequestContext`, `CapturedHTTPResponse`, `record_response`,
`map_raw_response` and `Candle` only where their current contracts fit;
the additional event fields described below require a later reviewed change.

## 1. Authentication and lifecycle

The existing project owner remains responsible for creating, authenticating,
refreshing and closing an `AngelClient` session through its approved public
lifecycle. The isolated client must never read credentials or `.env`, import
the SDK for its own login, extract private state, or terminate a session it
does not own.

A future **approved project interface** must provide an explicitly scoped,
short-lived historical-read request capability or session lease to the
isolated transport. Its contract must define ownership, permitted endpoint,
expiry/revocation, concurrent use, refresh and secure header application
without exposing secrets to logs or provenance. A lease is invalidated on
owner close or expiry. Authentication failure returns an explicit error and
stops; no implicit new login or silent credential fallback. Any token
rotation must be handled by the owner through a separately approved policy.

**Blocker:** no such public raw-HTTP lease exists today. Until a reviewed
project change provides it, there is no authorized session path. This report
does not authorize adding one or accessing credentials.

## 2. Shared rate limiting

Propose one coordinator governing every participating Angel request across
the relevant account/API-key and IP quota scope. Until the vendor's exact
quota scope is verified, use the most conservative scope covering all
participating collectors. Every initial call and retry obtains a permit
immediately before dispatch; use monotonic time and an atomic,
process-shared coordinator with bounded waiting and cancellation. The
existing minimum one-second spacing is a **project constraint**, not proof
of a vendor limit; a stricter verified limit wins. Confirmed rate-limit
responses should impose a shared cooldown, not merely delay one worker.

The coordinator must serialize permit issuance across processes, survive
worker failure without duplicate permits, and fail closed if unavailable.
On coordinator restart, require a conservative startup wait and resolve any
unknown in-flight request before issuing a permit. Fairness and queue limits
must prevent starvation and unbounded backlog. Do not create an independent
per-client limiter and call it shared.

**Blocker:** existing collector calls are not connected to such a
coordinator. Until all relevant traffic participates, or exclusive access
is demonstrably enforced by an approved mechanism, the isolated client must
not send requests. The scheduler lock alone does not prove exclusivity of
all Angel clients, processes or other users of the same quota.

## 3. Retry and backoff

Proposed conservative policy, subject to approval and current vendor limits:

* At most **four total attempts** per window (one initial, three retries);
  no hidden HTTP-library or SDK retry layer. Each attempt reacquires a
  coordinator permit and is recorded before any retry decision.
* Classify connection/read timeout and selected transient HTTP statuses
  408, 425, 429 and 5xx as potentially retryable. Authentication,
  authorization, certificate errors, invalid request/mapping, malformed
  input, policy rejection and unknown errors stop explicitly. API error
  codes are retryable only when documented or explicitly approved; do not
  assume all `status: false` responses are transient.
* For ordinary transient failures, propose exponential waits of about
  1, 2 and 4 seconds with bounded jitter, capped at 8 seconds, consistent
  in shape with the existing client's backoff. For confirmed rate limits,
  propose 5, 10 and 15 seconds plus bounded jitter, capped at 20 seconds,
  with shared cooldown. A valid provider `Retry-After` must not be
  shortened; if it exceeds the allowed deadline, stop and surface the
  failure instead of retrying early.
* A total operation deadline includes permit waits, network time and
  backoff. Stop on cancellation, deadline, exhausted attempts, storage
  failure or non-retryable classification. Never return a successful partial
  result after an unrecorded failure.

These numbers are proposed defaults, **not** documented vendor guarantees.
Compare any approved implementation with the existing classifier and
diagnostic/circuit-breaker behavior; do not silently alter the existing
collector's retry policy.

## 4. Redirects

Disable automatic redirects. Capture the first 3xx response and return a
typed `redirect_blocked` failure; do not forward authorization, cookies,
request bodies or private headers to its target. This is an intentional
difference from the inspected SDK's `allow_redirects=True`.

Following even same-origin redirects requires a separate approved policy for
origin/port/scheme, method and body preservation, maximum hops, loop
detection, TLS and credential forwarding. Each hop would require its own
permit and captured response. No redirect allowlist or permissive fallback
is enabled by this design.

## 5. Per-attempt and per-response provenance

Propose an immutable operation/window ID and an attempt ID/ordinal, with
independent hop IDs if a future redirect policy permits hops. Associate each
attempt with `HistoricalRequestContext` including instrument, series,
exchange, token-mapping source and observation time, requested interval and
exact date-range strings. The caller must establish the mapping; a current
token is not proof of a historical mapping.

For each complete HTTP response, persist **before parsing or retrying**:

* Exact captured entity-body bytes and their SHA-256, HTTP status, safe
  allowlisted response metadata, byte lengths and completeness.
* Timezone-aware local body-observation time, operation/window/attempt/hop
  IDs, request context, and versioned transport/policy identifiers.
* Subsequent explicit parse status, API status and error classification,
  without overwriting the original capture. Keep multiple response
  versions and repeated-window attempts separate.

Do not silently conflate `requests` content-decoded entity bytes with
compressed wire bytes. A complete-body SHA-256 must cover exactly the bytes
stored and later passed to Stage 2.4/2.3. Per-attempt IDs, byte completeness,
transport-failure events and durable storage are **not currently represented
by the Stage 2.4 model** and require future design and tests.

## 6. Transport exceptions

Record a separate immutable failure event with operation/window/attempt ID,
local observation time, safe exception category, retry decision and
whether headers or any body bytes were actually received. If a body is
partial, label it partial and its hash, if retained, as a **partial-body**
hash; never substitute it for a complete `CapturedHTTPResponse`. When no
response exists, HTTP status, response body and full-response hash remain
absent. Preserve the underlying exception as a controlled cause without
logging raw headers, payloads, URLs containing secrets or credentials.

Storage or capture failure is itself fatal for the operation: do not retry
or return a candle after silently losing provenance.

## 7. Redaction and secure persistence

Keep raw bodies and derived operational diagnostics separate. Redacting or
reserializing a body changes its hash and is not an exact raw capture.
Persist exact permitted bytes only in an explicitly configured restricted
store outside existing raw/processed dataset paths; default to **no
production storage or fetching**. Use least-privilege OS access controls,
an approved encrypted-at-rest volume/key-management mechanism, encrypted
backups and an approved retention/deletion policy. Include SQLite journals,
WAL files, temporary files and backups in the same protection if SQLite is
selected.

A possible later implementation is a transactional SQLite BLOB store:
insert immutable body, hash, metadata and attempt outcome atomically; commit
durably before advancing a retry or returning data; avoid overwriting
revisions. Crash recovery and filesystem durability must be tested. The
database is a proposal, not a file created in this stage. If policy prohibits
retaining a particular body, record an explicit capture/persistence failure
and stop; a hash-only record is not a complete raw capture.

Routine logs contain only allowlisted event fields, opaque IDs, status and
safe error categories. Never log raw bodies, request headers, cookies,
authorization, credentials or account identifiers. The existing diagnostic
redaction helper is a useful secondary safeguard, not a guarantee that
arbitrary provider text is safe; prefer structured allowlisting and do not
log exception strings or traceback payloads without an approved redaction
policy. Apply limits and access controls to diagnostic and provenance data.

## 8. Timeout, TLS and response size

Proposed starting limits, subject to approval and offline verification:

* HTTPS only, certificate and hostname verification required; no silent
  insecure TLS fallback. Explicit approved origin and proxy policy; no
  unreviewed proxy or redirect credential forwarding.
* Connect timeout **5 seconds**, read inactivity timeout **10 seconds**,
  total operation deadline **60 seconds**, including limiter, retries and
  body consumption. These are engineering proposals, not vendor SLAs.
* Maximum **8 MiB encoded** and **8 MiB decoded** response body per
  response. Count actual streaming bytes, do not trust `Content-Length`,
  bound decompression incrementally, and reject unknown encodings or
  exceeded limits. Record a size-limit/partial-body event; do not parse,
  map or hash a truncated body as complete.

Stage 2.5 currently reads `response.content`, which can buffer an entire
body; it does **not** enforce these limits. A future bounded transport must
implement and test bounded reading before constructing a complete captured
response. A socket read timeout is an inactivity bound, not a total
deadline: cancellation/deadline enforcement, including stalled DNS and
body reads, must be demonstrated by the selected transport. Do not claim a
hard total deadline unless the implementation can enforce it.

## 9. Offline test plan

Use synthetic responses, fake clocks, deterministic jitter and mocked
transport/session/quota/store components only; no SDK import or network.

| Area | Required assertions |
|---|---|
| Session | Missing/expired/revoked lease and unauthorized endpoint stop before transport; client never reads credentials or closes an externally owned session. |
| Quota | Multiple simulated workers share permits, satisfy spacing/cooldown and bounded waiting; coordinator loss, restart and cancellation fail closed. Verify legacy-client concurrency cannot be falsely declared coordinated. |
| Retry | Exact maximum attempts and delay bounds; retryable/non-retryable cases, `Retry-After`, deadline exhaustion and cancellation; no duplicate nested retries. |
| Redirect | 3xx body/status retained, no second call or credential forwarding; loops and cross-origin cases remain blocked. |
| Provenance | Distinct attempts/windows with exact bytes, independent hashes, observation times and mapping; failed and malformed responses remain retained; hash mismatch prevents mapping. |
| Exceptions | Before-response, headers-only, partial body, timeout, TLS failure and storage failure yield distinct explicit records/errors, never a fabricated complete capture or success. |
| Security | Secret headers/cookies/body fragments do not enter logs; denied persistence is explicit; ACL/encryption/journal expectations and crash recovery are tested in an isolated temporary store. |
| Bounds | Encoded/decoded caps, decompression expansion, missing/lying length, unsupported encodings, slow reads, timeout/deadline and cleanup are tested. |
| Candle/calendar | Preserve raw timestamp and missing versus zero volume; unknown timezone/convention and incomplete grids block downstream use; closed, unsupported and uncovered calendar sessions fail closed. |
| Compatibility | Existing V1 callers and mocked collector contracts remain unchanged; no production wiring or SDK/network invocation occurs. |

These are proposed tests, not tests run in this stage.

## 10. Candle and calendar integration

Only a fully captured, durably retained and successful response may be passed
to Stage 2.4 parsing and then the Stage 2.3 mapper. The SHA-256 carried into
each `Candle` must equal the exact stored body hash. Preserve per-response
retrieval time, provider, caller-verified instrument/series mapping, raw
timestamp, OHLC and `None` versus zero volume. Returned candles remain
quarantined with unknown timestamp timezone/convention and no normalized
timestamp until independent evidence verifies them. A requested
`FIVE_MINUTE` value is not proof of actual five-minute capability or series.

Before any future feature use, require a verified mapping and capability,
correct same-session boundaries, approved historical/live availability and
revision policy, and a complete explicit grid from the existing verified
calendar. Do not fill missing candles or volume, silently merge providers,
skip Muhurat/unsupported prior sessions, or treat an uncovered date as
trading. The current calendar coverage limitation and CAS evidence gaps
remain unchanged.

## Required approvals and next stage

1. Approve a project-owned session lease and lifecycle without private-state
   access; establish verified vendor endpoint/entitlement semantics.
2. Approve shared quota coordination or demonstrable exclusive operation,
   including any separately necessary migration of existing participants.
3. Approve security, persistence, redirect, timeout, size and retry
   policies; constrain reviewed dependency versions and target interpreter.
4. Implement only a disabled, isolated client with the offline test plan in
   a separately authorized stage. No production activation until those
   checks and independent timestamp/series/CAS/calendar blockers are cleared.

## Scope and verification

This report is the only deliverable. No tests were run for a design-only
stage. No broker or other network requests, SDK import/execution, credential
or `.env` access, package installation, production-code changes, raw/V1/
calendar/model changes, dataset generation or model training occurred.
