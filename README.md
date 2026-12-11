# NIFTY 50 Next 5-Minute Direction

A research and paper-trading project that classifies the next completed NIFTY 50
five-minute candle as `UP`, `DOWN`, or `SIDEWAYS` with a LightGBM multiclass
classifier. It does not submit orders.

## Requirements and setup

- Python 3.11 or newer
- Angel One SmartAPI account/API access and an enabled TOTP authenticator

```powershell
py -3.11 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
pip install -r requirements.txt
Copy-Item .env.example .env
```

Set `ANGEL_API_KEY`, `ANGEL_CLIENT_CODE`, `ANGEL_PIN`, and `ANGEL_TOTP_SECRET`
in `.env`. Credentials are read only from environment variables; never commit
`.env`. The fetch workflow resolves the instrument token from a downloaded
current Angel One instrument master. It selects the NSE NIFTY index (`NIFTY`,
instrument type `AMXIDX`/`INDEX`), not a NIFTY futures contract. No token is
hardcoded.

## Workflow

```powershell
python main.py fetch --start 2024-01-01 --end 2025-12-31 --refresh-master
python main.py train
python main.py predict
python main.py backtest
```

`fetch` requests history in non-overlapping windows capped at seven calendar
days and spaces requests by at least one second. These are conservative client
limits; consult Angel One for current account-specific limits. The window can
be reduced with `HISTORY_WINDOW_DAYS` but cannot be increased past seven days.
It saves validated raw
candles to `data/raw/nifty_5min.csv`. The API/account may impose stricter range
or rate limits. Requests are serialized, throttled, and retried with bounded
backoff. Authentication or data errors are surfaced and logged.

For approximately two years of history, a working command is:

```powershell
python main.py fetch --start 2024-12-09 --end 2026-12-04 --refresh-master
```

The command stops individual failed windows, preserves the existing validated
CSV, merges successful windows, creates a timestamped backup, and writes
`reports/nifty_historical_quality.json`. It never fabricates missing candles
or fills missing OHLCV values. Known downloaded trading days with at least 50
candles are resumed without another API request. The current quality report
was generated from real Angel One data; it is not a synthetic dataset.

The fetch command resumes incomplete date windows: complete trading windows
already present in the raw CSV are skipped. Downloaded batches are merged
without conflict, duplicates are handled only when their OHLCV values agree,
the existing CSV is backed up, and a temporary file is atomically replaced only
after validation. A JSON quality report is written to
`reports/nifty_historical_quality.json`, including requested/actual ranges,
candle counts, gaps, invalid/missing/zero-volume totals, data freshness,
API counters and failed date windows.

`train` performs chronological 70/15/15 train/validation/test evaluation,
purging the final sample at train and validation boundaries because its label
uses the following candle. LightGBM early stopping monitors validation
multiclass log loss. The saved class mapping is `0=DOWN`, `1=SIDEWAYS`,
`2=UP`. It saves the fitted estimator and exact ordered
feature schema in `models/nifty_lightgbm.joblib`. `predict` writes the latest
classification and class probabilities to `data/predictions/latest_prediction.json`.
Predictions reject candles that are incomplete, from the future, or over
15 minutes old by default (`MAX_PREDICTION_AGE_MINUTES`). `backtest` uses a
signal formed at one completed candle's close on the following candle's
open-to-close return, and writes the paper simulation to
`data/processed/backtest.csv`; transaction costs default to 2 bps per unit of
position change and can be set with `BACKTEST_FEE_BPS`.

The sideways band defaults to an absolute next-close return of 2 bps
(`SIDEWAYS_THRESHOLD=0.0002`). Labels at time *t* are computed from
`close[t+1] / close[t] - 1`. Features at *t* use only OHLCV and timestamp
information through candle *t*. No forward filling or synthetic candle/volume
generation is performed. EMA/RSI/MACD/ATR/Bollinger/ADX warm-up rows are
excluded from model training. Market-structure features include rolling
break-of-structure (BOS), change-of-character (CHoCH), and liquidity-sweep
events; these use only prior rolling highs/lows and the current completed bar.
When the provider reports zero index volume, raw zero values are retained and
undefined zero-denominator derived volume ratios are represented as neutral
zero features; the source volume itself is never imputed.

## Data quality and caveats

