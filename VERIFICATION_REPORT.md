# NIFTY 50 LightGBM Project Verification

**Verification date:** 2026-12-07

## Status summary

| Area | Status | Result |
|---|---|---|
| Project structure and imports | PASS | Requested package modules and CLI are present; project compiles and CLI starts. |
| Dependencies | PASS | Python 3.12.10; declared dependencies installed; `pip check` reports no broken requirements. |
| Unit tests | PASS | 32 targeted SmartAPI/derivatives tests passed, including mocked market-hours, diagnostics/redaction, batch limits, complete-chain rejection, OI gaps, and CLI exit-code checks. Full suite not rerun because it contains model-training coverage; the previous full-suite result was 46 passed. |
| Data pipeline | PASS | 36,769 real live candles covering 2024-12-09 through 2026-12-04 were merged, validated and saved. 281 expected intervals were missing and were not fabricated. |
| Processed ML dataset | PASS | 36,769 real raw candles produced 12,055 usable samples and 75 features. |
| LightGBM training | PASS | Real production data trained on 8,437 samples; 1,806 validation and 1,808 untouched test samples. |
| Controlled experiments | PASS | Twelve validation comparisons, four expanding walk-forward folds for the baseline and two shortlisted candidates, target-threshold studies, and calibration checks completed. No candidate qualified; original model and test partition preserved. |
| Prediction | PASS | Feature schema/order, class mapping, probabilities, incomplete candles, and stale-data rejection tested. |
| Backtesting | PASS | Next-bar execution timing, fees, returns, and drawdown calculation tested. |
| SmartAPI SDK surface | PASS | `smartapi-python` 1.5.5 methods/routes and official endpoint payloads checked. Market quote limit documented as 50 symbols/request and one request/second. |
| Live Angel One authentication/data | PASS | TOTP validated locally; authentication, current-master lookup, NSE NIFTY 50 resolution, historical request, merge/backup, candle validation, and raw CSV save succeeded. No order APIs were called. |
| Derivatives collection | PASS | Read-only retrieval returned 307 NIFTY futures bars, 307 matching OI rows, and all 268 contracts in one current options expiry. The new prospective scheduler is covered by offline tests; it was not started for this verification. |
| Derivatives-enhanced model | BLOCKED | No futures or options rows overlap the purged training/validation period; no model was trained and the untouched test partition was not evaluated. |

## 1. Project structure and inspection

- The expected `config`, `data`, `models`, `logs`, `src`, and `tests` modules are present.
- Python modules compile, imports used by tests resolve, and `python main.py --help` succeeds.
- No TODO/FIXME/NotImplemented markers were found. The `pass` statements are empty custom exception class bodies.
- `.env` exists and is Git-ignored. Required credential keys are populated locally; the TOTP seed passed local format/generation validation without being displayed. `.env.example` has blank credential fields.
- The repository was not a Git repository, so tracked/untracked status could not be inspected with Git.

## 2. Dependency validation

- **Python:** 3.12.10 (project requires 3.11 or newer).
- **LightGBM:** 4.7.0; import and classifier training passed.
- **SmartAPI:** `smartapi-python` 1.5.5; `from SmartApi import SmartConnect` passed.
- Pandas, NumPy, scikit-learn, Joblib, PyOTP, python-dotenv, Matplotlib, Requests, and `websocket-client` imports passed.
- `python -m pip check`: no broken requirements.
- Added `websocket-client` to `requirements.txt`; without it, the installed SDK's top-level import failed.

## 3. Unit tests

Command:

```powershell
python -m unittest discover -s tests -v
```

The prior full-suite run passed **46 tests** before the latest collection-safety
changes. For the current update, **32 targeted AngelClient and derivatives
tests passed**. The full suite was not rerun because it contains a model-training
smoke test.

Coverage includes fake-SDK login/TOTP generation and logout, invalid TOTP rejection,
bounded/non-overlapping request windows and payload fields, timestamp parsing and
Asia/Kolkata conversion, instrument-master filtering, duplicate/out-of-order and
missing/invalid OHLCV rejection, missing-session reporting, indicators, BOS/CHoCH
and liquidity sweeps, zero-volume features, next-candle labels, stale prediction
rejection, backtest timing/costs, throttle/retry behavior, duplicate conflicts,
CSV merge/backup, resume window detection, and live-data window parsing.
It also checks numeric target mapping, missing/overnight next-candle targets,
future-candle causality, target exclusion and volume/VWAP feature exclusion.
It also checks chronological splitting/purging, numeric class mapping, model
serialization/loading and numeric probability mapping. Derivatives tests cover
current-master CE/PE token and strike resolution, exact futures timestamp
alignment, futures/options feature causality, option-chain completeness,
stale/future snapshot rejection, conservative availability when exchange feed
time follows a request-return time, idempotent migration of saved snapshot
availability timestamps with backup, and purged development-only dataset reads.
The prospective scheduler tests cover interval boundaries, market hours,
weekends/holidays, independent source failures, and retry/throttle behavior.
The one-shot CLI-handler tests use fixed IST timestamps and mocks: an
out-of-hours Saturday skips before `AngelClient` or the collector is
constructed; an in-hours weekday enters the mocked `AngelClient` context,
calls `collect_once()` once, and never starts `run_forever()`.

