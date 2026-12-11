# What LightGBM Learned From Historical NIFTY Data

Read-only interpretation of `models/nifty_lightgbm.joblib`. Nothing was retrained, no model/data/schema file was modified, and `.env` was not read.

**Labels used throughout:** **[M]** = measured/extracted value. **[I]** = my interpretation, which is a hypothesis and not proven.

**Data-access statement.** Importances and thresholds came from the saved booster. Analysis data was read only up to the end of the validation partition (2026-08-06 13:25): the loader stopped before any later chunk. The untouched test partition (2026-08-06 13:40 onward) was not loaded or evaluated. All test metrics quoted below are the numbers already stored in `reports/nifty_training_report.json`; they are **previously reported and NOT independently verified** in this analysis or in the verification below.

**Verification status.** This report was independently checked in [LIGHTGBM_REPORT_VERIFICATION_20261210.md](./LIGHTGBM_REPORT_VERIFICATION_20261210.md), using the saved booster and only training and validation rows. Corrections from that check are applied below. Items the verification could not check are marked **NOT VERIFIED**.

Note: the importance file is `models/nifty_feature_importance.csv` (not `reports/`). Its values match the booster's own gain/split importance exactly (verified for all 75 features).

## 1. Model facts [M]

| Item | Value |
|---|---|
| Bundle | joblib dict: `model` (LGBMClassifier), `feature_names`, `classes` [0,1,2], `format_version` 1 |
| Feature names in bundle vs schema | identical, 75 features |
| Classes | 0 DOWN, 1 SIDEWAYS, 2 UP |
| Configured `n_estimators` | 1000, learning rate 0.03, `class_weight` balanced, `feature_fraction` 0.8, `bagging_fraction` 0.8 |
| Selected | `num_leaves` 31, `max_depth` −1, `min_child_samples` 30, `reg_lambda` 2.0 |
| **Best iteration** | **46** (early stopping on validation log-loss) |
| Trees in the booster | 138 (46 rounds × 3 classes), 1,380 splits per class |
| Split | train 8,437 (2024-12-09 → 2026-04-22), validation 1,806 (→ 2026-08-06; both counts verified), test 1,808 (from the training report; NOT VERIFIED, test not accessed) |
| Sideways rule | next-close return within ±0.0002 (±0.02%) |

Only 46 of 1,000 rounds were kept. At learning rate 0.03 that means validation log-loss stopped improving almost immediately (1.0882, versus about 1.0986 for a uniform guess). **[I]** The data holds very little learnable signal and the model is close to the point where it only fits noise.

**Training window caveat [M]:** every sample in the dataset has `minute_of_day` between 800 and 920, i.e. decision candles from **13:20 to 15:20 IST only** (25 slots, 411 trading days in train+validation, about 25 rows per day; the last validation day, 2026-08-06, holds only 2 rows because the split falls mid-day). Cause: `FeatureBuilder` computes features per contiguous session block, `ema_50` needs 50 bars, so the first valid row of each day is bar 50 = 13:20 (confirmed in `src/features/feature_builder.py` plus the row counts per time slot). The model has never seen a morning candle, and it cannot produce a prediction before 13:20 because the features are NaN.

## 2. All 75 features, with gain and split importance [M]

Gain share is a percentage of total gain (about 27,830); split share is a percentage of 4,140 total splits. Ranked by gain.

