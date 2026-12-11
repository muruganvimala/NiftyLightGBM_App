# December 10, 2026 Collection Failure Investigation

Offline analysis only: no broker authentication, requests, scheduler/collector run, `.env` access, model/dataset changes.
Evidence: `logs/application.log`, `reports/nifty_derivatives_data_quality.json`, source code.

## Confirmed root causes

### RC1 - Rate-limit response misclassified as non-retryable
- At 12:10:13 (index, NSE 99926000, FIVE_MINUTE, 09:15-15:30) and 12:10:17 (futures, NFO 58875) `getCandleData` raised
  `SmartApi.smartExceptions.DataException`: `Couldn't parse the JSON response ... b'Access denied because of exceeding access rate'`.
- The SDK could not parse the plain-text gateway body as JSON, so it raised `DataException` (no HTTP status attached).
- `_classify_sdk_exception` (`src/angel/angel_client.py`) only recognised HTTP status codes and transport exceptions, so
  the result was `retry_reason=unclassified_sdk_exception`, `retryable=false`: zero retries despite `max_retries=3`.
- `_classify_error_response` (dict responses) also did not match the phrase "exceeding access rate".

### RC2 - Underlying LTP timestamp "future-dated" by 19 ms
- Stored diagnostics: `exchFeedTime` = 12:10:21+05:30, `retrieved_at` = 12:10:20.981054+05:30, age = -0.019 s.
- Parsing and timezone are correct: `_parse_quote_timestamp` parses `%d-%b-%Y %H:%M:%S` and localises to IST; no UTC/IST
  shift or date rollover is involved (a 5.5 h error or a day error would be orders of magnitude larger).
- The feed time has whole-second resolution and the local clock is not exchange-synchronised, so the feed time can lead
  the local retrieval clock by less than one tick. The old check was `source_timestamp > retrieved_at` with zero tolerance.

## Request trace per cycle (code evidence)
Order: index `getCandleData` -> futures `getCandleData` + `getOIData` -> options (`getMarketData` underlying, then
option quotes in batches of 50). All go through `AngelClient.request`, which holds a per-instance lock and enforces
>= 1.0 s between calls (constructor rejects less). The throttle is therefore global across operations and
components inside one process (verified by test). Observed spacing 12:10:13.55 -> 12:10:17.35 (3.8 s) confirms it.
The instrument master is loaded from a cached/plain download, not via `client.request`.

## Hypotheses (not proven)
- Why the provider rate-limited: a second process or another application using the same API key/IP is the likeliest
  explanation, since this process spaced requests >= 1 s. Only this app is guarded by the lock file
  (`logs/derivatives_collector.lock`); other apps cannot be detected. SmartAPI's `getCandleData` limit may be stricter
  than 1 request/second (provider limits are not documented in the repo).
- Earlier manual/test runs earlier that morning may have consumed the per-key quota.
- Whether the feed leads the clock due to local clock drift or exchange rounding: not determinable offline.

## Changes
1. `src/angel/angel_client.py`
   - `_classify_sdk_exception`: messages containing "exceeding access rate", "access rate", "rate limit", "too many requests"
     (after credential redaction) and HTTP 429 -> `retryable=True`, `retry_reason=provider_rate_limit`. All other
     `DataException`s remain non-retryable.
   - `_classify_error_response`: same phrases -> `provider_rate_limit` (permanent auth/validation terms still win).
   - `_backoff_seconds`: bounded backoff; rate limits wait 5/10/15 s (+<=0.5 s jitter, capped 20 s), others unchanged
     (<= 8 s). Retry counts remain bounded by `max_retries` (default 3, hard cap 5). Throttle still applies before every attempt.
2. `src/angel/derivatives_data.py`
   - `FEED_TIMESTAMP_RESOLUTION = 1 s`: the underlying quote is rejected as future-dated only if the feed time leads
     retrieval by more than one second. Stale, missing, and later snapshot-level checks (feed/trade vs capture completion,
     >1 min after retrieval, `data_available_at >= source_timestamp` in feature building) are unchanged, so causal rules are
     not weakened: `data_available_at` is the options capture completion, which is after the quote.
3. `tests/test_collection_failures.py` (new, 12 tests); `tests/test_pipeline.py`: two scheduler tests now pass
   `lock_path=None` so they no longer collide with a real running collector's lock (they failed while PID 16336 was live).

## Tests
`python -m unittest tests.test_collection_failures tests.test_continuous_scheduling tests.test_decision_alignment tests.test_pipeline`
-> **149 tests OK**. New coverage: access-rate exception retryable; other `DataException` not retried; retry then success;
bounded retries (3 attempts at `max_retries=2`); rate-limit dict response; global throttle across three operations;
sub-second feed lead accepted; 2 s/30 s/1 h future rejected; IST/UTC clocks; UTC-mislabelled feed rejected as stale;
date rollover accepted/rejected correctly.

## Remaining risks / notes
- Not live-validated. A collector (PID 16336) was running during this task and still uses the pre-fix code; restart it to apply fixes.
- Retrying a rate limit adds up to ~30 s per request; with three requests in a cycle this may overrun the 5-minute slot
  guard only in extreme cases (overruns are recorded as missed, no catch-up).
- Retries do not fix a persistent quota breach by another process; stop the other client.
- The 1 s tolerance is a quantisation allowance; if skew > 1 s recurs, fix the machine clock (NTP) rather than widening it.
- Logs show many test-noise entries (2025 dates); tests write to the real `logs/application.log`.
