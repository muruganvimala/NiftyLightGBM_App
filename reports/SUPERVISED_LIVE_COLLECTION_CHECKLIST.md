# Supervised Live Collection Checklist

Prepared offline. No authentication, broker request, collector or scheduler run was performed. `.env` was not inspected.

## Pre-flight verification (code inspection + offline tests)

| # | Check | Result |
|---|-------|--------|
| 1 | Index API diagnostic in final result | `ProspectiveIndexCandleCollector.collect()` re-raises after writing a failure result (`api_diagnostic` included) to `reports/nifty_index_collection_quality.json` and logging it. The scheduler's `result["index"]` carries `api_diagnostic` from the exception. **Gap fixed:** the scheduler's `last_scheduled_collection` quality entry omitted `api_diagnostic`; it is now included. |
| 2 | No secrets logged | Diagnostics go through `redact_diagnostic` (api key, client code, PIN, TOTP, JWT/refresh/feed tokens, password, `x-*` headers). Logged request parameters are limited to exchange, symboltoken, interval, fromdate, todate. Login logs only "Authenticated with Angel One SmartAPI." SDK logger is disabled. Operator must still grep logs after the run (see below). |
| 3 | CSV path and directory | `data/raw/index/nifty_5min_prospective.csv` (`PROSPECTIVE_INDEX_PATH`); `mkdir(parents=True)` then temp file + `backup_and_atomic_replace`. Directory does not yet exist; it is created on first save. |
| 4 | Duplicates / incomplete candles | Forming candles are rejected, OHLC validated, duplicate timestamps rejected, persist is idempotent (covered by `ProspectiveIndexCollectionTests`). |
| 5 | `retrieved_at` + `data_available_at` | Index, futures price, futures OI and options all record both. Options use capture-completion time. |
| 6 | Decision-time explanations | `build_decision_table` emits `index_/futures_/oi_/options_exclusion_reason`, per-tier decision times, `superseded_*`, `usable_*`. It is an offline analysis step, not run by the collector. |
| 7 | Options wait bounded | **Gap fixed:** `DecisionTimePolicy.options_max_wait` was only validated as non-negative; it is now limited to 0–120 s (default 30 s). New test `test_options_wait_is_bounded`. The wait is applied only during offline alignment; the collector never sleeps for it. |
| 8 | No order capability | grep for `placeOrder/modifyOrder/cancelOrder/gttCreate` in `src/` → 0 matches. The client wrapper exposes only `getCandleData`, `getOIData`, `getMarketData` plus login/logout. |
| 9 | Historical/model files safe | Collector writes only `data/raw/index/…`, `data/raw/futures/…`, `data/raw/options/…` and `reports/*quality*.json`. Historical `data/raw/nifty_5min.csv`, `data/processed/*` and `models/*` are written only by `fetch`/`prepare`/`train`, which this command never calls. |

Tests: `python -m unittest tests.test_decision_alignment tests.test_pipeline` → **127 tests OK**; `py_compile` OK.

## Before running
1. Backup (optional): copy `data\raw\futures`, `data\raw\options`, `models` aside.
2. Confirm NSE is open (Mon–Fri, not a holiday, 09:15–15:30 IST) and at least ~5 minutes into a session so a completed candle exists (ideally after 09:21).
3. Run from the repo root with the project virtualenv active.

## Exact command (single supervised cycle)
```powershell
python main.py collect-derivatives --once
```
Optionally add `--expiry 2026-12-29` to pin the futures/options expiry. Do **not** run without `--once` (that starts the long-running scheduler). Do not use `fetch`, `train` or `prepare`.

Exit codes: 0 = completed or outside market hours, 2 = partial, 1 = failed.

## Expected source statuses
- `index`: `completed` (or `partial` if `missing_intervals` exist, e.g. first cycle of the day with gaps). Expect `rows_saved` ≥ 1, `incomplete_candles_rejected` = 0 or 1 (the forming candle), `availability_before_candle_completion` = 0.
- `futures`: `completed`, price and OI rows saved for `NIFTY29DEC26FUT` (token 58875).
- `options`: `completed`, saved contracts = expected contracts (268 previously; 134 CE + 134 PE).
- Overall `status`: `completed`, exit code 0.