## 4. Data pipeline

**PASS — isolated synthetic fixtures only.** No synthetic rows were saved as market
data or used as production training data.

- Candle parser converted UTC timestamps to Asia/Kolkata and rejected malformed
  row lengths.
- Cleaner rejected duplicate and out-of-order timestamps, missing OHLCV fields or
  values, and invalid OHLC relationships.
- Coverage diagnostics reported missing five-minute bars and absent weekdays.
- The 281 missing intervals were audited by observed trading day:
  2025-10-21 and 2026-11-08 contain the largest observed-session gaps.
  Missing weekdays that were not listed in `NSE_HOLIDAYS` remain separately
  flagged rather than being assumed to be holidays or fabricated.
- EMA, RSI, MACD, ATR, ADX and other feature columns were calculated; RSI edge
  behavior for flat prices is neutral.
- BOS/CHoCH and high/low liquidity-sweep features use prior rolling levels and
  current-bar data only.
- An all-zero index-volume fixture retained raw zero volume and still produced
  usable features without inventing volume.
- Feature causality test changed a future candle and confirmed earlier features
  did not change.

## 4A. Feature engineering and target preparation

**PASS — real production data only; no model training.**

- Loaded and revalidated `data/raw/nifty_5min.csv` without replacing or modifying
  the raw file.
- Built contiguous exact-five-minute feature blocks. Overnight and missing
  intervals reset indicator and rolling-state calculations.
- Added EMA 5/9/20/50, RSI 7/14, MACD/signal/histogram, ATR 14, ADX 14,
  Bollinger Bands, ROC windows, candle geometry, price patterns and market
  structure features.
- Excluded volume and VWAP features because Angel One returned zero volume for
  every source candle.
- Aligned numeric targets to the next exact five-minute candle:
  `0=DOWN`, `1=SIDEWAYS`, `2=UP`.
- Sideways threshold remains `0.0002` (2 basis points).
- No target was created for missing, overnight or otherwise non-five-minute
  next-candle transitions.
- Saved 12,055 usable rows and 75 features to
  `data/processed/nifty_ml_dataset.csv`.
- Class distribution: DOWN 3,971 (32.9407%), SIDEWAYS 4,106 (34.0606%),
  UP 3,978 (32.9988%).
- First usable timestamp: 2024-12-09 13:20 IST.
- Last usable timestamp: 2026-12-04 15:05 IST.
- Wrote `reports/nifty_ml_dataset_quality.json` and feature definitions in
  `FEATURE_DOCUMENTATION.md`.

## 5A. Real LightGBM training

**PASS — real production dataset; no test-set tuning.**

- Dataset: `data/processed/nifty_ml_dataset.csv`
- Samples: 12,055; features: 75
- Training: 8,437 rows
  - 2024-12-09 13:20 through 2026-04-22 14:15 IST
  - DOWN 2,766; SIDEWAYS 2,910; UP 2,761
- Validation: 1,806 rows
  - 2026-04-22 14:30 through 2026-08-06 13:25 IST
  - DOWN 630; SIDEWAYS 568; UP 608
- Untouched test: 1,808 rows
  - 2026-08-06 13:40 through 2026-12-04 15:05 IST
  - DOWN 574; SIDEWAYS 626; UP 608
- Four samples were purged adjacent to partition boundaries.
- Selected configuration: 31 leaves, depth unconstrained, 30 minimum child
  samples, L2 regularization 2.0.
- Selected validation log loss: 1.0881807876
- Selected best iteration: 46

Validation metrics:

- Accuracy: 0.3676633444
- Balanced accuracy: 0.3676001428
- Macro F1: 0.3661061134
- Weighted F1: 0.3659196723
- Multiclass log loss: 1.0881807876
- DOWN precision/recall/F1: 0.3567663 / 0.3222222 / 0.3386155
- SIDEWAYS precision/recall/F1: 0.3814229 / 0.3397887 / 0.3594041
- UP precision/recall/F1: 0.3666211 / 0.4407895 / 0.4002987

Untouched test metrics:

