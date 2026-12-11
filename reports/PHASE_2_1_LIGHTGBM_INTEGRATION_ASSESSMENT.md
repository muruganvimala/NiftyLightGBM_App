# Phase 2.1 — LightGBM integration assessment

## Conclusion

A separate Python inference service is technically feasible, but is **not
implemented or cleared for live use**. The .NET API can act as the sole
backend-for-frontend and call a versioned, private Python service. Existing
mock behavior must remain clearly separate. Before integration, resolve import
side effects, validate the actual model bundle against its sidecar, establish
reliable point-in-time candle availability and series semantics, and approve a
service contract and dependency changes.

This assessment did not run inference, deserialize the model, access `.env` or
credentials, connect to a broker or database, retrain, generate data, or
modify Python code, the model, datasets, or feature schema.

## Model, schema and loading

- The existing model is
  [`models/nifty_lightgbm.joblib`](../models/nifty_lightgbm.joblib), 495,709
  bytes, SHA-256
  `93b02124e8b7560cbe3474919dd208bcae243b00a8e5e4f914525463829d9170`.
  This hash identifies the inspected file, not its trustworthiness or model
  quality.
- [`ModelManager`](../src/training/model_manager.py) calls `joblib.load` on
  each `predict_latest` invocation. It requires a dictionary with `model`,
  `feature_names`, `classes`, and `format_version == 1`. Joblib/pickle
  deserialization can execute code: load only a trusted, integrity-verified
  artifact in an appropriately restricted environment.
- The sidecar [`nifty_feature_schema.json`](../models/nifty_feature_schema.json)
  has 75 declared, listed, unique feature names; SHA-256
  `d72300c84299789e795ccbebb5a846e4d612d4ae05b018513e8ebe5213ce8c46`.
  The training source writes the bundle and sidecar from the same
  `feature_names`, but this does not prove that the *current* files still
  correspond. The actual embedded names, classes, and estimator were not
  deserialized. Static pickle-opcode inspection identified a LightGBM
  classifier reference but did not reach bundle metadata because joblib's
  serialized array data is not a plain pickle opcode stream.
- Training source saves numeric classes `[0, 1, 2]`, and the sidecar maps them
  to DOWN, SIDEWAYS, UP. Actual bundle classes and estimator probability order
  remain unverified. A future controlled verification must compare bundle
  features and classes, estimator classes, sidecar, hashes, and dependency
  versions before enabling inference.

## Ordered 75-feature V1 sidecar

The following is the complete sidecar order, not a separately verified
extraction from the joblib bundle. V1 is distinct from the separate 60-feature
V2 research architecture.

```text
 1  open
 2  high
 3  low
 4  close
 5  candle_body
 6  candle_body_pct
 7  upper_wick
 8  lower_wick
 9  candle_range
10  candle_range_pct
11  is_bullish
12  is_bearish
13  previous_candle_return
14  consecutive_bullish
15  consecutive_bearish
16  inside_bar
17  bullish_engulfing
18  bearish_engulfing
19  return_1
20  return_3
21  return_6
22  return_12
23  ema_5
24  close_to_ema_5
25  ema_9
26  close_to_ema_9
27  ema_20
28  close_to_ema_20
29  ema_50
30  close_to_ema_50
31  rsi_7
32  rsi_14
33  roc_3
34  roc_6
35  roc_12
36  roc_24
37  macd
38  macd_signal
39  macd_histogram
40  atr_14
41  atr_pct
42  bollinger_middle
43  bollinger_upper
44  bollinger_lower
45  bollinger_width
46  bollinger_percent_b
47  adx_14
48  minute_of_day
49  day_of_week
50  session_progress
51  distance_to_high_12
52  distance_to_low_12
53  rolling_range_12
54  rolling_support_12
55  rolling_resistance_12
56  distance_to_support_12
57  distance_to_resistance_12
58  distance_to_high_36
59  distance_to_low_36
60  rolling_range_36
61  rolling_support_36
62  rolling_resistance_36
63  distance_to_support_36
64  distance_to_resistance_36
65  higher_high
66  higher_low
67  lower_high
68  lower_low
69  structure_trend
70  bullish_bos
71  bearish_bos
72  bullish_choch
73  bearish_choch
74  liquidity_sweep_high
75  liquidity_sweep_low
```