If index is `failed`, an `api_diagnostic` object (operation `getCandleData`, request parameters, retryable flag, provider message/code) must be present. This is the key information the run is meant to obtain.

## Expected output files
- `data/raw/index/nifty_5min_prospective.csv` (new; columns timestamp, open, high, low, close, volume, retrieved_at, data_available_at)
- `data/raw/futures/nifty_futures_5min.csv`, `nifty_futures_oi_5min.csv` (appended)
- `data/raw/options/nifty_options_snapshots.csv` (appended with a new snapshot)
- `reports/nifty_index_collection_quality.json`, `reports/nifty_derivatives_data_quality.json` (updated)
- `logs/application.log` (appended)

Unchanged: `data/raw/nifty_5min.csv`, `data/processed/nifty_ml_dataset.csv`, `models/*`.

## Required log / result fields
- Index: `status`, `trading_date`, `received_candles`, `completed_candles_received`, `incomplete_candles_rejected`, `rows_saved`, `first_timestamp`, `last_timestamp`, `retrieved_at`, `data_available_at`, `missing_interval_count`, `failure_stage`, `error_type`, `api_diagnostic`.
- Futures: `price_rows_received/saved`, `oi_rows_received/saved`, `retrieved_at`, `data_available_at`.
- Options: snapshot id, saved vs expected contract count, CE/PE counts, `capture_completed_at`, `data_available_at`, underlying timestamps.
- Failure log events: `prospective_index_collection_failure`, `smartapi_request_failure` (attempt, max_retries, retryable, retry_reason, operation, request_parameters), `options_collection_failure`.

## Post-run verification
1. `rows_saved` > 0 and the CSV exists; no row has `data_available_at` earlier than `timestamp + 5 min` or earlier than `retrieved_at`.
2. Last saved index candle ends at or before `retrieved_at` (no forming candle).
3. Re-running within the same candle must add 0 rows (idempotency); do this at most once, and not within 1 second of the previous request (API throttle is ≥ 1 s per request).
4. Search `logs/application.log` and the reports for secrets (e.g. `Select-String -Pattern 'jwt|Bearer|api[_-]?key|totp|pin' -Path logs\application.log`); expect nothing that is a real value.
5. Confirm modification times of `data\raw\nifty_5min.csv`, `data\processed\nifty_ml_dataset.csv` and `models\*` are unchanged.

## Error-handling procedure
1. **Index failed with `api_diagnostic`**: record `retryable`, provider message/code, request parameters. Do not rerun repeatedly. Retries are already bounded (`API_MAX_RETRIES`=3, hard cap 5, ≥1 s spacing) and non-retryable errors are not retried. Share the diagnostic (it is redacted) and decide on a fix offline.
2. **Index failed without diagnostic** (`error_type` of validation/stage error): use `failure_stage` to locate the cause (`validate_collection_time`, `resolve_index_instrument`, `validate_index_candles`, `persist_index_candles`).
3. **Rate-limit/transient error**: wait at least one full 5-minute slot before one manual retry.
4. **Partial status**: keep the data already saved; do not backfill or backdate missing candles.
5. **Futures or options failed while index succeeded**: report; do not rerun the whole cycle more than once.
6. Never edit the CSVs by hand. If a file looks corrupted, restore from the automatic backup created by `backup_and_atomic_replace` or your pre-flight copy.

## Safe stopping conditions
Stop and do not rerun if any of the following occur:
- Any credential, token or header value appears in output or logs.
- Authentication fails repeatedly (risk of account lockout) — do not retry more than once.
- Two consecutive cycles fail with the same non-retryable error.
- Any historical dataset, processed dataset or model file's modification time changes.
- A saved index row has `data_available_at` before candle completion, or includes the forming candle.
- Row counts decrease or duplicates appear in any CSV.
- The command is still running more than ~5 minutes (the single cycle should finish in seconds); interrupt with Ctrl+C.

## Remaining limitations
- No live validation yet; index failure root cause remains unproven until this run.
- Decision-time alignment is an offline step; the collector does not apply it.
- Single futures contract assumed; no rollover handling.
- Offline tests also write to `logs/application.log`.
