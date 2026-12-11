# Next Collection Readiness

Offline review only. No broker requests, no scheduler/collector run, no `.env` access, no training, no production data/model changes.

## 1. Current implementation status (reviewed before changing code)

- **Throttle:** one `AngelClient._lock` and `_last_request_at` serialize every SDK call (index, futures, OI, quotes, options batches) with a minimum 1 s gap (the constructor rejects less). It is process-local; it cannot see other processes or apps on the same key/IP.
- **Retry:** at most `MAX_API_RETRIES` (default 3). Confirmed provider rate-limit text or HTTP 429 gets 5/10/15 s backoff (cap 20 s). Other transient errors use 1/2/4 s. Unclassified errors are not retried. Read-only wrapper allows only `getCandleData`, `getOIData`, `getMarketData`.
- **Incremental checkpoints (Approach C):** the checkpoint is the newest persisted candle for the date/contract, minus a 2-candle overlap. It is derived from the CSV, so a failed request cannot advance it, and a restart resumes from the file. Unreadable files fall back to a full-session request. A new day has no same-date rows, so it gets a full request. Overlap rows keep their original `retrieved_at`/`data_available_at`, and late candles get a late availability time. Existing tests (`tests/test_incremental_collection.py`) cover first run, restart recovery, failure without advance, overlap, duplicates, incomplete and missing intervals.
- **Scheduler:** per-source try/except; a failed source does not corrupt the others. Index and futures failures were recorded, but futures previously kept no API diagnostic.

## 2. Confirmed issues

1. After the Dec 10 rate-limit, the index call exhausted its bounded retries (about 5+10+15 s of waiting), and then the futures candle and OI calls ran straight into the same limit, adding load and waiting. Confirmed from code path: nothing connected one source's exhausted rate limit to the next.
2. Futures failures did not retain `api_diagnostic` in the cycle result (index and options did).
3. Inside one futures fetch, an exhausted price-candle rate limit already prevents the OI request (sequential, exception propagates). No change needed there.

## 3. Changes made

- `src/angel/derivatives_scheduler.py`
  - `rate_limit_exhausted(result)`: true only when a source result has `status == "failed"` and its `api_diagnostic` is the *final* attempt (`attempt == max_retries + 1`), `retryable` is true and `retry_reason == "provider_rate_limit"`. Non-rate-limit errors, non-retryable errors and missing diagnostics never trip it.
  - If the index source meets that condition, futures candle/OI requests are skipped for this cycle: `status: "skipped"`, `skip_reason: "rate_limit_circuit_open"`, `api_requests_made: 0`. The index failure with its diagnostic is retained.
  - Options are always attempted: it is a different endpoint (`getMarketData`) and no evidence shows it shares the candle limit. Its own failure reporting is unchanged.
  - Futures failures now keep `api_diagnostic`; if futures exhausts a rate limit, the flag is set for the cycle report.
  - The circuit is per cycle only (no state carried over), so the next slot starts normally. No catch-up requests are added. Cycle status: `failed` only when no source succeeded; skipped counts as partial.
  - The quality report gets `rate_limit_circuit_open` and `futures_skip_reason`.
- `tests/test_rate_limit_circuit_breaker.py` (new, 10 tests).
- `README.md`: circuit-breaker paragraph.
- Unchanged: throttle, retry counts and backoff (no evidence supports changing them), checkpoint logic, causal alignment, options completeness/OI-change rule, all data and model files.

## 4. Tests executed

- New tests cover: exhausted rate limit skips futures but still runs options; transient non-rate-limit failure does not open the circuit; non-retryable error does not; unexhausted retries do not; missing diagnostic does not; futures rate-limit keeps its diagnostic; circuit resets next cycle; all-failed status; and, through the real `AngelClient` with a fake SDK, that a confirmed rate limit makes exactly 4 calls (1 + 3 retries) and then trips the breaker, while an unrelated exception makes 1 call and does not.
- Full offline suite: `python -m unittest discover -s tests -t .` → **Ran 183 tests, OK** (173 earlier + 10 new). `py_compile` passed.

## 5. Remaining risks

- The rate-limit cause on Dec 10 is unproven. An external client on the same key or IP is a hypothesis; this breaker reduces damage but does not fix the cause.
- The breaker is keyed on the index source (the first candle call of a cycle) and futures. It does not yet put a limit on options calls after a rate limit, intentionally, because options limits are unverified. If options start failing with `provider_rate_limit`, treat that as new evidence.
- SmartAPI `fromdate` inclusive/exclusive behaviour and mid-session honouring remain unverified (see `INCREMENTAL_COLLECTION_OPTIMIZATION.md`). The overlap tolerates either, but confirm on the first run.
- Call count is still 9 per cycle in a healthy cycle. Merging the underlying LTP into the first options batch is untested live.
- The already running collector uses old code and must be restarted to pick up this change and the incremental fetching.

## 6. Command for the next supervised session

Stop any existing collector first (the process lock prevents two). Run from the repo root during market hours:

```
python main.py collect-derivatives --stop-after-close
```

For a single supervised cycle first: `python main.py collect-derivatives --once`.

Watch for: `request_mode` of `full_session` on the first cycle and `incremental` after; `rate_limit_circuit_open` in `last_scheduled_collection`; any `provider_rate_limit` log lines; the first incremental response confirming overlap rows are returned (this verifies `fromdate` semantics). Stop with Ctrl+C if rate-limit failures recur for several consecutive slots, and check for other clients on the same API key.