| # | Feature | Gain | Gain % | Splits | Split % |
|---|---|---|---|---|---|
| 1 | atr_pct | 3116.54 | 11.20 | 173 | 4.18 |
| 2 | atr_14 | 2473.87 | 8.89 | 156 | 3.77 |
| 3 | minute_of_day | 1177.96 | 4.23 | 202 | 4.88 |
| 4 | previous_candle_return | 1031.74 | 3.71 | 185 | 4.47 |
| 5 | lower_wick | 987.27 | 3.55 | 181 | 4.37 |
| 6 | rolling_range_36 | 944.22 | 3.39 | 135 | 3.26 |
| 7 | return_3 | 901.79 | 3.24 | 162 | 3.91 |
| 8 | upper_wick | 888.64 | 3.19 | 153 | 3.70 |
| 9 | candle_range_pct | 867.72 | 3.12 | 103 | 2.49 |
| 10 | bollinger_width | 832.38 | 2.99 | 113 | 2.73 |
| 11 | distance_to_low_12 | 827.70 | 2.97 | 140 | 3.38 |
| 12 | adx_14 | 816.04 | 2.93 | 146 | 3.53 |
| 13 | candle_range | 673.32 | 2.42 | 92 | 2.22 |
| 14 | return_6 | 638.46 | 2.29 | 120 | 2.90 |
| 15 | macd_histogram | 595.89 | 2.14 | 109 | 2.63 |
| 16 | rolling_range_12 | 594.51 | 2.14 | 103 | 2.49 |
| 17 | close_to_ema_5 | 549.32 | 1.97 | 93 | 2.25 |
| 18 | candle_body | 534.63 | 1.92 | 98 | 2.37 |
| 19 | roc_24 | 493.46 | 1.77 | 92 | 2.22 |
| 20 | distance_to_low_36 | 479.18 | 1.72 | 87 | 2.10 |
| 21 | macd_signal | 456.58 | 1.64 | 81 | 1.96 |
| 22 | return_1 | 420.40 | 1.51 | 75 | 1.81 |
| 23 | bollinger_percent_b | 418.21 | 1.50 | 76 | 1.84 |
| 24 | return_12 | 416.23 | 1.50 | 73 | 1.76 |
| 25 | distance_to_high_36 | 407.31 | 1.46 | 74 | 1.79 |
| 26 | distance_to_resistance_12 | 400.78 | 1.44 | 60 | 1.45 |
| 27 | rsi_7 | 384.14 | 1.38 | 74 | 1.79 |
| 28 | candle_body_pct | 367.39 | 1.32 | 66 | 1.59 |
| 29 | close_to_ema_50 | 357.26 | 1.28 | 63 | 1.52 |
| 30 | distance_to_resistance_36 | 303.36 | 1.09 | 50 | 1.21 |
| 31 | distance_to_high_12 | 301.85 | 1.08 | 51 | 1.23 |
| 32 | rsi_14 | 268.75 | 0.97 | 48 | 1.16 |
| 33 | close_to_ema_20 | 266.82 | 0.96 | 46 | 1.11 |
| 34 | close_to_ema_9 | 261.05 | 0.94 | 42 | 1.01 |
| 35 | session_progress | 246.67 | 0.89 | 45 | 1.09 |
| 36 | open | 220.36 | 0.79 | 41 | 0.99 |
| 37 | macd | 215.97 | 0.78 | 37 | 0.89 |
| 38 | bollinger_upper | 182.84 | 0.66 | 35 | 0.85 |
| 39 | distance_to_support_12 | 170.15 | 0.61 | 27 | 0.65 |
| 40 | roc_3 | 165.23 | 0.59 | 28 | 0.68 |
| 41 | high | 153.51 | 0.55 | 29 | 0.70 |
| 42 | roc_12 | 141.42 | 0.51 | 25 | 0.60 |
| 43 | consecutive_bearish | 138.91 | 0.50 | 25 | 0.60 |
| 44 | rolling_resistance_36 | 134.58 | 0.48 | 25 | 0.60 |
| 45 | ema_50 | 125.49 | 0.45 | 24 | 0.58 |
| 46 | bollinger_lower | 121.94 | 0.44 | 24 | 0.58 |
| 47 | day_of_week | 121.57 | 0.44 | 24 | 0.58 |
| 48 | low | 120.86 | 0.43 | 23 | 0.56 |
| 49 | close | 120.79 | 0.43 | 22 | 0.53 |
| 50 | distance_to_support_36 | 119.59 | 0.43 | 22 | 0.53 |
| 51 | rolling_support_36 | 115.83 | 0.42 | 20 | 0.48 |
| 52 | bollinger_middle | 107.27 | 0.39 | 20 | 0.48 |
| 53 | rolling_support_12 | 90.93 | 0.33 | 15 | 0.36 |
| 54 | ema_5 | 83.91 | 0.30 | 15 | 0.36 |
| 55 | rolling_resistance_12 | 79.17 | 0.28 | 16 | 0.39 |
| 56 | ema_20 | 55.59 | 0.20 | 11 | 0.27 |
| 57 | lower_high | 46.18 | 0.17 | 8 | 0.19 |
| 58 | liquidity_sweep_high | 45.33 | 0.16 | 9 | 0.22 |
| 59 | bearish_engulfing | 41.62 | 0.15 | 7 | 0.17 |
| 60 | roc_6 | 36.11 | 0.13 | 7 | 0.17 |
| 61 | consecutive_bullish | 31.62 | 0.11 | 7 | 0.17 |
| 62 | bullish_engulfing | 27.08 | 0.10 | 5 | 0.12 |
| 63 | higher_high | 24.20 | 0.09 | 5 | 0.12 |
| 64 | structure_trend | 23.17 | 0.08 | 3 | 0.07 |
| 65 | ema_9 | 17.46 | 0.06 | 4 | 0.10 |
| 66 | lower_low | 16.57 | 0.06 | 3 | 0.07 |
| 67 | inside_bar | 12.49 | 0.04 | 3 | 0.07 |
| 68 | liquidity_sweep_low | 11.72 | 0.04 | 2 | 0.05 |
| 69 | bullish_bos | 5.11 | 0.02 | 1 | 0.02 |
| 70 | bearish_bos | 3.29 | 0.01 | 1 | 0.02 |
| 71–75 | is_bullish, is_bearish, higher_low, bearish_choch, bullish_choch | 0.00 | 0.00 | 0 | 0.00 |

