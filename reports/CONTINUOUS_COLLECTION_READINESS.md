# Continuous Collection Readiness

## 1. Does continuous scheduling already exist?
Yes. `DerivativesCollectionScheduler.run_forever()` (`src/angel/derivatives_scheduler.py`) already provided:
- Slots at market open + n×5 min + `DERIVATIVES_COLLECTION_DELAY_SECONDS` (default **10 s**) through 15:30 + delay; weekends/`NSE_HOLIDAYS` skipped.
- Single-threaded cycle: index → futures (candle + OI) → options, each in its own try/except, so one failed source does not affect saved records of another (each source writes its own file atomically).
- No catch-up: slots missed at startup, because the scheduler woke late, or because a cycle overran are recorded in `reports/nifty_derivatives_data_quality.json` (`scheduler_runtime`: `missed_slots`, reason, `catch_up_requests_made = 0`) and logged.
- Existing API throttling (≥ 1 s between requests) and bounded retries (`API_MAX_RETRIES`, default 3, hard cap 5, backoff 2^n s up to 8 s).
- Idempotent storage (duplicate keys never added; stored `retrieved_at`/`data_available_at` are kept, never rewritten).

## 2. Gaps found and implemented
| Gap | Change |
|---|---|
| Two collector processes could run concurrently (overlap across processes) | New OS-level exclusive lock (`logs/derivatives_collector.lock`, released automatically on process death). A second process exits with code 1 (`CollectionAlreadyRunningError`). |
| Scheduler never stopped after the close (slept until next session) | `run_forever(stop_after_close=True)` / CLI `--stop-after-close`: exits after the last slot of the session; does not start at all if no slots remain today. |
| An unexpected exception from a cycle (e.g. report-file I/O error) could kill the loop | Each cycle wrapped; the error is logged and the scheduler resumes at the next slot. |
| Delay outside the required window not flagged | Warning logged if `DERIVATIVES_COLLECTION_DELAY_SECONDS` is outside 10–30 s. |
| Ctrl+C produced a traceback | `main.py` catches `KeyboardInterrupt` and exits cleanly. |

## 3. Command
```powershell
python main.py collect-derivatives --stop-after-close
```
Optional: `--expiry 2026-12-29`, `--delay-seconds 15` (keep 10–30), `--interval-minutes 5` (keep 5). Start it before 09:20 (or any time during the session) from the repo root. Without `--stop-after-close` the process waits for the next session indefinitely. Single supervised cycle remains: `python main.py collect-derivatives --once`.

## 4. Behaviour
- **Startup**: acquires lock; logs delay warning if needed; records any already-passed slots of today as `scheduler_started_after_slot` (no requests for them); waits for the next slot. Started after close with `--stop-after-close`: exits immediately.
- **Each cycle**: ~10 s after candle close; collectors fetch only today's candles (≤ 75 rows; a bounded day window, not multi-day history) and one options snapshot; new rows get actual `retrieved_at`/`data_available_at`.
- **Missed slots**: `scheduler_woke_after_next_slot`, `previous_collection_overran_slot`, `scheduler_started_after_slot`; the scheduler resumes at the next eligible slot and never starts a concurrent cycle.
- **Failures**: per-source failure dict (with redacted `api_diagnostic`); overall status `partial`/`failed`; scheduler continues next slot.
- **Shutdown**: Ctrl+C (clean exit, lock released), end of session with `--stop-after-close`, or process death (lock released by OS).
- **Restart**: safe; existing files are loaded, duplicates are ignored, missing intervals are not backfilled as prospective samples (any rows fetched later keep their late `data_available_at` and are rejected by the freshness policy).

## 5. Can a cycle finish before the next slot?
Observed Dec 10 cycle: index 11:58:00 → options complete 11:58:18, about **18 s**. Per cycle ≈ 1 index + 2 futures + about 5 quote batches (236 contracts at 50 per batch) + underlying ≈ 9–10 requests at ≥ 1 s spacing. Estimated worst case with retries (backoff ≤ 8 s, ≤ 3 retries per request) is on the order of 100 s, which is below the 300 s slot (estimate, not measured). If a cycle ever overruns, the slot is recorded as missed and no concurrent cycle starts (tested).

## 6. Options OI-change rules (unchanged, re-verified)
Changes use only the previous **complete** snapshot with identical token set and expiry and an interval of 4–6 min; otherwise NaN (Dec 10: the 143.455-min interval produced NaN). This needs consecutive on-slot snapshots; continuous collection provides ~5-min spacing (about 5 min + capture time, within the tolerance).

## 7. Tests (offline, fake clock, no broker)
`tests/test_continuous_scheduling.py` (10 tests): slot timing 10 s after close; no overlap; overrun records missed slot and resumes next slot; mid-session restart (9 missed slots, no catch-up requests); failed source doesn't stop the loop; unexpected cycle exception doesn't stop the loop; stop after close; no start after close; weekend/outside hours; process lock exclusivity.
Full run: `python -m unittest tests.test_continuous_scheduling tests.test_decision_alignment tests.test_pipeline` → **137 tests OK**; `py_compile` OK.

## 8. Modified files
- `src/angel/derivatives_scheduler.py` (lock, `stop_after_close`, per-cycle guard, delay warning)
- `main.py` (`--stop-after-close`, lock error and Ctrl+C handling)
- `tests/test_continuous_scheduling.py` (new)
- `reports/CONTINUOUS_COLLECTION_READINESS.md` (new)

## 9. Remaining limitations
- Not run live; no authentication performed.
- A restart in the 10–30 s window after a slot still records that slot as missed (no catch-up by design).
- The day-window fetch re-downloads today's candles each cycle (bounded, idempotent), and mid-day restarts store earlier candles with late availability; the decision policy rejects them.
- SmartAPI session expiry mid-run is not auto-refreshed; a failing login would show as failed cycles (stop and restart).
- Tests append to `logs/application.log`; existing scheduler tests create the lock file in `logs/`.
- Single futures contract; no rollover handling.
