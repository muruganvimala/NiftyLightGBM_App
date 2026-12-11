# NIFTY 50 Controlled LightGBM Experiments

**Run date:** 2026-12-07  
**Data:** 12,055 real chronological samples; 75 production features; target mapping `0=DOWN`, `1=SIDEWAYS`, `2=UP`.  
**Outcome:** Retain the existing production model. No candidate met the predeclared validation and walk-forward improvement criteria, so the frozen test partition was not re-evaluated.

## Experiment controls and data integrity

- Production dataset: SHA-256 `7e61143cc3c569c5828e52b8f27db5e710947641f97d4b9652dd9d586761afb4`.
- Raw candles: SHA-256 `599578bc396c24254be92d0de2d294c125fe55616001860233ea08be94cada79`.
- Existing model: SHA-256 `93b02124e8b7560cbe3474919dd208bcae243b00a8e5e4f914525463829d9170`.
- All three hashes were unchanged after the experiment run.
- Rebuilt 2-bps labels from real raw closes and required an exact match to the production targets. The 3-bps and 5-bps targets were separately rebuilt from exact next five-minute closes; no target crossed a missing interval.
- Every fit used chronological data. The original 70/15/15 partition contains 8,437 training, 1,806 validation, and 1,808 test rows, with four boundary rows purged. The test target values were not used for candidate selection.
- Every experiment and walk-forward fold has its own model, config, metrics, predictions, and dataset manifest. Threshold datasets for 2, 3, and 5 bps are copied into the run directory; the production dataset was not modified.

## Feature selection

Correlation was calculated on the training partition only. Features were ranked using the saved training-only gain importance, and the reduced set retained the higher-ranked member at an absolute Pearson correlation threshold of 0.95.

| Set | Features | Validation accuracy | Balanced accuracy | Macro F1 | Log loss |
|---|---:|---:|---:|---:|---:|
| Original | 75 | 0.367663 | 0.367600 | 0.366106 | 1.088181 |
| Correlation-reduced | 44 | 0.370432 | 0.370090 | 0.367323 | 1.090009 |
| Top 30 by gain | 30 | 0.366556 | 0.366330 | 0.364616 | 1.089250 |

The 44-feature reduction improved validation macro F1 by only 0.001217 while worsening log loss by 0.001828; this is not a meaningful generalization gain. The 30-feature set was slightly worse than the original.

The train-only reduction identified 31 high-correlation pairs at the 0.95 threshold. Five saved features had zero gain and zero split importance: `bearish_choch`, `bullish_choch`, `higher_low`, `is_bearish`, and `is_bullish`. The top gain features were `atr_pct`, `atr_14`, `minute_of_day`, `previous_candle_return`, and `lower_wick`; top split features were `minute_of_day`, `previous_candle_return`, `lower_wick`, `atr_pct`, and `return_3`. Full top-20 gain/split rankings and correlated pairs are in `feature_selection_analysis.json`.

## Validation experiments

All rows below use the original 2-bps target unless noted. Every run also includes class-wise precision, recall, F1, support, confusion matrix, log loss, Brier score, and same-period baselines in the run JSON/artifacts.

| Run | Features | Best iteration | Accuracy | Balanced accuracy | Macro F1 | Weighted F1 | Log loss |
|---|---:|---:|---:|---:|---:|---:|---:|
| Original baseline | 75 | 46 | 0.367663 | 0.367600 | 0.366106 | 0.365920 | 1.088181 |
| Correlation-reduced | 44 | 45 | 0.370432 | 0.370090 | 0.367323 | 0.367199 | 1.090009 |
| Top 30 gain | 30 | 32 | 0.366556 | 0.366330 | 0.364616 | 0.364477 | 1.089250 |
| Hyperparameter 1 | 75 | 33 | 0.361019 | 0.361346 | 0.358140 | 0.357600 | 1.089686 |
| Hyperparameter 2 | 75 | 44 | 0.365449 | 0.365444 | 0.363044 | 0.362900 | 1.088722 |
| Hyperparameter 3 | 75 | 33 | 0.372093 | 0.371465 | 0.369090 | 0.369200 | 1.089210 |
| Hyperparameter 4 | 75 | 88 | 0.368771 | 0.368812 | 0.367629 | 0.367300 | 1.089752 |
| Hyperparameter 5 | 75 | 26 | 0.372093 | 0.371987 | 0.370830 | 0.370685 | 1.090687 |
| Default class weights | 75 | 63 | 0.368771 | 0.369719 | 0.368543 | 0.367800 | 1.088259 |
| DOWN weight 1.15 | 75 | 44 | 0.381506 | 0.377508 | 0.369227 | 0.370860 | 1.088722 |

Validation baselines were: majority class (SIDEWAYS), accuracy 0.314507 and macro F1 0.159506; previous-candle direction, accuracy 0.323367 and macro F1 0.322609. The original model and all 2-bps alternatives exceeded these baselines on this validation segment, but the tested changes did not clear the predeclared improvement threshold.

Class-wise examples:

- Original baseline: DOWN F1 0.3386, SIDEWAYS F1 0.3594, UP F1 0.4003.
- Hyperparameter 5: DOWN F1 0.3495, SIDEWAYS F1 0.3657, UP F1 0.3973.
- DOWN-weighted model: DOWN recall rose from 0.3222 to 0.5635, but SIDEWAYS recall fell from 0.3398 to 0.2993 and UP recall from 0.4408 to 0.2697. Macro F1 improved only 0.0031.

The controlled hyperparameter search varied leaves, depth, learning rate, estimator count, minimum child samples, feature/bagging fractions, L1/L2 regularization, and minimum split gain. Full exact configurations are saved beside each model.

## Sideways-threshold sensitivity

| Threshold | DOWN | SIDEWAYS | UP | Validation accuracy | Balanced accuracy | Macro F1 | Log loss |
|---|---:|---:|---:|---:|---:|---:|---:|
| 2 bps | 3,971 (32.94%) | 4,106 (34.06%) | 3,978 (33.00%) | 0.367663 | 0.367600 | 0.366106 | 1.088181 |
| 3 bps | 3,114 (25.83%) | 5,786 (48.00%) | 3,155 (26.17%) | 0.390365 | 0.385439 | 0.380092 | 1.087975 |
| 5 bps | 1,883 (15.62%) | 8,239 (68.35%) | 1,933 (16.03%) | 0.560908 | 0.388804 | 0.388348 | 0.968220 |

These are different prediction targets, so their scores are not direct evidence that a threshold is better. The 5-bps accuracy is largely a consequence of the 68.35% SIDEWAYS prevalence; balanced accuracy is only 0.388804. The original 2-bps target remains unchanged.

## Walk-forward validation

Four expanding, sequential folds were run on the pre-test history. Each fold purged two boundary rows. Validation dates and baseline/candidate metrics are in the fold artifacts.

| Model | Mean macro F1 | Std dev | Worst fold macro F1 | Mean balanced accuracy | Mean log loss |
|---|---:|---:|---:|---:|---:|
| Original baseline | 0.366483 | 0.022243 | 0.334636 | 0.372031 | 1.075231 |
| Hyperparameter 5 | 0.371690 | 0.023454 | 0.331632 | 0.378187 | 1.076743 |
| DOWN weight 1.15 | 0.366431 | 0.017896 | 0.342281 | 0.382872 | 1.078592 |

Hyperparameter 5 improved walk-forward mean macro F1 by 0.005208, but its worst fold was lower than the baseline, and its validation macro-F1 gain was only 0.004724. The DOWN-weighted model did not improve walk-forward mean macro F1. Walk-forward baseline mean macro F1 was 0.153276 for the majority classifier and 0.339742 for previous-candle direction.

## Probability calibration

The base model was fit on the original training partition with 46 trees. Sigmoid and isotonic calibrators were fit on the first 1,204 validation observations and assessed on the later 602-observation chronological holdout. Isotonic was run because the calibration partition exceeded the predeclared 1,000-row minimum.

| Holdout probabilities | Accuracy | Macro F1 | Log loss | Multiclass Brier |
|---|---:|---:|---:|---:|
| Uncalibrated | 0.392027 | 0.379004 | 1.088404 | 0.659843 |
| Sigmoid | 0.365449 | 0.351356 | 1.088407 | 0.659861 |
| Isotonic | 0.373754 | 0.350271 | 1.094102 | 0.664233 |

Neither calibrator improved the holdout scores. Per-class reliability bins are saved in the run's `probability_calibration/calibration_metrics.json`; no calibrator was applied to the production model or evaluated on the test partition.

## Candidate selection and frozen test

The frozen selection rule required validation macro F1 to exceed baseline by at least 0.01, validation log loss not to degrade by more than 0.01, and walk-forward mean macro F1 to exceed baseline by at least 0.005. No candidate met all criteria; therefore the existing production model is retained.

The existing baseline test results are referenced from the prior frozen training/diagnostic reports, not recomputed: accuracy 0.389934, balanced accuracy 0.387174, macro F1 0.385894, weighted F1 0.388307, log loss 1.078555, and multiclass Brier 0.652892. Its test accuracy was above the already-reported majority (0.346239) and previous-candle (0.333518) baselines. No new candidate was evaluated on test and no test metric influenced experiment selection.

No experiment establishes trading profitability. No Angel One requests or orders were made.

## Artifacts

The complete run is under `experiments/20261207-125412/`:

- `experiment_report.json`: results, splits, baselines, candidate freeze, and integrity hashes.
- `validation_experiments.json`: all validation metrics and baseline comparisons.
- `feature_selection_analysis.json`: train-only correlation pairs, zero-importance features, and top-20 rankings.
- `threshold_datasets/sideways_{2,3,5}bps.csv`: versioned target datasets.
- `experiments/<run>/`: isolated model, config, metrics, validation probabilities, and feature importance for each candidate.
- `walk_forward/<candidate>/fold_<n>/`: fold model, config, metrics, and predictions.
- `probability_calibration/`: chronological calibration bundles, holdout predictions, and reliability bins.
- `candidate_freeze.json`: frozen decision; no candidate selected.