The cleaner rejects duplicate or out-of-order timestamps, missing OHLC/volume,
negative volume, and invalid OHLC relationships. Zero-volume bars are logged
and retained by default because index feeds can report unavailable volume;
set strict volume validation in code when zero volume is unacceptable. Coverage
checks report missing five-minute bars and calendar sessions without candles.
Trading days come from the versioned, verified NSE calendar
(`config/nse_calendar.json`, built from official NSE circulars): regular days,
holidays, special Saturday sessions, Muhurat and shortened sessions. Dates
outside the calendar's coverage are reported, not assumed. `NSE_HOLIDAYS` is
deprecated and ignored. The application never fills missing candles.

Historical retrieval, class balance, transaction costs, and index liquidity can
materially affect results. A backtest is not a forecast guarantee. Review
out-of-sample results and data integrity before any live use; this repository
intentionally has no order-placement functionality.

## Modules

- `src/angel`: authenticated API, instrument resolution, historical data
- `src/preprocessing`: OHLCV validation and resampling
- `src/features`: price-action, technical, volume, and market-structure features
- `src/labeling`: next-candle target
- `src/training`: LightGBM fit, chronological evaluation, model persistence
- `src/experiments`: isolated validation-only model experiments and artifacts
- `src/prediction`: latest-candle inference
- `src/backtesting`: cost-adjusted paper backtest
- `tests`: focused leakage, labeling, data-quality, and API-window tests

Run tests with:

```powershell
python -m unittest discover -s tests -v
```

## Prepare the ML dataset

No model is trained by dataset preparation:

```powershell
python main.py prepare
```

This reads the real raw CSV only, builds contiguous-block causal features,
aligns targets to the next exact five-minute candle, and writes:

- `data/processed/nifty_ml_dataset.csv`
- `reports/nifty_ml_dataset_quality.json`

The processed target is numeric (`0=DOWN`, `1=SIDEWAYS`, `2=UP`) and source
volume features/VWAP are excluded because index volume is zero in the source.
See [FEATURE_DOCUMENTATION.md](FEATURE_DOCUMENTATION.md) for feature definitions.

## Train and evaluate the real LightGBM model

With the processed dataset present, training does not use synthetic data:

```powershell
python main.py train
```

The trainer validates 75 features and numeric targets `0`, `1`, and `2`,
uses a chronological 70/15/15 split, purges 4 boundary-adjacent samples,
uses only training and validation data for candidate selection, and evaluates
the final selected model once on the untouched test partition. It writes:

- `models/nifty_lightgbm.joblib`
- `models/nifty_feature_schema.json`
- `models/nifty_training_config.json`
- `models/nifty_feature_importance.csv`
- `models/nifty_feature_importance.json`
- `models/nifty_test_confusion_matrix.csv`
- `reports/nifty_training_report.json`

Existing valid model files are backed up before replacement. Feature
importance indicates model usage and is not evidence of causation.
Classification metrics do not establish profitability.

## Diagnostic analysis

Read-only diagnostics for the frozen untouched test partition:

```powershell
python main.py diagnose
```

This writes `reports/nifty_model_diagnostics.json` and
`reports/NIFTY_MODEL_DIAGNOSTIC_REPORT.md`. It does not retrain, calibrate,
change the test partition, or overwrite the saved model.

## Controlled model experiments

Run isolated, chronological validation experiments with the current real
production dataset:

```powershell
python main.py experiments
```

The runner validates the saved 75-feature schema and reconstructs 2-bps labels
from real candles before running feature ablations, controlled LightGBM
parameter/class-weight comparisons, 3/5-bps target sensitivity, expanding
walk-forward folds, and chronological sigmoid/isotonic calibration checks.
Validation runs include majority-class and prior-candle baselines. Test metrics
are not used for selection: a candidate configuration is frozen first, and
only a candidate that passes the predeclared validation and walk-forward
criteria is scored on the untouched test set. If none qualifies, the runner
retains the existing model and references its already-published test result
without re-evaluating that partition.

Each run writes models, configurations, metrics, predictions, feature
importance, dataset hashes/manifests, and threshold-specific dataset copies
under a new `experiments/<timestamp>/` folder. Production datasets, model,
schema, and training report are never overwritten. The current experiment
summary is [NIFTY_CONTROLLED_EXPERIMENTS_20261207.md](reports/NIFTY_CONTROLLED_EXPERIMENTS_20261207.md);
the detailed machine-readable output is in
`experiments/20261207-125412/experiment_report.json`. No experiment result
should be interpreted as evidence of profitability.

## Prospective NIFTY index, futures, and options data (read-only research)

The historical index workflow remains unchanged. Prospective index candles
are stored separately from the production raw candle file, and the collection
commands never call order APIs:

```powershell
python main.py fetch-futures --start 2026-12-01 --end 2026-12-04
python main.py snapshot-options
python main.py collect-derivatives
python main.py derivatives-audit
```