## 3. Top 20 [M]

By gain, the top 20 hold **69.8%** of total gain. In order: atr_pct, atr_14, minute_of_day, previous_candle_return, lower_wick, rolling_range_36, return_3, upper_wick, candle_range_pct, bollinger_width, distance_to_low_12, adx_14, candle_range, return_6, macd_histogram, rolling_range_12, close_to_ema_5, candle_body, roc_24, distance_to_low_36.

Seven volatility/range measures (atr_pct, atr_14, rolling_range_36, rolling_range_12, candle_range_pct, candle_range, bollinger_width) together carry **34.2%** of all gain. The two ATR features alone carry 20.1%.

Gain and split rank differ in places: `minute_of_day` is rank 3 by gain but rank 1 by splits (202). Many splits with little gain each means the feature is used as a fine-grained, low-value cut. **[I]**

## 4. Zero-importance features [M]

Exactly five have zero gain and zero splits: `is_bullish`, `is_bearish`, `higher_low`, `bearish_choch`, `bullish_choch`. Nearly unused (under 0.1% of gain, at most 4 splits): `structure_trend`, `ema_9`, `lower_low`, `inside_bar`, `liquidity_sweep_low`, `bullish_bos`, `bearish_bos`. Also below 0.1% of gain, with 5 splits each: `bullish_engulfing`, `higher_high`.

**[I]** `is_bullish`/`is_bearish` are redundant: they are the sign of `candle_body` (|ρ| = 0.994 with each other; `is_bullish + is_bearish == 1` in 99.7% of rows), and the booster can use `candle_body`, `candle_body_pct` or `return_1`. The CHoCH flags fire in only 1.7% of training rows, so there was little to learn from them.

## 5. What the top features mean (from the feature code)

