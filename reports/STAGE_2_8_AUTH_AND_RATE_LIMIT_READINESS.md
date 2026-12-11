# Stage 2.8: Authentication and shared rate-limit readiness

## Decision

| Area | Readiness | Reason |
|---|---|---|
| Authentication | **BLOCKED** | The public project interface does not expose a scoped, authenticated raw historical-response operation or lease. The SDK-backed wrapper returns decoded results, and `AngelClient.request` rejects unrelated callables. |
| Shared rate limit | **BLOCKED** | Throttling state is per `AngelClient` instance, not shared across instances or processes. The scheduler lock is optional and applies only to its continuous loop. |

Both are potentially addressable with separately approved project changes;
neither is implemented or cleared by this assessment. The provider
capability, timestamp/series, calendar and CAS evidence gates remain
independently unresolved.

## Evidence from the current project

| Source | Observed behavior |
|---|---|
| [`AngelClient.__init__`, `client`, `login`](../src/angel/angel_client.py#L198) | The client holds an SDK client, token fields, a read-only wrapper, a `threading.Lock` and the last request time as instance state. Login calls the SDK's `generateSession`; it does not offer a public lease, refresh API or independent authenticated transport. |
| [`AngelClient.request`](../src/angel/angel_client.py#L270) | Only named methods bound to that client's `ReadOnlyMarketDataAPI` are accepted. Each retry waits on the instance lock and monotonic last-request time. The lock is released before calling the operation. Maximum configured retries are bounded, and responses/exceptions are classified for retry. |
| [`AngelClient.close`](../src/angel/angel_client.py#L368) | `terminateSession` is called directly on the SDK client and state is cleared afterward; `login` and `close` are not routed through `request` or its limiter. |
| [`ReadOnlyMarketDataAPI`](../src/angel/angel_client.py#L36) | Its public `getCandleData`, `getOIData` and `getMarketData` methods directly call the SDK. Existing collector paths use `request`, but a caller holding `client.client` can call a wrapper method directly and bypass that limiter. The wrapper limits the offered method names; it does not itself enforce rate limiting. |
| [`HistoricalDataFetcher.fetch`](../src/angel/historical_data.py#L59) | Historical candle windows call `client.request(client.client.getCandleData, params)` and return a converted, combined DataFrame, not individual raw HTTP responses. The window maximum in the project is seven calendar days. |
| [`DerivativesDataCollector`](../src/angel/derivatives_data.py#L680) and [`ProspectiveIndexCandleCollector`](../src/angel/index_data.py#L145) | Futures candles and index candles use `HistoricalDataFetcher`; OI and options/underlying quotes call `AngelClient.request` for `getOIData` or `getMarketData`. These paths can share one limiter only when they use the same client/coordinator. |
| [`_ProcessLock`](../src/angel/derivatives_scheduler.py#L52), [`collect_once`](../src/angel/derivatives_scheduler.py#L211), [`run_forever`](../src/angel/derivatives_scheduler.py#L391) | The OS lock is held for the continuous scheduler loop, not acquired per HTTP attempt. `run_forever(lock_path=None)` bypasses it and `collect_once` does not use it. It is not a provider-wide quota or cooldown coordinator. |
| [`main.py`](../main.py#L66) | Historical fetch, futures, options and scheduled commands create their own `AngelClient` instances. The scheduled command supplies one instance to its index and derivatives collectors; the `--once` path calls `collect_once` rather than `run_forever`. Separate invocations do not share the instance limiter. |
| [`InstrumentMaster.download`](../src/angel/instrument_master.py#L29) | Master download uses `requests.get` directly, outside `AngelClient.request`. Whether it shares any vendor/IP quota with authenticated APIs is **unknown** and must be established, not assumed. |
| [`IMarketDataProvider` and `Candle`](../src/market_data.py#L36) | Provider capability is unknown by default. `require_native_history` rejects unverified native history, and candle validation requires verified timestamp semantics and an explicit grid. This layer is not an authentication or quota coordinator. |
| [`AngelOneMarketDataProvider`](../src/angel/market_data_provider.py#L38) | `fetch_history` gates on unknown capability and then explicitly fails because the existing fetcher lacks raw provenance. It does not provide an alternative session. |
| [Stage 2.6](STAGE_2_6_ANGEL_ONE_TRANSPORT_FEASIBILITY.md), [Stage 2.7](STAGE_2_7_ISOLATED_CLIENT_DESIGN.md) | Source inspection of the previously identified installed SDK found its historical request uses module-level `requests.request`, not the configured SDK session; response JSON has already been decoded before the SDK method returns. Versions outside that inspection may differ. The proposed isolated transport and its protections are designs, not deployed interfaces. |

The local lock reserves a timestamp immediately before releasing the lock;
the actual SDK operation occurs afterward. Thread scheduling can delay a
caller between reservation and dispatch, so the code does not establish a
strict global guarantee about actual network-send spacing or in-flight
concurrency. Each application retry reacquires the local lock, but an
automatic HTTP redirect or any internal SDK/network activity is not a
separately coordinated application attempt.

## 1. Can an isolated client obtain an authenticated session today?

**No, not through an approved public project interface.** `login()` and
the context manager authenticate the existing `AngelClient`, but `client`
returns only the SDK method wrapper, and `request()` requires a bound method
of that particular wrapper. Neither exposes a scoped raw response operation
or a supported transport-injection point. The returned SDK result and the
fetcher's DataFrame are too late to recover exact HTTP response bytes.

Do not pass an arbitrary custom callable to `request`, read private token
fields, introspect the wrapped SDK, duplicate login, or monkeypatch
`requests`. None is an approved session-sharing interface. This is a
project-interface finding; it is not a claim that the vendor provides no
other authentication mechanism.

## 2. Could a scoped session lease be exposed safely?

**Conditionally feasible as a proposed project change, not currently
demonstrated safe.** Prefer an opaque historical-read capability whose
public API accepts validated historical request context and returns a
captured response; it should not return JWTs, API keys, feed tokens,
authorization headers, the SDK object, a generic HTTP session or an
arbitrary URL/method callable. The trusted internal boundary must apply
authentication directly to an approved transport and origin, preserving the
response bytes before decoding. Its precise integration with the vendor
protocol is unverified.

Required contract:

* Owner-managed lifetime: lease issued only after successful login, tied to
  that session generation, invalidated on `close`, failed authentication,
  revocation or expiry. Define the race between close/refresh and in-flight
  work; reject new work after revocation and handle in-flight outcomes
  explicitly. A borrowed lease cannot log out or independently refresh the
  owner. There is no existing public refresh method to reuse.
* Fixed historical endpoint, method and validated parameters; TLS and
  hostname verification, no automatic redirects or arbitrary credential
  forwarding. No order, quote, account or general-purpose request method.
* No credential material in public return values, logs, exceptions,
  provenance or representations. Security review must cover the trusted
  implementation's handling of headers and process memory.
* A lease is an **application-enforced** restriction, not proof of a
  broker-issued least-privilege token. Same-process Python code and the
  underlying transport necessarily operate in a trusted boundary; an
  opaque object alone is not protection against hostile code in that
  process. Stronger isolation would require an approved process/service
  boundary and access controls.
* Capture complete raw entity-body bytes and safe metadata before parsing,
  with separate records for responses and transport failures. Current
  Stage 2.5 consumes an already returned response and buffers `.content`;
  it does not itself establish bounded streaming or authenticated dispatch.

The SDK inspection in Stage 2.6 did not establish a public injection point
for this. A safe implementation may need a project-owned authenticated
request boundary rather than a wrapper around `getCandleData`. Vendor
documentation, entitlement, security review and offline contract tests are
prerequisites. Do not copy or expose private SDK state as an interim fix.

## 3. Can all collectors share a limiter?

**Not today; they could after a coordinated migration.** The current
scheduled index and derivatives collectors share an instance when composed
by the scheduled command. The historical, futures and options commands
create their own instances, as can other callers. A module-global lock or
one injected Python object would improve same-process sharing but still
would not coordinate independent processes or other hosts.

Recommend a single approved coordinator/dispatch gateway for the complete
vendor quota scope. All participating request producers must be identified,
including history, index, futures, OI, options, underlying quotes, the new
historical client, and, if vendor quota rules apply, authentication,
logout, redirects and instrument-master requests. Record separately which
operations are in scope once vendor evidence exists. External programs or
machines sharing the relevant account, key or IP also require coordination
or demonstrable exclusion; this workspace alone cannot prove they do not
exist.

The coordinator must serialize authorization for **each actual outbound
attempt**, including retries and any separately approved redirect hop,
apply the strictest applicable verified endpoint/account/IP windows and
shared cooldown, and fail closed when unavailable. The existing one-second
minimum is a project constraint, not confirmation of vendor-wide limits.
Rate allocation must be atomic, monotonic where applicable, bounded by
deadline/cancellation, crash/restart safe and testable across processes.
Prevent a permit from being reserved and then dispatched out of order after
another worker's send; a single dispatch owner is one possible design.
In-flight concurrency and fairness must be explicit, not inferred from
spacing alone.

## 4. Existing lock and scheduler integration

* **Per-instance lock:** retain it for V1 until migration is separately
  approved, or replace its throttle with an injected coordinator as part of
  a reviewed compatibility change. Never claim that nesting a shared lock
  around the current timestamp is enough without proving actual dispatch
  ordering, retries, failures and concurrency. The lock currently protects
  reservation state, not the whole operation.
* **Scheduler `_ProcessLock`:** keep its present purpose of preventing
  overlapping continuous scheduler loops. It can coexist with a separate
  per-attempt coordinator, but it does not protect direct collector calls,
  one-shot mode, other commands or optional `lock_path=None`. Reusing its
  long-held lock for individual requests could cause deadlock or block
  unrelated work; it does not track timestamps, cooldowns or distributed
  quota.
* **Circuit breaker:** [`rate_limit_exhausted`](../src/angel/derivatives_scheduler.py#L37)
  depends on the existing final diagnostic shape and the scheduler
  intentionally still attempts options after a candle/OI circuit opens.
  A shared cooldown might delay or reject that options request. Preserve the
  current behavior unless an intentional, separately approved policy change
  defines and tests the difference.
* **Dispatch bypasses:** direct wrapper method calls, login/termination,
  SDK redirects, and the instrument-master download do not pass through
  the current `request` gate. A future design must inventory and cover each
  quota-relevant path or explicitly prohibit it; simply passing a shared
  limiter to existing collectors is insufficient.

## 5. Exact interface changes to consider

These are **proposals**, not existing methods or authorized edits.

| Interface | Proposed change and compatibility requirement |
|---|---|
| `AngelClient.__init__(client_factory=None, min_interval_seconds=..., max_retries=...)` | Add an optional, explicitly supplied shared coordinator/dispatch dependency without breaking existing arguments or fake clients. A backward-compatible local default preserves V1 behavior but is **not** shared-rate-limit readiness; concurrent isolated fetching must remain blocked under that default. |
| `AngelClient.login()`, `close()`, and context manager | Define session generation, approved issuance/revocation of a scoped historical capability, and safe coordination of relevant session network calls. Preserve existing authentication/cleanup semantics and public exceptions unless a change is separately approved. |
| `AngelClient.client` and `ReadOnlyMarketDataAPI.getCandleData/getOIData/getMarketData` | Close or control direct-call throttle bypass for participating callers. Moving throttling into wrappers while retaining throttling in `request` could double-count or deadlock; choose exactly one per-attempt dispatch owner and preserve the existing public bound-method call shape where feasible. |
| `AngelClient.request(operation, *args, **kwargs)` | Route each SDK attempt through the common dispatch policy; preserve allowlisting, bounded retries, error classification and `AngelAPIError.diagnostic` keys needed by callers. A change to actual ordering, latency, redirect behavior or shared cooldown is intentional behavior change requiring review. An SDK's hidden redirects require explicit treatment; this method alone cannot observe each HTTP hop. |
| `HistoricalDataFetcher.__init__(client)` / `fetch(...)` | No V1 signature or DataFrame/schema change is required for an isolated path. Its existing `AngelClient` must participate in coordination; add a separate provenance-aware client rather than returning raw payloads from this method. Its direct consumers and fake clients require compatibility tests if dependency types or construction change. |
| `DerivativesDataCollector.__init__`, `ProspectiveIndexCandleCollector.__init__` and `main.py` command composition | Ensure the same approved coordinator is injected into all relevant clients in all CLI and direct-use paths. Preserve existing constructor call shapes and calendar guards; do not rely solely on scheduler composition. |
| `DerivativesCollectionScheduler.run_forever(...)`, `collect_once(...)`, `_ProcessLock` | Keep scheduler mutual exclusion distinct from provider quota coordination. Change these only if required for explicit coordinator lifecycle/health; preserve `lock_path` and one-shot behavior unless separately approved. |
| `InstrumentMaster.download()` | Decide from vendor evidence whether this separately hosted download must participate in a shared IP quota; if so, integrate its own outbound path without silently changing caching or return behavior. |
| `IMarketDataProvider.capabilities/fetch_history`, `AngelOneMarketDataProvider` | Do not put credentials or broker-specific coordination into the provider-neutral `Candle` contract. The future adapter may receive an approved scoped request capability and provenance sink, but must keep `UNKNOWN` capability fail-closed until evidence warrants changing it. |
| `HistoricalRequestContext`, `CapturedHTTPResponse`, `capture_attempt` | Future design needs attempt IDs, transport-only failures, bounded body reading and secure persistence around the existing capture/parser interfaces. Do not claim these currently issue authenticated requests or enforce limits. |

V1 behavior preservation is a requirement to **verify**, not something
proved by a proposed signature. A shared limiter can change timing or
throughput, especially across processes, even when returned data and method
signatures are unchanged.

## 6. Missing evidence and approvals

**Vendor confirmation required:** approved authentication and session
sharing/lifetime/refresh rules; permitted endpoint and exact request
authentication for the custom read-only path; entitlement and terms;
current rate limits, rate-limit response and `Retry-After` semantics;
whether quotas are per endpoint, account, key, IP or other scope; whether
login/logout, redirects and master downloads share those quotas; NIFTY
series, timestamp convention, publication/revision and CAS semantics.
None was newly verified in this source-only stage.

**Project approval required:** owner and authorized trust boundary for the
lease; allowed endpoints and token handling; process/host and account
inventory; coordinator placement, failure/restart strategy and enforced
exclusivity; compatibility and rollout/rollback criteria; how V1
concurrency and scheduler behavior may change; security review, storage,
retention, redaction, TLS, redirects, deadlines, size bounds and retry
policy; dependency versions and target environment; separate authorization
for any connection or enabling fetching.

Existing verified calendar coverage and capability gates remain independent
prerequisites. A session and quota solution would not by itself clear V2
dataset generation.

## Recommended minimal implementation plan

Only after explicit approval:

1. Inventory all outbound callers and quota identities; obtain vendor
   evidence and choose an enforceable coordinator scope. Decide whether all
   relevant traffic can participate or an approved exclusive window can be
   enforced. Otherwise leave the isolated client disabled.
2. Specify and security-review the owner-controlled, historical-only
   session capability, dispatch API and lifecycle. Do not export secrets or
   construct it by reaching into private SDK state.
3. Implement an injectable coordinator and opt-in scoped boundary with
   synthetic transports first. Integrate every in-scope dispatch path
   without nested or bypassed permits; maintain the V1-compatible call
   shape and existing behavior unless a difference is approved.
4. Run offline contract tests for token non-disclosure, allowlisting,
   lease expiry/close races, retries, redirect rejection, actual dispatch
   spacing under thread/process interleavings, cooldown, cancellation,
   coordinator failure/restart, direct-call bypasses, and V1 diagnostic,
   scheduler/circuit-breaker and collector compatibility. Test provenance
   and bounded response capture separately before any live path.
5. Keep activation disabled until evidence, approval, operational controls
   and separate authorized validation are complete. Do not equate
   authentication readiness with permission to fetch or generate data.

## Scope and verification

Read-only inspection of project source and prior reports; no tests were run
for this assessment-only stage. No SDK import or execution, network or
broker requests, credential or `.env` access, production-code changes,
fetching, data/model/calendar changes, dataset generation or model training
occurred. This report is the only file created.
