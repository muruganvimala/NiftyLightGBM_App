# Decision-Time Alignment Implementation

## Problem 1 – Prospective index collection
- `data/raw/index/nifty_5min_prospective.csv` is still absent. The 2026-12-10 `fetch_index_candles` failure is **not reproduced and its root cause is unproven**. The index uses the same resolver, fetcher and window as the futures request that succeeded, and the historical index download works with token 99926000 (NSE "Nifty 50").
- No change to the index request was made without live evidence. The existing collector already rejects forming and invalid candles, rejects duplicates, is idempotent, records `retrieved_at`/`data_available_at`, and writes to a file separate from the historical `data/raw/nifty_5min.csv`.
- The scheduler's index failure result now carries the safe `api_diagnostic` (from the earlier diagnostics work) so the next supervised run reveals the SmartAPI message.

## Problem 2 – Decision-time policy
Implemented in `src/features/decision_alignment.py` (`DecisionTimePolicy`, `build_decision_table`, `assert_no_lookahead`, `summarize_decision_table`).

Per index candle (start `t`, end `t+5m`):
1. **Index**: needs `data_available_at` (rows without it are unusable; availability is never inferred), availability >= candle end (otherwise error), within regular session (09:15–15:30), and delay <= `decision_max_index_delay_seconds`.
2. **Futures price**: the candle with the same token and timestamp, completed, delay since candle end <= `decision_max_futures_delay_seconds`.
3. **Futures OI**: same key, delay <= `decision_max_oi_delay_seconds`.
4. **Options**: latest complete snapshot (all expected CE/PE contracts) with `data_available_at <= base_decision + decision_options_max_wait_seconds`; oldest feed timestamp age at decision <= `decision_max_options_age_seconds`. Trade timestamps are not used for freshness.
5. **Decision time** = max `data_available_at` of the sources used in that tier (index → futures → futures+OI → full). Sources outside their limits are excluded and never move the decision time.
6. **Superseded**: a row is unusable if the next contiguous candle was already available at the decision time (stops retroactive batches being treated as live).
7. **Target**: `TargetGenerator` rule (DOWN 0 / SIDEWAYS 1 / UP 2, threshold 0.0002) from the candle exactly t+5m on the same day; NA across gaps or sessions. `target_candle_timestamp` = t+5m.

Example: candle ends 10:05:00, index 10:05:08, futures 10:05:09, options 10:05:10 → decision 10:05:10.

Config (env-driven, `config/settings.py`): `decision_max_index_delay_seconds`=120, `decision_max_futures_delay_seconds`=120, `decision_max_oi_delay_seconds`=120, `decision_max_options_age_seconds`=300, `decision_options_max_wait_seconds`=30.

`build_futures_features` and `align_options_features` accept optional `decision_times`; defaults are unchanged (legacy behaviour preserved).

## Modified / new files
- `config/settings.py` (new settings)
- `src/features/derivatives_features.py` (`decision_times` option, `_decision_index`)
- `src/features/decision_alignment.py` (new)
- `src/angel/derivatives_scheduler.py` (`api_diagnostic` in index failure result)
- `tests/test_decision_alignment.py` (new, 28 tests)

Production model, 75-feature dataset, historical data and the test partition were not touched.

## Tests
`python -m unittest tests.test_decision_alignment tests.test_pipeline` → **126 tests, OK**; `py_compile` clean. Covered: late index retrieval, futures/options before/after decision, stale futures/options, incomplete snapshot, missing candle/interval, market-close decision, target alignment, retroactive batches, rows without availability metadata, no-look-ahead assertion, feature-level `decision_times`.

## Limitations
- Index failure root cause unconfirmed; needs a supervised live run.
- Single futures contract assumed; no rollover handling.
- The options wait window (30 s) is a policy choice to tune.
- Not validated on live data (existing futures rows from 12-01..12-04 were retrieved retroactively and are excluded as stale/superseded).
- The test suite writes log lines to `logs/application.log`.