| Feature | Definition (file) | Meaning |
|---|---|---|
| `atr_pct` | `atr_14 / close` (technical_indicators.py) | Volatility as a fraction of price |
| `atr_14` | Wilder ATR, EWM alpha 1/14, in index points | Absolute volatility |
| `minute_of_day` | `hour*60 + minute` (market_structure.py) | Time within the 13:20–15:20 window |
| `previous_candle_return` | 1-bar return **shifted by 1**, so it is the return of the candle *before* the one just completed (candle_features.py) | Lagged one-bar momentum |
| `lower_wick` / `upper_wick` | `min(open,close) − low` / `high − max(open,close)` in points | Rejection of lower/higher prices within the latest candle |
| `rolling_range_36` / `_12` | `(max high − min low over 36 / 12 bars) / close` | Recent range, i.e. volatility |
| `return_3`, `return_6` | `close.pct_change(3 or 6)` | Short-term momentum |
| `candle_range_pct`, `candle_range` | `(high − low)/close`, `high − low` | Latest bar's volatility |
| `bollinger_width` | band width of a 20-bar Bollinger band | Volatility regime |
| `distance_to_low_12` / `_36` | `close / rolling_low − 1` | How far price is above its recent low |
| `adx_14` | Wilder ADX | Trend strength (not direction) |
| `macd_histogram` | `macd − macd_signal` (12/26/9) | Trend momentum |
| `close_to_ema_5` | `close / ema_5 − 1` | Short-term stretch from average |
| `candle_body` | `close − open` | Signed size of the latest candle |
| `roc_24` | `close.pct_change(24)` | Two-hour momentum |

## 6. Learned thresholds [M]

Splits are from the 138 trees (`trees_to_dataframe`). "Train pctile" is where the highest-gain threshold sits in the training distribution. Returns and ratios are fractions; `atr_14`, wicks, ranges and `candle_body` are index points.

| Feature | Splits | Threshold min / median / max | Highest-gain threshold (class tree) | Train percentile |
|---|---|---|---|---|
| atr_pct | 173 | 0.00043 / 0.00077 / 0.00181 | **0.00072** (SIDEWAYS) | 38th |
| atr_14 | 156 | 11.13 / 17.68 / 41.01 | **17.68** (SIDEWAYS) | 37th |
| minute_of_day | 202 | 807.5 / 892.5 / 917.5 | 882.5 = 14:42:30 (UP) | 68th |
| previous_candle_return | 185 | −0.00204 / −0.00004 / 0.00115 | 0.00052 (DOWN) | 85th |
| lower_wick | 181 | 0 / 4.53 / 23.03 | 18.58 (UP) | 97th |
| rolling_range_36 | 135 | 0.00204 / 0.00344 / 0.0153 | 0.00456 (UP) | 51st |
| return_3 | 162 | −0.00202 / 0.0002 / 0.0027 | 0.00229 (DOWN) | 98th |
| upper_wick | 153 | 0 / 3.30 / 18.38 | 4.35 (UP) | 58th |
| candle_range_pct | 103 | 0.0003 / 0.00077 / 0.00279 | 0.00077 (UP) | 53rd |
| bollinger_width | 113 | 0.00109 / 0.0022 / 0.01034 | 0.00155 (SIDEWAYS) | 14th |
| distance_to_low_12 | 140 | 0.00009 / 0.00078 / 0.00538 | 0.00066 (UP) | 28th |
| adx_14 | 146 | 12.2 / 28.1 / 51.7 | 44.7 (UP) | 94th |
| candle_range | 92 | 6.85 / 20.65 / 51.05 | 12.28 (UP) | 23rd |
| return_6 | 120 | −0.00245 / 0.00004 / 0.00445 | −0.00043 (UP) | 35th |
| macd_histogram | 109 | −9.64 / −0.20 / 13.06 | 4.90 (DOWN) | 89th |
| rolling_range_12 | 103 | 0.00142 / 0.00279 / 0.00513 | 0.00414 (SIDEWAYS) | 80th |
| close_to_ema_5 | 93 | −0.00155 / 0.00012 / 0.00122 | 0.00045 (SIDEWAYS) | 85th |
| candle_body | 98 | −31.7 / −2.09 / 36.4 | 5.78 (UP) | 70th |
| roc_24 | 92 | −0.00631 / −0.0003 / 0.00669 | 0.00133 (UP) | 74th |
| distance_to_low_36 | 87 | 0.00021 / 0.00158 / 0.01154 | 0.00102 (DOWN) | 27th |