## Feature pipeline and one-prediction input

[`FeatureBuilder`](../src/features/feature_builder.py) validates OHLCV column
presence and groups timestamps into exactly five-minute contiguous blocks.
It builds the ordered inputs from
[`candle_features.py`](../src/features/candle_features.py),
[`technical_indicators.py`](../src/features/technical_indicators.py), and
[`market_structure.py`](../src/features/market_structure.py), then replaces
infinities with missing values and drops incomplete feature rows. The groups
are candle geometry/returns, causal EMA/RSI/MACD/ATR/Bollinger/ADX/ROC, and
time/rolling structure/BOS/CHoCH/sweeps. No volume or VWAP feature is in this
V1 sidecar, although the pipeline requires a volume column.

[`predict_latest`](../src/prediction/predict.py) accepts a pandas DataFrame,
optional model path, and optional current time. For the existing CLI's
behavior, provide a non-empty, chronologically sorted DataFrame with an
Asia/Kolkata `DatetimeIndex` and numeric `open`, `high`, `low`, `close`, and
`volume` for completed five-minute NIFTY candles. Use the existing
[`DataCleaner`](../src/preprocessing/data_cleaner.py) path: it normalizes
timestamps to IST, rejects duplicate/out-of-order timestamps, missing OHLC or
volume, invalid/non-positive OHLC and negative volume, and retains zero volume.
The feature builder alone does not enforce all of those quality checks.

The actual function uses `candles.index[-1]` even though `FeatureBuilder`
can accept a `timestamp` column; a timestamp column with an unrelated default
index is not a safe direct-call input. Normalize to IST *before* building
features: time-of-day features use the input index, while freshness checks
convert their own index to IST.

For a prediction, the latest block must have at least **50 consecutive
five-minute candles**, a complete latest feature row, and a latest candle
timestamp within **13:20–15:20 IST inclusive**. `predict_latest` assumes the
timestamp is a candle start and requires `timestamp + 5 minutes <= now` and
age no greater than the configured maximum (15 minutes by default). These are
existing application rules, not verified vendor timestamp or publication
guarantees. A flat or otherwise degenerate block can still produce unavailable
indicator values even with 50 bars.

Do not treat exactly 50 trailing candles as generally equivalent to the
existing full-block computation: recursively calculated EMA/ADX and
structure-trend state depend on earlier candles within that block. Supply the
same full available contiguous block, typically from session start, and
preserve the existing gap/reset behavior. Missing candles or volume must not be
fabricated. A valid next-candle target is not an input at prediction time.

The current function itself does not establish exchange session validity,
provider series, actual candle publication/finality, or CAS behavior. Prior
[Stage 1.8](STAGE_1_8_ANGEL_ONE_CANDLE_CAS_AUDIT.md) documents those
unresolved vendor semantics; existing verified calendar coverage ends
2026-01-02. Preserve all provider, session, freshness, and availability gates;
do not infer safety from a timestamp or bypass a gate for integration.

## Prediction and probability contract

On the eligible path the function selects the bundle's ordered
`feature_names`, calls `model.predict` and `model.predict_proba`, and returns:

```text
timestamp, latest_completed_candle_timestamp, prediction,
probabilities {DOWN, SIDEWAYS, UP}, probabilities_sum,
maximum_probability, sideways_threshold
```

The expected names and numeric mapping are from the training source and
sidecar. Numeric model predictions are cast to an integer and mapped through
`DOWN`, `SIDEWAYS`, `UP`; probabilities are zipped with bundle `classes`.
The code does not independently verify probability order against
`model.classes_`. Do not assume correct mapping until the trusted current
bundle and estimator are checked.

Unavailable results instead contain `status: "unavailable"`, `available:
false`, a reason code/message, latest candle timestamp, contiguous count,
required count, and window; there are no probabilities. Successful results
currently have no explicit `status`/`available` field. Exceptions are separate
from both. A service adapter must preserve these distinctions; it must not
fabricate zero probabilities, a direction, or a successful response on errors.