`fetch-futures` resolves one NIFTY `FUTIDX` contract from the current instrument
master (NFO exchange), then saves its five-minute OHLCV and historical OI
separately under `data/raw/futures/`. Each record keeps its candle/OI market
timestamp, actual retrieval time, and `data_available_at`; historical rows are
not treated as if they were available at their old market time. Use
`--expiry YYYY-MM-DD` to select an exact expiry. A single contract is not a
continuous/rolled futures series; expired-contract history and roll selection
must not be inferred from the current master. The OI endpoint is per token and
only documented for live F&O contracts.

`snapshot-options` resolves every NIFTY `OPTIDX` token for one expiry from the
current instrument master, verifies its CE/PE symbol and strike, and requests
read-only `FULL` quotes in batches of at most 50 tokens. It separately requests
a FULL quote for the NIFTY index to capture the underlying spot price.
Exchange feed/trade timestamps, actual request times, capture completion, and
`data_available_at` are stored independently. Freshness is measured at capture
completion using the option and underlying exchange-feed timestamps. An old
`exchTradeTime` is retained and reported as the last-trade age, but does not by
itself make a fresh quote stale; it is still rejected if future-dated. Missing
or invalid feed timestamps, future-dated market timestamps, stale feed quotes,
or an incomplete chain reject the whole snapshot before persistence. Failure
diagnostics include CE/PE counts, per-field ages, retrieval times, the threshold,
and validation reasons. The collector derives
`change_in_open_interest` only by comparing complete prospective snapshots of
the same expiry and records the actual interval; it does not claim that SmartAPI
supplies historical per-strike OI changes. These are point-in-time snapshots,
not historical chain data. A later snapshot is never backfilled onto earlier
candles. The market-quote service documents a maximum of 50 symbols per request
and a one-request-per-second limit.

`collect-derivatives` also collects prospective NIFTY index candles using the
resolved NSE index token and the existing five-minute SmartAPI candle fetcher.
Completed candles are written to
`data/raw/index/nifty_5min_prospective.csv` with `timestamp` (candle start),
`retrieved_at`, and `data_available_at`. Retrieval and availability are recorded
at successful fetch completion and never backdated. Forming candles, duplicate
timestamps, invalid OHLCV, and conflicting existing candles are rejected.
Identical overlaps are idempotent and retain the original availability time.
Missing intervals, including missing trailing intervals, are reported in
`reports/nifty_index_collection_quality.json`; no candles or volume are
fabricated. The historical `data/raw/nifty_5min.csv` and its fetch workflow are
not modified by prospective collection.

**Incremental candle requests.** After the first cycle of a trading day, index
candles, futures candles and futures OI request only
`[newest persisted candle − overlap, 15:30]` instead of `09:15–15:30`. The
checkpoint is the newest candle for that date (and contract) already in the
collector's own CSV, so it cannot advance on a failed request, survives
restarts, and resets each trading day. If the newest closed candle is already
persisted, the request is skipped. Overlap rows are deduplicated by the existing
keys and keep their original `retrieved_at`/`data_available_at`; a candle first
retrieved late gets its late availability time. Options snapshots are not
incremental: they still require a complete CE/PE chain. Configure with
`INCREMENTAL_COLLECTION` (default `1`; `0` restores full-session requests) and
`INCREMENTAL_OVERLAP_CANDLES` (default `2`). This shrinks payloads; it does not
change the number of calls per cycle. See
`reports/INCREMENTAL_COLLECTION_OPTIMIZATION.md`.

**Rate-limit circuit breaker.** If the index request fails after all bounded
retries were confirmed `provider_rate_limit` responses, the futures candle/OI
requests for that cycle are skipped (`status: skipped`,
`skip_reason: rate_limit_circuit_open`). Options are still attempted, and the
circuit resets next cycle. No other error type opens it. See
`reports/NEXT_COLLECTION_READINESS.md`.

The market-hours scheduler collects index, futures, and options data for each
cycle (default five-minute cadence) with a configurable collection delay. Session
dates come from the verified NSE trading calendar: it skips holidays, ordinary
weekends, Muhurat/shortened sessions and any date outside the calendar's
coverage (`calendar_not_covered`), collects the verified Saturday special
session, and records collection failures and
missed schedule slots without catch-up API requests:

```powershell
python main.py collect-derivatives --interval-minutes 5 --delay-seconds 10
python main.py collect-derivatives --once
```