The single most valuable split among these is on `atr_pct` at about **0.00072** (a SIDEWAYS-class tree, gain 165). It divides the market into lower and higher volatility at roughly the training 38th percentile. **[I]** The many thresholds near zero for the return features (e.g. median −0.00004) are small-magnitude cuts that mostly separate tiny up and down moves.

## 7. Class-specific behaviour

### 7a. Which features serve which class [M]

Gain summed over each class's trees (1,380 splits each): DOWN 28.4%, SIDEWAYS 38.6%, UP 32.9% of total gain.

| Feature | DOWN | SIDEWAYS | UP |
|---|---|---|---|
| atr_pct | 352 | **2305** | 460 |
| atr_14 | 475 | **1636** | 363 |
| minute_of_day | 312 | 320 | **546** |
| previous_candle_return | 365 | 271 | 396 |
| candle_range_pct | 187 | 161 | **520** |
| candle_range | 101 | 163 | **408** |
| upper_wick | 226 | 205 | **457** |
| adx_14 | **351** | 179 | 286 |
| return_3 | **359** | 275 | 268 |

Of the two ATR features' combined gain (5,590), **70.5% (3,941) sits in the SIDEWAYS trees**. The DOWN and UP trees are spread over many features with no standout.

### 7b. SHAP [M]

The `shap` package is not installed, and I did not install packages. LightGBM provides exact TreeSHAP natively through `predict(pred_contrib=True)`, so I used that on a random sample of 2,000 training-partition rows (seed 42). Values are log-odds contributions per class (verified: per-class contributions plus base sum to the raw score, and their softmax equals `predict_proba`).

**Sampling dependence.** The original sampling procedure was not documented. The independent check reproduced the sample with `train.sample(2000, random_state=42)`. SHAP magnitudes and correlations depend on the rows drawn: the check found differences of up to 0.002 in mean |SHAP| and up to 0.06 in the Spearman values (e.g. `close_to_ema_5` DOWN 0.39 vs 0.44 below; `previous_candle_return` SIDEWAYS 0.22 vs 0.29; `bollinger_width` UP 0.09 vs 0.03). Signs and ranking were unchanged. The values below are the original figures; read them as approximate. Mean base values are −1.109, −1.115, −1.111 (near ln(1/3) = −1.099).

Top mean |SHAP| (DOWN / SIDEWAYS / UP): atr_pct 0.029 / **0.107** / 0.027; atr_14 0.045 / **0.081** / 0.022; minute_of_day 0.008 / 0.018 / 0.027; rolling_range_36 0.010 / 0.012 / 0.017; previous_candle_return 0.013 / 0.007 / 0.017; bollinger_width 0.009 / 0.014 / 0.014; candle_range_pct 0.006 / 0.005 / 0.025; rolling_range_12 0.020 / 0.008 / 0.008; candle_range 0.006 / 0.007 / 0.022; upper_wick 0.009 / 0.005 / 0.020.

**SHAP magnitudes are small.** The mean |SHAP| of the top features is about 0.005–0.11 log-odds per class. Across all 450,000 sample×class×feature cells, the median |SHAP| is 0.0013, the 99th percentile 0.057 and the maximum 0.302 (independent check). The base is about −1.1, so no single feature moves a prediction much.

Direction, as Spearman correlation of feature value with its SHAP value for DOWN / SIDEWAYS / UP:

| Feature | DOWN | SIDEWAYS | UP |
|---|---|---|---|
| atr_pct | +0.86 | **−0.94** | +0.83 |
| atr_14 | +0.78 | **−0.90** | +0.90 |
| previous_candle_return | +0.75 | +0.29 | **−0.69** |
| candle_range_pct | −0.60 | +0.06 | +0.89 |
| candle_range | −0.88 | −0.51 | +0.80 |
| upper_wick | −0.80 | +0.26 | +0.63 |
| return_3 | −0.71 | +0.52 | +0.66 |
| close_to_ema_5 | +0.44 | −0.06 | **−0.83** |
| bollinger_width | +0.71 | −0.41 | +0.03 |

**[I]** Reading these:
- Higher volatility (ATR) lowers the SIDEWAYS score and raises DOWN/UP. Low volatility raises SIDEWAYS.
- `previous_candle_return` and `close_to_ema_5` act as mean-reversion signals: a rise gives a higher DOWN score and a lower UP score, and the reverse for a fall. The direct evidence in the raw data is mild (7c).
- Wide candles and long upper wicks push toward UP in this model. I found no financial rationale for that, and it could be an artefact of the training period.

### 7c. Raw class shares against key features (train partition only, 8,437 rows) [M]

By `atr_pct` quintile:

| Quintile (atr_pct range) | DOWN | SIDEWAYS | UP |
|---|---|---|---|
| Q1 (0.00036–0.00061) | 24.8% | **51.1%** | 24.1% |
| Q2 (to 0.00073) | 30.6% | 39.8% | 29.6% |
| Q3 (to 0.00087) | 34.8% | 32.2% | 33.0% |
| Q4 (to 0.00111) | 35.3% | 29.8% | 34.9% |
| Q5 (to 0.00323) | 38.4% | **19.5%** | 42.1% |

This is the one strong, direct pattern: low volatility gives a 51% chance of SIDEWAYS and high volatility 19.5%, against a 34.5% base rate. It follows almost mechanically from the label, since SIDEWAYS means |next return| ≤ 0.02% and the next candle's size is correlated with recent volatility. **[I]** This is volatility persistence, not directional knowledge.

By `previous_candle_return` quintile, the DOWN share rises from 30.1% (Q3) to 36.1% (Q5), and UP is highest (36.8%) in Q1: weak mean-reversion hints of 2–4 points.

By time slot (25 slots of 337–338 training samples each), class shares range from **18.4% to 43.0%** (e.g. 15:05 UP 18.4%, 15:15 SIDEWAYS 43.0%, 13:55 DOWN 41.4%). **[I]** Binomial noise at about 337 samples per slot has an SD of roughly 2.6 points, so part of this spread is sampling noise. No significance test was run, so this report draws no conclusion about how much class information `minute_of_day` carries.

## 8. Performance by class

Validation values were independently reproduced from the saved model (verified). **All test-partition values below are previously reported in `reports/nifty_training_report.json` and are NOT independently verified**: the test partition was not accessed in this analysis or in the verification.

| | Accuracy | Balanced acc. | Macro F1 | Log-loss |
|---|---|---|---|---|
| Validation (verified) | 36.77% | 36.76% | 0.366 | 1.0882 |
| Test (previously reported, NOT VERIFIED) | 38.99% | 38.72% | 0.386 | 1.0786 |
| Majority baseline, test (NOT VERIFIED) | 34.62% | 33.33% | 0.171 | n/a |
| Previous-direction baseline, test (NOT VERIFIED) | 33.35% | n/a | n/a | n/a |

Per class, validation (independently verified; 1,806 rows):

| Class | Precision | Recall |
|---|---|---|
| DOWN | 0.357 | 0.322 |
| SIDEWAYS | 0.381 | 0.340 |
| UP | 0.367 | 0.441 |