- Accuracy: 0.3899336283
- Balanced accuracy: 0.3871737001
- Macro F1: 0.3858936581
- Weighted F1: 0.3883074243
- Multiclass log loss: 1.0785553816
- DOWN precision/recall/F1: 0.3191489 / 0.2874564 / 0.3024748
- SIDEWAYS precision/recall/F1: 0.4656250 / 0.4760383 / 0.4707741
- UP precision/recall/F1: 0.3717358 / 0.3980263 / 0.3844321

Test confusion matrix (`rows=actual`, `columns=predicted`):

```text
          DOWN  SIDEWAYS  UP
DOWN       165       182  227
SIDEWAYS   146       298  182
UP         206       160  242
```

Test baselines:

- Majority baseline (SIDEWAYS): accuracy 0.3462389381,
  balanced accuracy 0.3333333333, macro F1 0.1714598740.
- Previous-candle direction baseline: accuracy 0.3335176991,
  balanced accuracy 0.3326689095, macro F1 0.3324272524.
- The LightGBM test accuracy 0.3899336283 exceeded both baselines
  0.3462389381 and 0.3335176991 on this data, but this is not evidence of
  future trading profitability.

Top gain features:

1. `atr_pct`
2. `atr_14`
3. `minute_of_day`
4. `previous_candle_return`
5. `lower_wick`
6. `rolling_range_36`
7. `return_3`
8. `upper_wick`
9. `candle_range_pct`
10. `bollinger_width`
11. `distance_to_low_12`
12. `adx_14`
13. `candle_range`
14. `return_6`
15. `macd_histogram`
16. `rolling_range_12`
17. `close_to_ema_5`
18. `candle_body`
19. `roc_24`
20. `distance_to_low_36`

Saved model and artifacts:

- `models/nifty_lightgbm.joblib`
- `models/nifty_feature_schema.json`
- `models/nifty_training_config.json`
- `models/nifty_feature_importance.csv`
- `models/nifty_feature_importance.json`
- `models/nifty_test_confusion_matrix.csv`
- `reports/nifty_training_report.json`

The existing model was backed up before replacement. Feature importance reflects
gain/split usage in this fitted model and does not establish causation.
The final bundle was reloaded successfully with 75 feature names and classes
`[0,1,2]`. An artifact-only processed-row check produced a valid probability
sum of 1.0 and a maximum probability of 0.3814840970. This is a probability
sanity check, not a live-market prediction or profitability claim.

## 5B. Read-only model diagnostic analysis

**PASS — frozen test set and saved model only; no tuning or recalibration.**

- Diagnostic test period: 2026-08-06 13:40 through 2026-12-04 15:05 IST,
  1,808 rows.
- DOWN: precision 0.319149, recall 0.287456, F1 0.302475, support 574.
- SIDEWAYS: precision 0.465625, recall 0.476038, F1 0.470774, support 626.
- UP: precision 0.371736, recall 0.398026, F1 0.384432, support 608.
- Predicted distribution: DOWN 517, SIDEWAYS 640, UP 651.
- DOWN was missed most often: 182 actual DOWN predicted SIDEWAYS and 227 predicted UP.
- UP was also commonly confused with DOWN: 206 actual UP predicted DOWN.
- Multiclass Brier score: 0.6528922.
- Mean confidence: 0.409052; median: 0.396693.
- Confidence bucket accuracy:
  33.75% for 0.33-0.40, 42.58% for 0.40-0.50,
  56.91% for 0.50-0.60, 100.00% for only 3 rows at 0.60-0.70.
- Monthly accuracy declined from 49.00% in 2026-08 to 29.55% in 2026-12
  (August 400 rows, September 462, October 440, November 418, December 88).
- The test period starts at 13:40 IST, so morning and midday session comparison
  is not meaningful for this partition.
- Five features have exactly zero gain/split: bearish_choch, bullish_choch,
  higher_low, is_bearish and is_bullish.
- Feature gain is concentrated in technical indicators (12,543.55),
  price action (7,607.56), market structure (6,132.01), and other features
  (1,546.20).
- Forty feature pairs have absolute correlation >= 0.90. Exact redundant pairs
  include return_3/roc_3, return_6/roc_6, return_12/roc_12,
  distance-to-support/distance-to-low equivalents, and EMA/Bollinger overlaps.
- Diagnostic 2-bps threshold sensitivity is consistent with the existing
  target: DOWN 33.00%, SIDEWAYS 34.07%, UP 32.93%. 1-bps creates 17.89%
  SIDEWAYS, 5-bps creates 68.30%, and 10-bps creates 90.71%.
- No calibration was performed. Calibration and threshold experiments should use
  validation data only, not the frozen test partition.

Diagnostic artifacts:

- `reports/nifty_model_diagnostics.json`
- `reports/NIFTY_MODEL_DIAGNOSTIC_REPORT.md`

## 5C. Controlled validation experiments

**PASS — experiment artifacts written in isolation; production model/data unchanged.**

- Validated exact 75-feature order, no missing/non-finite features, unique ordered
  timestamps, class encoding, and Asia/Kolkata timestamps. Rebuilt 2-bps labels
  from the raw real-candle close series; all 12,055 labels exactly matched.
- Original partitions: 8,437 train, 1,806 validation, and 1,808 test, with four
  boundary samples purged. The untouched test labels were not read for selection.
- Feature sets compared: original 75, training-only correlation-reduced 44, and
  top 30 by training-only gain. Thirty-one pairs met the train-only absolute
  correlation threshold of 0.95. Five features had zero gain and split:
  `bearish_choch`, `bullish_choch`, `higher_low`, `is_bearish`, and `is_bullish`.
- Validation baseline model: accuracy **0.367663**, balanced accuracy **0.367600**,
  macro F1 **0.366106**, log loss **1.088181**. Correlation reduction reached
  macro F1 **0.367323** but worsened log loss to **1.090009**. Top-30 features
  scored macro F1 **0.364616**.
- Best 2-bps validation macro F1 was hyperparameter candidate 5: **0.370830**
  (accuracy **0.372093**, balanced accuracy **0.371987**, log loss **1.090687**).
  Its macro-F1 gain over baseline was **0.004724**, below the predeclared +0.01
  requirement. DOWN-weighting improved DOWN recall from **0.3222** to **0.5635**,
  but reduced SIDEWAYS and UP recall; macro F1 rose only **0.003121**.
- Validation baselines: majority-class accuracy/macro-F1 **0.314507 / 0.159506**;
  previous-candle direction **0.323367 / 0.322609**.
- Walk-forward baseline macro F1 mean/std/worst fold:
  **0.366483 / 0.022243 / 0.334636**. Shortlisted hyperparameter candidate 5:
  **0.371690 / 0.023454 / 0.331632**. The candidate improved mean by **0.005208**
  but had a worse worst fold; it still failed the validation requirement.
- Target distributions (DOWN / SIDEWAYS / UP): 2 bps **32.94 / 34.06 / 33.00%**;
  3 bps **25.83 / 48.00 / 26.17%**; 5 bps **15.62 / 68.35 / 16.03%**.
  The 5-bps model's accuracy was **0.560908**, but balanced accuracy was only
  **0.388804**; different thresholds define different labels and are not directly
  comparable.
- Calibration used 1,204 chronological calibration rows and a later 602-row
  validation holdout. Uncalibrated/sigmoid/isotonic log loss was
  **1.088404 / 1.088407 / 1.094102**; multiclass Brier was
  **0.659843 / 0.659861 / 0.664233**. Neither calibration method improved results.
- Candidate freeze: **retain existing production model**. No candidate met the
  predeclared validation and walk-forward criteria. The previous published test
  metrics are referenced only; no new model was evaluated on test. Existing
  baseline test accuracy was **0.389934** versus majority **0.346239** and
  previous-candle **0.333518**; previously reported test multiclass Brier was
  **0.652892**.
- SHA-256 hashes for the production dataset, raw candles, and model match their
  pre-experiment values. No Angel One requests or orders were made.

Detailed report: `reports/NIFTY_CONTROLLED_EXPERIMENTS_20261207.md`  
Machine-readable run: `experiments/20261207-125412/experiment_report.json`

## 5. LightGBM training smoke test

**PASS — synthetic data in a temporary directory; production model path untouched.**

- Generated 1,800 temporary OHLCV rows, including three next-close label classes
  and zero volume.
- Feature generation and all three labels succeeded.
- Chronological split rows: train **1,224**, validation **261**, test **263**;
  one boundary sample is purged at each split to avoid crossing next-candle labels.
- Validation-based multiclass-log-loss early stopping ran; best iteration was **1**
  for this smoke dataset.
- Model saved and loaded from a temporary path, then produced a prediction with
  probabilities summing to 1.
- Verified encoding is exactly **0 = DOWN, 1 = SIDEWAYS, 2 = UP**.
- Synthetic performance metrics are only a pipeline check and are not evidence of
  trading performance.

## 6. Prediction

**PASS.** Feature order is checked against the saved model schema; a missing
expected feature raises an error. Class-to-probability mapping was checked.
Predictions reject future-dated, incomplete five-minute bars and candles older
than `MAX_PREDICTION_AGE_MINUTES` (default 15).

## 7. Backtesting

**PASS for the tested paper-simulation behavior.** A signal based on a completed
candle is shifted to the following candle and applied to that candle's
open-to-close return. Position-change transaction costs are deducted, and the
maximum-drawdown calculation was checked against the equity curve.

