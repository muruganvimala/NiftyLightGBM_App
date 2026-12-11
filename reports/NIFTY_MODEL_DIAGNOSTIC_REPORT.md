# NIFTY 50 LightGBM Model Diagnostic Report

## Test period
- Range: 2026-08-06T13:40:00+05:30 to 2026-12-04T15:05:00+05:30
- Rows: 1808

## Current model
- Accuracy: 0.389934
- Balanced accuracy: 0.387174
- Macro F1: 0.385894
- Weighted F1: 0.388307
- Multiclass log loss: 1.078555
- Multiclass Brier score: 0.652892

## Class-wise test results

| Class | Precision | Recall | F1 | Support |
|---|---:|---:|---:|---:|
| DOWN | 0.319149 | 0.287456 | 0.302475 | 574 |
| SIDEWAYS | 0.465625 | 0.476038 | 0.470774 | 626 |
| UP | 0.371736 | 0.398026 | 0.384432 | 608 |

Actual versus predicted distribution:
- Actual: {"DOWN": 574, "SIDEWAYS": 626, "UP": 608}
- Predicted: {"DOWN": 517, "SIDEWAYS": 640, "UP": 651}

## Baseline comparison

| Model | Accuracy | Balanced accuracy | Macro F1 |
|---|---:|---:|---:|
| LightGBM | 0.389934 | 0.387174 | 0.385894 |
| majority | 0.346239 | 0.333333 | 0.171460 |
| previous_candle_direction | 0.333518 | 0.332669 | 0.332427 |

## Top gain features

| Rank | Feature | Gain | Split count |
|---:|---|---:|---:|
| 1 | atr_pct | 3116.539897 | 173 |
| 2 | atr_14 | 2473.871549 | 156 |
| 3 | minute_of_day | 1177.961248 | 202 |
| 4 | previous_candle_return | 1031.737161 | 185 |
| 5 | lower_wick | 987.273541 | 181 |
| 6 | rolling_range_36 | 944.219474 | 135 |
| 7 | return_3 | 901.789629 | 162 |
| 8 | upper_wick | 888.643361 | 153 |
| 9 | candle_range_pct | 867.717400 | 103 |
| 10 | bollinger_width | 832.377244 | 113 |
| 11 | distance_to_low_12 | 827.701049 | 140 |
| 12 | adx_14 | 816.037109 | 146 |
| 13 | candle_range | 673.315786 | 92 |
| 14 | return_6 | 638.464881 | 120 |
| 15 | macd_histogram | 595.888270 | 109 |
| 16 | rolling_range_12 | 594.512978 | 103 |
| 17 | close_to_ema_5 | 549.318000 | 93 |
| 18 | candle_body | 534.631653 | 98 |
| 19 | roc_24 | 493.463820 | 92 |
| 20 | distance_to_low_36 | 479.179510 | 87 |

## Top split-count features

| Rank | Feature | Split count | Gain |
|---:|---|---:|---:|
| 1 | minute_of_day | 202 | 1177.961248 |
| 2 | previous_candle_return | 185 | 1031.737161 |
| 3 | lower_wick | 181 | 987.273541 |
| 4 | atr_pct | 173 | 3116.539897 |
| 5 | return_3 | 162 | 901.789629 |
| 6 | atr_14 | 156 | 2473.871549 |
| 7 | upper_wick | 153 | 888.643361 |
| 8 | adx_14 | 146 | 816.037109 |
| 9 | distance_to_low_12 | 140 | 827.701049 |
| 10 | rolling_range_36 | 135 | 944.219474 |
| 11 | return_6 | 120 | 638.464881 |
| 12 | bollinger_width | 113 | 832.377244 |
| 13 | macd_histogram | 109 | 595.888270 |
| 14 | candle_range_pct | 103 | 867.717400 |
| 15 | rolling_range_12 | 103 | 594.512978 |
| 16 | candle_body | 98 | 534.631653 |
| 17 | close_to_ema_5 | 93 | 549.318000 |
| 18 | candle_range | 92 | 673.315786 |
| 19 | roc_24 | 92 | 493.463820 |
| 20 | distance_to_low_36 | 87 | 479.179510 |