Validation confusion (rows actual, columns predicted DOWN / SIDEWAYS / UP): DOWN [203, 154, 273]; SIDEWAYS [185, 193, 190]; UP [181, 159, 268]. For comparison, training recall is 0.536 / 0.638 / 0.612.

Per class, test (previously reported, NOT VERIFIED):

| Class | Precision | Recall | F1 | Support |
|---|---|---|---|---|
| DOWN | 0.319 | 0.287 | 0.302 | 574 |
| SIDEWAYS | 0.466 | 0.476 | 0.471 | 626 |
| UP | 0.372 | 0.398 | 0.384 | 608 |

Previously reported test confusion (NOT VERIFIED; rows actual, columns predicted DOWN / SIDEWAYS / UP): DOWN [165, 182, 227]; SIDEWAYS [146, 298, 182]; UP [206, 160, 242].

Reading the numbers:
- **[M]** On validation (verified), no class stands out: precision is 0.357 / 0.381 / 0.367 and recall 0.322 / 0.340 / 0.441 for DOWN / SIDEWAYS / UP, all only modestly above the roughly 33% chance level. UP has the highest recall, and the model over-predicts UP.
- **[M]** Previously reported on test (NOT VERIFIED): SIDEWAYS is the strongest class (F1 0.471; precision 0.466 against a 34.6% base rate). **[I]** If that holds, it would match the ATR/volatility dependence, and most of the reported 4.4-point accuracy lead over the majority baseline could come from the volatility signal rather than direction. This cannot be confirmed here, and the validation per-class results above do not show the same SIDEWAYS strength.
- **[M]** Previously reported on test (NOT VERIFIED): DOWN is the weakest class, with recall 28.7% and 227 of 574 actual DOWN candles (39.5%) predicted UP.
- **[M]** Previously reported on test (NOT VERIFIED): UP precision 37.2% against a 33.6% base rate.
- **[M]** On validation the model predicted UP 40.5% of the time while UP was 33.7% of candles, so the DOWN/UP balance depends on the period. **[I]** The directional output is unstable.
- **[M]** Confidence is low: on validation the median top-class probability is 0.385 (5th–95th percentile 0.348–0.475), where 0.333 is a uniform guess. On the training sample the median is 0.396.
- **[M] Overfitting:** accuracy is **59.6%** on the train partition and **36.8%** on validation (independently recomputed with the saved split and purge logic: 8,437 train and 1,806 validation rows, matching the training report). A 23-point gap, even with only 46 rounds, shows the trees memorise training-period noise.
- Previously reported, NOT VERIFIED: a test of 1,808 samples has a 95% interval of roughly ±2.3 points around 39%, so the reported 4.4-point lead over the majority baseline would be statistically modest and rests on a single period.

## 9. Redundancy [M]

On the training partition, **125 feature pairs have |Spearman| ≥ 0.95**. Main groups:

1. **Price-level group (15 features):** `open, high, low, close, ema_5, ema_9, ema_20, ema_50, bollinger_middle, bollinger_upper, bollinger_lower, rolling_support_12/36, rolling_resistance_12/36`. Pairwise |ρ| is 0.996–1.000. They all track the NIFTY price level, so they carry almost no separate information. Together they hold 6.2% of gain. **[I]** Absolute-level features also invite the model to learn what the index level was in 2024–2026, which will not transfer if the index moves to a new price range.
2. **Value-identical duplicates (verified with `allclose`):** `return_3`/`roc_3`, `return_6`/`roc_6`, `return_12`/`roc_12` (both are `pct_change(k)`); `distance_to_low_k`/`distance_to_support_k` for k = 12 and 36. Five pairs in total.
   **Perfectly rank-correlated, not value-identical:** `minute_of_day`/`session_progress` (ρ = +1.0, linear); `distance_to_high_k`/`distance_to_resistance_k` for k = 12 and 36 (ρ = **−1.0**, reversed rank order). `candle_body`/`candle_body_pct` is not an exact duplicate (ρ = 0.9997).
