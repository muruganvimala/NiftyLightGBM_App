# NIFTY Derivatives Data and Experiment Report

## Outcome

Read-only prospective collection, scheduling, and causal feature support are
implemented. No live collection was started during this verification, and no
derivatives-enhanced model was trained. The archived derivatives do not overlap
the purged training/validation development period. Training a candidate or
using the untouched test period to tune it would violate the declared
chronology.

The latest machine-readable run is
[experiment_report.json](../experiments/derivatives/20261207-135908/experiment_report.json);
source-quality details are in
[nifty_derivatives_data_quality.json](./nifty_derivatives_data_quality.json).

## Data collected and validated

Collection time: 2026-12-07, Asia/Kolkata.

### NIFTY futures

- Contract resolved from current master: NIFTY December 2026 FUTIDX, expiry
  2026-12-29, exchange NFO.
- Requested 2026-12-01 through 2026-12-04.
- 307 five-minute OHLCV rows and 307 historical OI rows retrieved.
- All 307 OI timestamps matched a futures candle.
- Duplicate contract/timestamp keys: 0; out-of-order rows: no; missing OHLCV:
  0; invalid OHLC/negative-volume rows: 0; zero-volume rows: 0; missing
  five-minute intervals between records within sessions: 0.
- All 307 rows were retrieved on 2026-12-07 at 13:18 IST, after their
  2026-12-01–2026-12-04 market timestamps. Therefore all 307 are stale for
  prospective alignment and are correctly excluded.
- Three rows have 15:35 IST timestamps, outside the regular 09:15–15:30
  session. The source rows were retained for audit, but exact timestamp
  alignment does not use a 15:35 row for an index candle.
- These are observations for one expiry, not a continuous futures series.

Files:

- `data/raw/futures/nifty_futures_5min.csv`
- `data/raw/futures/nifty_futures_oi_5min.csv`

### NIFTY options

- Resolved the nearest expiry (2026-12-08) from current-master NFO OPTIDX
  contracts: 268 CE/PE tokens.
- Six FULL quote requests; 268 expected and 268 saved, with no missing tokens.
- Missing OI/strike values: 0; duplicate snapshot/token pairs: 0; quotes older
  than five minutes at capture completion: 0.
- Exchange feed timestamps ranged from 13:16:41 to 13:18:47 IST; capture
  completed at 13:18:47.308 IST. Thirty-two contract feed timestamps were
  later than their individual request-return timestamps. The record preserves
  both times and uses the completed capture time for availability. No option
  quote was stale or future-dated at capture.
- This legacy snapshot predates collection of underlying spot and the observed
  inter-snapshot OI delta. The audit correctly reports 1,072 missing required
  field values (four legacy fields across 268 records) and 268 rows without
  underlying timestamps. These values remain missing; they are not inferred.
- The snapshot was migrated to include `data_available_at`, retaining a
  timestamped backup alongside the source CSV.
- This is one current snapshot, not historical chain data. It occurred after
  the processed index history ended on 2026-12-04 and cannot be backfilled.

File: `data/raw/options/nifty_options_snapshots.csv`.

## Chronological coverage gate

The existing dataset has 12,055 samples. The latest audit used its quality
metadata for total row count, loaded only the purged training/validation rows,
and streamed raw candles only through the development cutoff:

- Training after purge: 8,437 rows.
- Validation after purge: 1,806 rows.
- Development total: 10,243 rows, 2024-12-09 13:20 through 2026-08-06
  13:25 IST.
- Training range: 2024-12-09 13:20 through 2026-04-22 14:15 IST.
- Validation range: 2026-04-22 14:30 through 2026-08-06 13:25 IST.
- Test features and labels were not loaded, scored, or used for selection.
- Machine-readable safeguards confirm `processed_test_rows_loaded: 0`,
  `test_labels_or_processed_features_read: false`, and
  `raw_candles_loaded_after_development_cutoff: false`.

Predeclared candidate-data gate: at least 1,000 complete development samples
and at least 80% development coverage (8,195 rows for this run).
Walk-forward selection, if the gate is met, requires mean macro-F1 improvement
>=0.01, worst-fold macro-F1 decline no worse than 0.02, and multiclass Brier
degradation no worse than 0.01.

Results:

| Variant | Complete train/validation rows | Coverage | Candidate dataset |
|---|---:|---:|---|
| Baseline only (existing production data) | 10,243 | 100% | Existing dataset; not copied or retrained |
| Baseline plus futures | 0 | 0.00% | Not generated |
| Baseline plus options | 0 | 0.00% | Not generated |
| Baseline plus futures and options | 0 | 0.00% | Not generated |

The futures download starts in December 2026, after the development period
ends in August 2026. The options snapshot is later still. Therefore the
variants are ineligible, no candidate model was trained, no validation metrics
were produced, and no test-set evaluation was performed. No empty, fabricated,
or test-only experimental dataset was emitted.

The prospective scheduler is available as
`python main.py collect-derivatives` (five-minute cadence and ten-second
post-boundary delay by default). It was not started during this verification,
so no fresh broker requests or new snapshots were made. Its scheduling,
holiday, failure, freshness, and persistence behavior is covered by offline
tests.

## Production artifact integrity

The following SHA-256 values were identical before and after the audit:

| Production artifact | SHA-256 |
|---|---|
| `data/processed/nifty_ml_dataset.csv` | `7e61143cc3c569c5828e52b8f27db5e710947641f97d4b9652dd9d586761afb4` |
| `data/raw/nifty_5min.csv` | `599578bc396c24254be92d0de2d294c125fe55616001860233ea08be94cada79` |
| `models/nifty_lightgbm.joblib` | `93b02124e8b7560cbe3474919dd208bcae243b00a8e5e4f914525463829d9170` |
| `models/nifty_feature_schema.json` | `d72300c84299789e795ccbebb5a846e4d612d4ae05b018513e8ebe5213ce8c46` |
| `reports/nifty_training_report.json` | `550e23b32cd2d4cdbfbd0c2970864783fff68b4ebd6e7c0247ffb0ecd0f08198` |

## Recommendation

Keep the current production model unchanged. To test futures/options features
against the existing development splits, first collect genuinely point-in-time
records across the train/validation date range; prospective snapshots alone
cannot fill historical gaps. Futures require validated contract history and a
roll map. Options require a prospective quote archive with complete spot and
contract timestamps recorded before each candle decision time. Re-run
`python main.py derivatives-audit` after sufficient coverage exists, then run
validation-only walk-forward comparisons before any candidate is frozen. Do
not interpret classification metrics as profitability.