## Probability analysis
- Mean confidence: 0.409052
- Median confidence: 0.396693
- Maximum confidence: 0.620584

| Confidence bucket | Count | Percentage | Accuracy | Mean confidence |
|---|---:|---:|---:|---:|
| 0.33-0.40 | 954 | 52.77% | 0.337526 | 0.371860 |
| 0.40-0.50 | 728 | 40.27% | 0.425824 | 0.435423 |
| 0.50-0.60 | 123 | 6.80% | 0.569106 | 0.536427 |
| 0.60-0.70 | 3 | 0.17% | 1.000000 | 0.614163 |

## Feature categories

| Category | Gain sum | Split sum |
|---|---:|---:|
| technical_indicators | 12543.547035 | 1542 |
| price_action | 7607.562599 | 1289 |
| market_structure | 6132.011656 | 1038 |
| other | 1546.203099 | 271 |

### Zero-importance features

- `bearish_choch`
- `bullish_choch`
- `higher_low`
- `is_bearish`
- `is_bullish`

### Most redundant correlated pairs (absolute correlation >= 0.90)

| Left feature | Right feature | Absolute correlation |
|---|---|---:|
| return_3 | roc_3 | 1.000000 |
| return_6 | roc_6 | 1.000000 |
| return_12 | roc_12 | 1.000000 |
| distance_to_low_12 | distance_to_support_12 | 1.000000 |
| distance_to_low_36 | distance_to_support_36 | 1.000000 |
| minute_of_day | session_progress | 1.000000 |
| distance_to_high_12 | distance_to_resistance_12 | 0.999994 |
| distance_to_high_36 | distance_to_resistance_36 | 0.999990 |
| ema_20 | bollinger_middle | 0.999968 |
| ema_5 | ema_9 | 0.999967 |
| low | close | 0.999955 |
| open | high | 0.999951 |
| high | close | 0.999950 |
| open | ema_5 | 0.999950 |
| open | low | 0.999946 |

## 2-basis-point target threshold sensitivity

| Alternative threshold | DOWN % | SIDEWAYS % | UP % |
|---|---:|---:|---:|
| 1 bps | 41.21% | 17.89% | 40.90% |
| 2 bps | 33.00% | 34.07% | 32.93% |
| 3 bps | 25.96% | 48.02% | 26.01% |
| 5 bps | 15.80% | 68.30% | 15.90% |
| 10 bps | 4.86% | 90.71% | 4.43% |

## Monthly test performance

| Month | Rows | Accuracy |
|---|---:|---:|
| 2026-08 | 400 | 0.490000 |
| 2026-09 | 462 | 0.393939 |
| 2026-10 | 440 | 0.363636 |
| 2026-11 | 418 | 0.337321 |
| 2026-12 | 88 | 0.295455 |

## Market session test performance

| Session | Rows | Accuracy |
|---|---:|---:|
| afternoon_13:00-15:30 | 1808 | 0.389934 |

The test period begins at 13:40 IST, so it contains no morning or midday session rows. Session-period conclusions are therefore limited.

## Identified weaknesses
- The model remains close to the random/majority level and is not profitable evidence.
- DOWN has the lowest test recall in the shown confusion matrix.
- SIDEWAYS is the strongest predicted class, but this may reflect class prevalence.
- Several OHLC/EMA/Bollinger features are highly redundant; feature selection is a candidate experiment.
- Zero/near-zero split features are candidates for removal, not immediate deletion.
- Probability confidence buckets and reliability points should be checked before calibration.

## Recommended next experiments
- Validate on a newer rolling time window before changing features.
- Remove redundant feature groups using validation-only ablation.
- Test different sideways thresholds only on validation data.
- Test class weights and probability calibration on validation data.
- Compare monotonic, lag, or session-aware feature variants.
- Do not tune against this untouched test partition.