3. **Near-duplicates (Spearman ρ, signed):** `atr_14`/`atr_pct` (+0.992); `candle_range`/`candle_range_pct` (+0.996); `return_1`/`candle_body_pct` (+0.997); `is_bullish`/`is_bearish` (**−0.994**); `higher_high`/`lower_high` (**−0.996**); `higher_low`/`lower_low` (**−0.995**); `rsi_7`/`bollinger_percent_b` (+0.965); `close_to_ema_9`/`rsi_7` (+0.955); `close_to_ema_20`/`rsi_14` (+0.953); `macd`/`macd_signal` (+0.950).

Caveat: Spearman on trending price levels is inflated by the shared trend, so group 1 shows co-movement more than identical information. Groups 2 and 3 are structural.

Redundancy splits importance between the copies: `return_3` has 901.8 gain while its value-identical duplicate `roc_3` has 165.2, and `atr_pct` and `atr_14` share the volatility signal. Individual ranks are therefore unreliable, and one feature's importance understates the information family it belongs to. **[I]** A reduced set of roughly 40–45 non-duplicate features would probably perform about the same, but that was **not tested** (NOT VERIFIED).

## 10. Why importance is not causality, and other limits

- **Gain and split measure usage, not truth.** They count how much a feature reduced training loss when chosen. On noisy data a feature with spurious structure still earns gain. Importance does not show that a feature predicts out of sample.
- **Correlated features split credit** (section 9), so rankings depend on arbitrary tie-breaks.
- **Bias toward continuous features.** Binary flags (CHoCH, BOS, sweep) get fewer useful split points.
- **Association, not causation.** ATR does not cause the next candle to be small; both reflect persistent volatility. A price pattern that ranks high may be a statistical artefact of 2024–2026 NIFTY.
- **SHAP explains the model, not the market.** It shows how this model reaches its output, and here that output is weak (top-feature mean |SHAP| about 0.005–0.11 log-odds; median |SHAP| 0.0013; values depend on the sample drawn, see 7b).
- **Train-based.** All attribution numbers describe the training and validation periods. The 23-point train-validation accuracy gap shows these patterns do not generalise much.
- **Restricted window and period.** Only 13:20–15:20 candles from December 2024 to December 2026, one volatility regime, and 281 recorded missing intervals (58 on 2025-10-21; **NOT VERIFIED by this audit**, taken from earlier data-quality work and not re-examined). No derivatives data.
- **Label dependence.** SIDEWAYS is defined by a fixed ±0.02% threshold, so the volatility finding partly reflects how the label was cut.
- Interpretations marked [I] are hypotheses.

## 11. Bottom line

**[M]** The model mainly learned a volatility-to-SIDEWAYS relationship: ATR and range features carry about 34% of gain, and the SIDEWAYS share ranges from 51% (lowest ATR quintile) to 19.5% (highest). **[I]** It learned little reliable directional information. On validation (verified), per-class recall is 0.322 / 0.340 / 0.441 for DOWN / SIDEWAYS / UP and precision 0.357 / 0.381 / 0.367. Training accuracy of 59.6% against 36.8% on validation shows overfitting. The earlier statement that DOWN is below chance and UP marginally above on the test set was previously reported and is NOT VERIFIED. Treat the output as a weak volatility-regime signal, not a trading signal.

## Reproducibility

Run through the `lightgbm` Booster (`feature_importance`, `trees_to_dataframe`, `predict(pred_contrib=True)`) with `pandas` and `scipy`, and the data loader stopped at the end of validation (2026-08-06 13:25). No model, dataset, schema or report file other than this one was written, and no packages were installed. Independent verification: [LIGHTGBM_REPORT_VERIFICATION_20261210.md](./LIGHTGBM_REPORT_VERIFICATION_20261210.md).