This remains a simplified bar-level simulation; it does not model slippage,
spread, order fills, market impact, or broker charges beyond the configured fee.

## 8. Angel One SmartAPI integration

**PASS — read-only live retrieval completed on 2026-12-07.**

- Validated the configured TOTP seed locally without printing it.
- Angel One authentication succeeded.
- Downloaded the current instrument master and resolved the NIFTY 50 record as
  symbol `Nifty 50`, exchange `NSE`, instrument type `AMXIDX`. The token came
  from the downloaded master and is not hardcoded.
- First requested a two-session range and later requested
  `FIVE_MINUTE` candles for 2024-12-09 through 2026-12-04.
- Completed **104 of 104 bounded API requests** with **0 failed requests**.
- Saved **36,769 real candles** from 2024-12-09 through 2026-12-04,
  across **494 trading dates**.
- Final candle coverage starts at 2024-12-09 09:15 IST and ends at
  2026-12-04 15:25 IST.
- Merged the downloaded candles with the existing raw CSV and created backup
  `data/raw/nifty_5min.csv.backup-20261207-002844`.
- Saved the validated consolidated result to `data/raw/nifty_5min.csv`.
- Wrote [nifty_historical_quality.json](reports/nifty_historical_quality.json).
- Validated timestamp timezone (`Asia/Kolkata`), timestamp order/uniqueness,
  OHLC relationships, and missing OHLCV values. No duplicate timestamps,
  invalid OHLC rows, or missing OHLCV values were found.
- Coverage diagnostics reported **281 missing expected five-minute intervals**;
  no candles were created to fill them. Volume was zero on all 36,769 index candles
  and retained as returned by the API.
- Re-read the saved CSV and repeated data validation successfully. No
  order-placement, modification, or cancellation API was invoked. No JWT,
  refresh token, API key, PIN, or TOTP value was printed.

