# Prospective NIFTY Index Collection Implementation

## Summary

Prospective NIFTY 50 five-minute candles are now collected as part of
`collect-derivatives`, alongside the existing futures and options sources. The
collector reuses the authenticated `AngelClient`, current instrument-master
resolution, and `HistoricalDataFetcher`; it does not add a separate SmartAPI
request implementation.

The historical workflow and `data/raw/nifty_5min.csv` remain separate and
unchanged. No collection was run during implementation.

## Collection behavior

- Resolves the NIFTY index instrument from the current instrument master and
  uses its exchange and token; it does not hardcode a token.
- Fetches the current trading date at the existing `FIVE_MINUTE` interval.
- Allows weekdays during the configured NSE session and the configured
  post-close delay, excluding dates in `NSE_HOLIDAYS`.
- Rejects non-timezone-aware, out-of-date, misaligned, duplicate,
  out-of-order, future-starting, incomplete, or invalid OHLCV candles.
- Validates prices as positive, volume as non-negative, and OHLC relationships.
- Writes validated rows to
  `data/raw/index/nifty_5min_prospective.csv` with this schema:

  `timestamp, open, high, low, close, volume, retrieved_at, data_available_at`

  `timestamp` is the candle start in Asia/Kolkata. `retrieved_at` and
  `data_available_at` are the actual successful fetch completion time; a row
  is accepted only when that time is at or after the candle completion.
  Historical candles returned by the same-day API request are not assigned
  earlier availability times.
- Identical overlaps are idempotent and preserve the original availability.
  Conflicting overlaps fail before the CSV is replaced. Persistence uses a
  temporary file and atomic replacement, with a backup when replacing an
  existing file.
- Records missing five-minute intervals from session open through the latest
  completed slot in `reports/nifty_index_collection_quality.json`. Empty API
  responses and missing trailing intervals are reported; no data is fabricated.

The index loader validates the prospective schema, timestamps, availability
ordering, and OHLCV values before exposing rows to feature alignment.

## Scheduler behavior

`python main.py collect-derivatives --once` performs the existing market-hours
check before authentication. In market hours it authenticates once, then
attempts one collection cycle for index, futures, and options. It does not enter
the continuous scheduler. The command remains read-only and uses only the
existing market-data API facade.

The continuous scheduler records missed slots when it starts after a due slot,
wakes after a due slot, or a previous collection overruns a slot. Misses are
written to the derivatives quality report and application log. It does not
issue catch-up requests for missed cycles.

## Integration and safety

- Prospective index data is stored separately from historical model candles,
  processed datasets, feature schemas, models, and training reports.
- Existing futures and options feature calculations were not changed.
- A synthetic integration test confirms an index row can be loaded and joined
  with futures data only when its `data_available_at` permits use at the index
  candle decision time.
- No order placement, modification, or cancellation API is exposed through the
  market-data client.
- No live broker request, scheduler run, model training, `.env` inspection, or
  untouched test-partition access occurred.

## Offline validation

With `PYTHON_DOTENV_DISABLED=1`:

- 21 focused prospective-index, scheduler, and CLI safety tests passed.
- 4 additional causal futures/options alignment tests passed.
- `py_compile` passed for `src/angel/index_data.py`,
  `src/angel/derivatives_scheduler.py`, `main.py`, and
  `tests/test_pipeline.py`.
- `python main.py collect-derivatives --help` succeeded.

The tests cover completed and forming candles, timestamp availability,
duplicate/idempotent persistence, invalid OHLCV, missing and empty intervals,
historical-file isolation, API failure/retry handling, causal futures
alignment, scheduler startup/overrun misses, and one-shot authentication and
exit behavior. All API interactions in tests use mocks/fakes.

## Remaining limitations

- This implementation was not exercised against Angel One. Provider delays,
  missing intraday responses, account-specific limits, or instrument-master
  changes can still cause partial collection; those conditions must be
  evaluated from the generated quality report during a controlled run.
- Availability timestamps use the host clock. Keep the system clock
  synchronized; the collector rejects a retrieval time earlier than its
  request time but cannot independently verify clock accuracy.
- Holiday exclusions depend on the configured `NSE_HOLIDAYS` list rather than
  a live exchange calendar.
- Index failure quality records include the failure stage, exception type, and
  recorded time. Detailed exception messages are intentionally not copied into
  this new report to avoid persisting potentially sensitive API diagnostics.

## Manual command

Run manually during market hours only:

```powershell
python main.py collect-derivatives --once
```

Exit codes are `0` for completed or skipped, `2` for partial, and `1` when all
attempted sources fail. The command was not run as part of this implementation.