The training label is next close / current close minus one, with default
sideways band 0.0002 (2 bps) and an exact five-minute successor required by
the target generator. The returned threshold comes from current settings; the
inspected training sidecar does not prove the actual threshold used for this
specific saved model. Probabilities are model outputs, not established
calibrated confidence or guaranteed trading performance.

## Existing CLI and runtime

- `python main.py predict` reads `data/raw/nifty_5min.csv`, cleans it, invokes
  `predict_latest`, writes `data/predictions/latest_prediction.json`, and
  prints JSON. It was **not run**. It is not a pure read-only request handler
  and overwrites that prediction output.
- `main.py` imports many collection/training modules at startup. Importing
  `predict_latest` itself imports `config.settings`, which calls `load_dotenv`
  and reads environment-backed settings at import time. The CLI additionally
  initializes project logging. Do not invoke either route in a credential-free
  service until an approved isolation or refactoring design has been verified.
  The existing collector uses a lazy SDK import; this assessment did not
  import or execute the SDK.
- The README specifies Python 3.11+. The requirements specify lower bounds for
  pandas, NumPy, LightGBM, scikit-learn, joblib, python-dotenv, SmartAPI,
  requests and related tooling, without an exact lock. FastAPI/Flask/Uvicorn
  are not listed and no existing Python HTTP prediction endpoint was found.
  The selected editor interpreter and installed package versions were not
  inspected or certified. Any new server dependency and reproducible runtime
  must be separately approved.

## Recommended integration architecture

```text
Approved, point-in-time candle source
    -> validated completed OHLCV + provenance
    -> private Python inference service (existing V1 pipeline)
    -> .NET 8 typed async client and explicit prediction status
    -> Angular dashboard
    -> SQL Server history, only under an approved persistence policy
```

1. Establish a restricted Python service with a versioned request/response
   contract and an authenticated private boundary. Supply candles through an
   approved source; do not make broker calls from the dashboard or assume that
   historical CSV timestamps are live availability evidence. Use the existing
   cleaner and feature logic without duplicating or weakening them.
2. Resolve dotenv/environment and logging side effects before starting the
   service, without changing V1 semantics. Use a sanitized runtime and vetted
   dependencies, and test that secrets, broker access and unintended file
   writes are excluded. Any refactor or isolation mechanism requires separate
   authorization and synthetic equivalence tests. Do not shell out to
   `main.py predict` per request.
3. Return explicit `available`, `unavailable`, or error states with reason,
   candle time, prediction time, named probabilities, direction, model/schema
   identity and input provenance. Treat this as a **proposed** contract; the
   current Python function does not yet emit all of it. Add no price from a
   separate, later quote: if the UI needs a price, use the validated input's
   same-candle close and label it as such.
4. Add a bounded-timeout async .NET HTTP client behind a separate abstraction;
   validate response types, finite probability bounds/sum, expected class
   labels, timestamp freshness and correlation with the input. Surface
   unavailable/error states and never fall back silently to mock or stale
   data. Keep existing explicitly labelled mock endpoints and save behavior
   unchanged unless separately approved.
5. The present `IPredictionSource.Create()` is synchronous, returns a
   success-shaped `Prediction`, and the mock-saving service explicitly uses
   `MockPredictionSource`. `PredictionResponse` requires an ID and price;
   Python returns neither. The current SQL entity also lacks status, failure
   reason, model/schema hashes and provenance. A production-quality async
   integration and durable provenance need a separately approved contract,
   code changes, and potentially a database schema change. Do not store
   unavailable responses as successful predictions.
6. Limit payload sizes, verify timestamp/index and OHLCV quality, authenticate
   and authorize both application boundaries, protect logs, and use explicit
   timeouts and safe error handling. Establish model/version pinning and
   controlled rollout; no trading or order path is implied.

## Evidence and validation limits

The feature count, uniqueness, and report list order were checked using
isolated standard-library Python against the JSON sidecar. Model and schema
hashes were calculated read-only. A non-deserializing pickle-opcode probe was
incomplete; no model load, model prediction, dataset generation, service test or integration test
was performed. Existing offline tests are not evidence of live candle
availability, model correctness, SQL Server connectivity, or service readiness.