Offline checks passed for the installed SDK import and signatures:
`generateSession(clientCode, password, totp)`,
`getCandleData(historicDataParams)`, and
`terminateSession(clientCode)`. The implemented historical request fields
(`exchange`, `symboltoken`, `interval`, `fromdate`, `todate`) match the official
SDK README example:
[Angel One SmartAPI Python SDK](https://github.com/angel-one/smartapi-python).
The app enforces at least one second between requests and at most seven calendar
days per history window. Those are conservative client-side controls, not a
claim about current broker/account limits; confirm current limits with Angel One.

SDK error logging is disabled before client construction to avoid logging
authentication request details. The project's own logs do not include
credential values.

## 9. Bugs found and addressed

- Added the missing `websocket-client` runtime dependency required by the
  installed SDK import.
- Fixed a remaining `encoder` reference in training and added validation-based
  LightGBM early stopping plus explicit class ordering.
- Fixed a synthetic test fixture that aligned RangeIndex Series to timestamp
  indices, creating NaN candles and making earlier tests ineffective.
- Added BOS, CHoCH, and liquidity-sweep features that were absent.
- Handled zero index volume in derived features without changing source volume.
- Added rejection of incomplete/stale prediction candles.
- Changed backtest execution from same-close assumptions to next-bar
  open-to-close returns.
- Added bounded seven-day history windows, a one-second minimum request spacing,
  malformed-candle row rejection, and explicit TOTP seed validation.
- Added window resume detection, conflict-safe duplicate removal, backup and
  atomic CSV replacement, progress reporting, API/quality counters, and JSON
  quality-report generation.
- Fixed a live range-helper bug that retained a `(frame, duplicate_count)`
  tuple instead of unpacking the DataFrame.

## 10. Files modified

- `.env.example`
- `README.md`
- `requirements.txt`
- `config/settings.py`
- `src/angel/angel_client.py`
- `src/angel/historical_data.py`
- `src/features/market_structure.py`
- `src/features/technical_indicators.py`
- `src/features/volume_features.py`
- `src/training/train.py`
- `src/training/evaluate.py`
- `src/training/model_manager.py`
- `src/diagnostics/model_diagnostics.py`
- `src/diagnostics/__init__.py`
- `src/prediction/predict.py`
- `src/backtesting/backtest.py`
- `tests/test_pipeline.py`
- `src/preprocessing/data_cleaner.py`
- `src/angel/historical_data.py`
- `VERIFICATION_REPORT.md`
- `src/preprocessing/dataset_builder.py`
- `src/features/feature_documentation.py`
- `FEATURE_DOCUMENTATION.md`
- `data/processed/nifty_ml_dataset.csv`
- `reports/nifty_ml_dataset_quality.json`
- `data/raw/nifty_5min.csv` (36,769 validated live candles)
- `data/raw/nifty_5min.csv.backup-20261207-002844`
- `reports/nifty_historical_quality.json`
- `models/nifty_lightgbm.joblib`
- `models/nifty_feature_schema.json`
- `models/nifty_training_config.json`
- `models/nifty_feature_importance.csv`
- `models/nifty_feature_importance.json`
- `models/nifty_test_confusion_matrix.csv`
- `reports/nifty_training_report.json`
- `reports/nifty_model_diagnostics.json`
- `reports/NIFTY_MODEL_DIAGNOSTIC_REPORT.md`

The local `.env` was not modified or printed.

## 11. Remaining limitations

- The frozen test period shows declining monthly accuracy and low overall
  confidence; it does not establish an improvement or profitability.
- Probability calibration was analyzed but not applied.
- Session-period diagnostics are incomplete for morning/midday periods because
  the test partition begins at 13:40 IST.
- Verify current Angel One request limits and account permissions before a large
  history download.
- The retrieved range contains 281 missing five-minute intervals; they remain
  absent. Use a longer, quality-reviewed history for any future model training.
- The available validated range downloaded successfully is
  2024-12-09 through 2026-12-04. Account/API availability and broker restrictions
  should be observed during future incremental runs.
- Add an exchange holiday calendar for more definitive missing-session checks.
- The market-structure event rules are rolling-level heuristics, not an
  exchange-certified swing-structure definition.
- No live trading, broker fill simulation, or performance validation was done.

## 12. Commands

```powershell
python -m pip install -r requirements.txt
python -m unittest discover -s tests -v
python main.py fetch --start YYYY-MM-DD --end YYYY-MM-DD --refresh-master
python main.py train
python main.py predict
python main.py backtest
python main.py experiments
python main.py fetch-futures --start YYYY-MM-DD --end YYYY-MM-DD
python main.py snapshot-options
python main.py derivatives-audit
```

## 13. Futures/options feasibility and verification

The current `smartapi-python` 1.5.5 SDK and official SmartAPI documentation
were inspected. Historical candles (`getCandleData`) and historical OI
(`getOIData`) accept one token at a time; historical OI is documented for live
F&O contracts and returns `time`/`oi`. FULL market quotes return per-contract
`opnInterest`, `tradeVolume`, and exchange feed/trade times; the documented
limit is 50 tokens/request and one request/second. The collector also captures
NIFTY spot through a current-master index quote. No `optionChain` method is
present in the SDK. Current Greek/OI-buildup feeds do not establish a
timestamped historical per-strike OI chain; the SDK OI-buildup route also
differs from the official gainers/losers documentation route.

Read-only live collection on 2026-12-07 succeeded:

- NIFTY29DEC26FUT, 2026-12-01 through 2026-12-04: 307 OHLCV rows and 307 OI
  rows, exact timestamps, no duplicates, invalid OHLC, missing OHLCV/OI, zero
  volume, or missing intraday intervals between records. Three records had
  15:35 IST timestamps, outside regular session; they are retained for audit
  but do not align to index candles.
- NIFTY options expiry 2026-12-08: 268/268 CE/PE contracts captured with six
  FULL requests. No missing OI/strike or stale feed values at capture
  completion. Thirty-two feed times were later than their per-request return
  timestamps; both times are preserved and availability is recorded at
  completed capture.
- This archived snapshot predates collection of the underlying spot timestamp
  and prospective OI deltas. The audit reports 1,072 missing required values
  (four legacy fields per option) and 268 missing underlying timestamps; those
  values remain blank. No missing historical values were inferred.
- All 307 futures bars were retrieved on Dec 7, after their Dec 1–4 candle
  times, so all are stale for prospective alignment and excluded. Options were
  fresh at their original capture time, but the one snapshot is not historical
  coverage.

The processed development split contains 8,437 training and 1,806 validation
samples after purging (10,243 total) and ends 2026-08-06 13:25 IST. The
December futures history is later than that development window, and the
options snapshot was taken after the production dataset ended. Thus derivative
coverage in training/validation is zero; no candidate dataset or model was
created, no performance claim was made, and no test labels/processed features
were read or evaluated.

Machine-readable outputs:

- `reports/nifty_derivatives_data_quality.json`
- `experiments/derivatives/20261207-135908/experiment_report.json`
- `reports/NIFTY_DERIVATIVES_DATA_SOURCE_FEASIBILITY.md`
- `reports/NIFTY_DERIVATIVES_EXPERIMENTS.md`

The refreshed audit found 0 duplicate futures keys, 0 duplicate option
snapshot/token keys, 0 missing futures intraday intervals within sessions,
0 stale option records at their capture, and 0 aligned development samples for
futures, options, or their combination. Three futures rows fall outside the
regular 09:15–15:30 session. The options data contain one snapshot only, so
inter-snapshot interval coverage cannot be assessed. `processed_test_rows_loaded`
is 0; `test_labels_or_processed_features_read`, `test_partition_evaluated`,
and `raw_candles_loaded_after_development_cutoff` are all false. The candidate
coverage gate failed; no experimental datasets or models were produced.

The scheduler is available as `python main.py collect-derivatives` with a
five-minute cadence and ten-second post-boundary delay by default. Offline
tests, compilation, `python main.py --help`, and
`python main.py collect-derivatives --help` passed. No live collection was
started during this verification.

Production hashes before and after the coverage audit are identical:

- Production processed dataset:
  `7e61143cc3c569c5828e52b8f27db5e710947641f97d4b9652dd9d586761afb4`
- Raw NIFTY candles:
  `599578bc396c24254be92d0de2d294c125fe55616001860233ea08be94cada79`
- Production model:
  `93b02124e8b7560cbe3474919dd208bcae243b00a8e5e4f914525463829d9170`
- Feature schema:
  `d72300c84299789e795ccbebb5a846e4d612d4ae05b018513e8eb5213ce8c46`
- Training report:
  `550e23b32cd2d4cdbfbd0c2970864783fff68b4ebd6e7c0247ffb0ecd0f08198`

## 14. Prospective collector safety review

**Code-path review and offline regression tests only. No broker connection,
collection cycle, dataset read, or model operation was started.**

- `python main.py collect-derivatives` routes to
  `DerivativesCollectionScheduler`, which calls only the futures collector and
  options snapshot collector. The options collector also requests one current
  NIFTY index quote to provide an underlying price; it does not collect index
  candles or write the production index files.
- The public SmartAPI facade exposes only `getCandleData`, `getOIData`, and
  `getMarketData`; the request wrapper accepts only methods bound to that
  facade. Order methods are not exposed, and direct raw-SDK calls are rejected
  by the wrapper.
- The documented FULL quote limit is 50 symbols/request and one
  request/second. Option contracts are sent in batches of at most 50; the
  shared client enforces at least one second between requests, bounded retries
  (three by default, hard maximum five), and exponential backoff. Failures are
  logged by exception type and returned separately per source; mixed success
  is marked `partial`, all-source failure is `failed`, and a later scheduler
  cycle can recover.
- Futures market `timestamp` remains the candle start; its
  `data_available_at` is the recorded retrieval time, and migration now also
  enforces that availability is not before candle completion.
- Option `source_timestamp`, optional `source_trade_timestamp`, per-request
  `retrieved_at`, underlying source/retrieval timestamps, and
  `capture_completed_at` remain distinct. `data_available_at` is enforced at
  or after the latest known timestamp for the complete snapshot. Legacy rows
  with earlier availability metadata are advanced conservatively and backed
  up; malformed non-empty timestamp fields fail rather than being inferred.
  Future trade timestamps are rejected.
- Duplicate incoming keys and conflicting persisted rows are rejected;
  identical market records are deduplicated. Incomplete option chains and
  missing required quote fields are rejected as a whole. API errors are
  retried with bounded backoff and reported if retries are exhausted.
- Derivative outputs are confined to the two futures CSVs, options snapshot
  CSV, instrument-master metadata cache, quality JSON and application log.
  The collector does not write `data/processed/nifty_ml_dataset.csv`,
  `data/raw/nifty_5min.csv`, or any model/schema/training-report artifact.
- Actual derivative CSV schemas and output paths are documented in
  [NIFTY_DERIVATIVES_DATA_SOURCE_FEASIBILITY.md](reports/NIFTY_DERIVATIVES_DATA_SOURCE_FEASIBILITY.md).

Focused verification:

```powershell
python -m unittest tests.test_pipeline.AngelClientTests tests.test_pipeline.DerivativesFeatureTests -v
python -m compileall -q config src main.py tests/test_pipeline.py
python main.py collect-derivatives --help
```

**Result:** 25 targeted tests passed and compilation succeeded. The two
additional tests cover the pre-authentication market-hours guard: outside
market hours no client or collector is constructed; during market hours the
mocked command calls one collection cycle and not the continuous scheduler.
The command itself and CLI help were not executed for this update. Tests cover
rate-limit retry, the read-only method allowlist, stale/future
timestamps (including future trade time), conservative availability migration,
duplicate and missing quote data, source-specific API failure, and subsequent
cycle recovery. Pylance reported no diagnostics in `main.py` or
`derivatives_scheduler.py`. No live collection or broker request was made.
Production model/data paths and the untouched test partition were not read or
modified.

The in-hours preflight is followed by the scheduler's existing second
market-hours check. There remains a narrow boundary race: the market may close
after preflight but before authentication; in that case authentication can
occur, while the scheduler's second check still skips collection.

## 14. Options failure diagnostics and CLI exit codes

The 2026-12-07 14:24 IST one-shot run authenticated, saved 61 futures candles
and 61 OI rows, then reported `DerivativesDataError` for options. The retained
application log contains only the exception type and the quality JSON recorded
only `options_status: failed`; neither retained the message, traceback, or
internal stage. The last observed log event inside the options path is the
NIFTY index instrument lookup used by the underlying quote. The exact failing
stage cannot be determined retrospectively; possible subsequent stages include
underlying quote validation, option quote batches, snapshot validation, and
persistence.

`source_quality_audit` is now explicitly labeled as a point-in-time snapshot.
The 307 futures rows describe the prior audit; the subsequent collection added
61 rows, bringing the CSV to 368. `last_scheduled_collection` records the
current cycle separately. Existing audit timestamps remain unknown when they
were not recorded.

The options CSV still contains the last successful 268-row snapshot from
13:18 IST; the audit marked its underlying timestamps invalid and found zero
usable aligned options samples. It is retained as historical data, not treated
as a fresh usable options snapshot. The cached 2026-12-08 instrument master has
268 contracts (134 CE/134 PE), with no missing strike/type pairs or duplicates.

Options failures now carry a stage from storage validation through persistence,
plus a credential-redacted message in the quality report and a redacted
exception traceback in `application.log`. The earlier run's original exception
details cannot be recovered, so its report explicitly marks them unavailable.
One-shot CLI exit codes are **0** for completed/skipped, **2** for partial, and
**1** for failed.

**Offline verification:** 32 targeted AngelClient/derivatives tests passed,
including secret/header redaction, audit/current-cycle separation, 50-token
batch limits, incomplete-chain rejection before persistence, missing-OI partial
status, and exit-code mapping. Compilation, JSON validation, and both CLI help
commands passed. No broker requests, collection, scheduler, training, or
test-partition access occurred during this diagnostic change.

## 17. Options stale-timestamp failure review

The 2026-12-07 14:47 IST run reached `validate_snapshot_timestamps` after the
options completeness check. The cached 2026-12-08 master contains 268 contracts
(134 CE and 134 PE); the collector only reaches timestamp validation after
receiving all expected contracts. The recorded 95 is therefore a count of
contract rows, not a count of individual timestamps.

The pre-fix validator marked a row stale when **any** of its option feed time,
option trade time, or repeated underlying feed time was older than the
configured limit at capture completion. The source default and current
resolved setting are five minutes, but that failed cycle did not record its
effective threshold. The same underlying time
was applied to all 268 rows, so an underlying timestamp stale at capture would
have marked all 268 rows; it cannot account for the reported 95. The available
log and report did not retain the rejected quote payloads or per-field ages, so
the CE/PE split, stale feed-versus-trade counts, and exact ages for those 95
cannot be reconstructed. The prior quality JSON records that evidence gap
instead of inventing a breakdown.

The proven code defect was treating `exchTradeTime` (last-trade time) as quote
freshness. A quiet contract can have an old last trade while its exchange-feed
quote is fresh. Freshness now gates on the option and underlying
`exchFeedTime` values at conservative snapshot completion. Trade time is kept
separate, its age and missing count are reported, and a future trade timestamp
still invalidates the snapshot. Missing/invalid feed times, stale feed times,
future market timestamps, invalid capture ordering, and stale underlying quotes
remain rejection conditions. `data_available_at` remains the completed capture
time; it is not substituted for any market timestamp.

Timezone-aware values are converted to UTC for age comparisons. Naive
Angel One-style timestamps are interpreted as Asia/Kolkata before conversion;
no submitted option response was saved, so the exact wire values for the failed
run cannot be independently checked.

The collector now reports total received contracts, CE/PE counts, per-field
timestamp ranges and ages, stale counts by type, retrieval ranges, the
five-minute threshold, and failure reasons in the quality JSON. Rejected
snapshots are still not written. Offline tests cover fresh/stale feed and
underlying timestamps, optional missing trade times, missing feed times,
IST/UTC equivalence, delayed capture, mixed CE/PE staleness, future ordering,
and stale trade times with fresh feeds.

**Verification for this change:** all 40 targeted AngelClient and
DerivativesFeatureTests passed, including eight focused timestamp cases.
Compilation, quality JSON validation, and CLI help passed; Pylance reported no
diagnostics in the modified production Python files. No live broker request,
collection, scheduler, training, `.env` inspection, or test-partition access
occurred. Production model and dataset files were not rewritten.
