# Stage 1.1: Session Context Implementation

Scope: session-context selection only. No indicators, features, state persistence or v2 builder.

## Files changed
- New: `src/features/session_context.py`
- New: `tests/test_session_context.py` (15 tests)
- New: this report
- Not modified: `FeatureBuilder`, the Stage 0 gate (`predict.py`, `validators.py`), `config/settings.py`, the model, schema, dataset, raw data.

## Existing code inspected
- Timestamps: Asia/Kolkata, naive values localised to IST (`predict.py`, `data_cleaner.py`).
- Calendar: there is no exchange-calendar library. The project convention is weekdays (Mon-Fri) minus `NSE_HOLIDAYS` (`settings.nse_holidays`, comma-separated ISO dates), used in `data_cleaner.py`, `dataset_builder.py` and `derivatives_scheduler.py`. The new module reuses exactly that rule.
- Decision alignment (`decision_alignment.py`) covers derivatives availability and was not needed for pure index-candle context. `data_available_at` handling belongs to the later feature stage.

## API
`build_session_context(candles, decision_timestamp, *, required_sessions=2, max_gap_days=5, holidays=None, special_sessions=())` returns a frozen `SessionContext` with:
- `status` (`available` or `unavailable`), `reason_code`, `message`, `available`
- `current`: today's candles up to and including the decision candle
- `context`: the prior complete sessions (empty when unavailable)
- `context_session_dates`, `assessments` (per prior session: accepted, reason)

`holidays=None` uses `NSE_HOLIDAYS` from settings. Inputs are copied and never mutated, sorted, de-duplicated or filled.

## Rules
1. Candles stamped after `decision_timestamp` are discarded first (no future data in either part).
2. The current date must be a trading day and its candles must be exactly 09:15 up to the decision stamp, with no gaps, duplicates or disorder, ending at the decision candle.
3. Each required prior session must be the immediately preceding trading day per the calendar. A trading day with no candles (an unconfigured holiday or missing data) breaks the chain: `insufficient_history`.
4. A prior session is accepted only if it has exactly the 75 stamps 09:15..15:25, no duplicates, is in order, and is not in `special_sessions`.
5. Calendar gap between consecutive chain sessions must be `<= max_gap_days` (default 5), else `max_gap_exceeded`.

Reason codes: `no_current_candles`, `non_trading_day`, `current_session_invalid`, `insufficient_history`, `session_incomplete`, `duplicate_or_unordered`, `special_session`, `max_gap_exceeded`.

## Tests
- `tests.test_session_context`: 15 tests, all passing. Covers two prior sessions with current/context separation, weekend and holiday transitions, missing prior and current candles, short and special sessions, duplicate and out-of-order candles (prior and current), IST/UTC/naive timestamps, insufficient history, maximum gap, future candles excluded, non-trading day and no input mutation.
- Full offline suite: 210 tests, OK (195 before this stage plus 15 new).
- SHA-256 of the model, schema, processed dataset and raw candles are identical to those recorded before Stage 0.

## Assumptions and limitations
- The holiday list comes only from `NSE_HOLIDAYS`. If it is incomplete, a missing holiday looks like missing data and context is refused (conservative, never wrong-accepting). Unscheduled special sessions (for example Muhurat trading) must be listed in `special_sessions`; short sessions are also caught by the 75-candle check.
- A session counts as complete only with the full 09:15-15:25 grid. A real early-close day would be rejected.
- The calendar-gap rule is measured between consecutive chain sessions, not against the number of non-trading days.
- Intraday missing-candle detection assumes the data source delivers full sessions; late-arriving corrections are not modelled here (`data_available_at` is a later-stage concern).
- No state is persisted; the function is pure.

Stage 1.2 (v2 feature builder) was not started.