The cadence, delay, and maximum quote age are configurable with
`DERIVATIVES_COLLECTION_INTERVAL_MINUTES`,
`DERIVATIVES_COLLECTION_DELAY_SECONDS`, and
`DERIVATIVES_MAX_STALENESS_MINUTES`. `--once` checks the trading calendar and
market hours before SmartAPI authentication; outside market hours it
prints a skipped result and exits without broker requests. During market hours
it authenticates and attempts one collection cycle, then exits. The scheduler
repeats the market-hours check immediately before collection. Without `--once`
the process waits for each scheduled slot, writes completed records to separate
prospective index and derivatives files, and continues until stopped. Missed
slots caused by starting late, waking late, or an overlong collection are
recorded in the derivatives quality report and application log; they are not
replayed. The scheduler uses bounded SmartAPI retries (three by default,
maximum five) and one-request-per-second throttling. Its result is `partial` if
any attempted source fails or reports incomplete coverage, and `failed` if
every attempted source fails. No order-placement, modification, or cancellation
method is called.
The public SmartAPI facade exposes only `getCandleData`, `getOIData`, and
`getMarketData`; the request wrapper accepts only these bound facade methods.
Order placement/modification/cancellation methods are not exposed and are
rejected if passed to the wrapper.

The instrument-master selection rejects duplicate strike/type entries and
requires both CE and PE contracts at each selected strike. Quote requests are
split into batches of at most 50 contracts; a missing token, required OI/volume
field, or invalid/stale timestamp rejects the entire options snapshot before
CSV persistence. Missing futures OI rows or intraday candle gaps mark that
source `partial` rather than `completed`.

For `--once`, process exit codes are `0` for completed or skipped (outside
market hours), `2` for a partial cycle, and `1` when every attempted source
fails. Options collection failures include the failed collection stage and a
credential-redacted diagnostic message in the quality JSON; the application
log records the redacted traceback. `source_quality_audit` is a point-in-time
audit, not a live count; compare it with `last_scheduled_collection` for the
latest cycle.
The implementation details and offline validation are recorded in
[reports/INDEX_PROSPECTIVE_COLLECTION_IMPLEMENTATION.md](reports/INDEX_PROSPECTIVE_COLLECTION_IMPLEMENTATION.md).

Futures files (`data/raw/futures/nifty_futures_5min.csv` and
`nifty_futures_oi_5min.csv`) and the options archive
(`data/raw/options/nifty_options_snapshots.csv`) remain separate from both
historical and prospective index candles. Appends detect conflicting
duplicates, preserve prior rows, create a timestamped backup, and replace the
CSV atomically. Legacy schema migrations use actual saved retrieval/capture
times; unknown historical underlying prices and OI changes remain blank rather
than being reconstructed.

`derivatives-audit` writes a timestamped experiment folder under
`experiments/derivatives/`, along with any rows that have complete aligned
features. Its quality JSON reports counts, date coverage, data gaps, duplicates,
staleness at collection, required-field gaps, availability timestamp checks,
and aligned samples. Futures and options are aligned only when their recorded
availability is no later than the index candle decision time and their
observations are within the configured staleness window. The audit evaluates
only purged training/validation development rows; it does not inspect the
untouched test partition.
Candidate training is gated at 1,000 complete samples and 80% coverage of the
purged training-plus-validation development rows. The audit reads only
production timestamps to calculate the chronological boundary; it does not
load test features or labels, and does not evaluate the untouched test partition.
Selection criteria are recorded before validation runs; they require at least
0.01 mean walk-forward macro-F1 improvement, no more than 0.02 worst-fold
decline, and no more than 0.01 multiclass Brier-score degradation. A coverage
report is not a model-performance result. API feasibility, source fields,
limitations and current coverage are documented in
[reports/NIFTY_DERIVATIVES_DATA_SOURCE_FEASIBILITY.md](reports/NIFTY_DERIVATIVES_DATA_SOURCE_FEASIBILITY.md)
and [reports/NIFTY_DERIVATIVES_EXPERIMENTS.md](reports/NIFTY_DERIVATIVES_EXPERIMENTS.md).
The original model, 75-feature schema, production dataset and test results are
preserved.

Latest audit (2026-12-07) found no usable train/validation overlap: all 307
futures bars were retrieved after their market timestamps, while the sole
options snapshot post-dates the development data. No candidate dataset/model
was created and the untouched test partition was not read or evaluated. The
prospective scheduler was validated offline but not started for that audit.
Machine-readable results are in
`experiments/derivatives/20261207-135908/experiment_report.json` and
`reports/nifty_derivatives_data_quality.json`.
