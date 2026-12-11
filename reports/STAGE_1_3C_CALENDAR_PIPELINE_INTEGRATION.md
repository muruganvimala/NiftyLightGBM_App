# Stage 1.3C: calendar integration across the data pipeline

Status: implemented and tested offline. No v2 dataset was generated, no model was trained or evaluated, no validation or test partition was read, no Angel One or broker request was made, `.env` was not read or modified, and no package was installed. Calendar coverage was not extended.

Labels: **[M]** measured or read from code or test output. **[I]** interpretation. **[R]** recommendation.

Calendar used: `nse-verified-2024-12-09_2026-01-02-r2:c531174167a9` (unchanged; coverage still ends 2026-01-02).

## 1. Summary

- Seven components each embedded their own weekday or holiday rule (section 3). All of them now ask the verified `TradingCalendar`. [M] A repository-wide search finds weekday logic only in `src/utils/trading_calendar.py` (plus the deprecated `settings.nse_holidays` field and one test that patches the environment).
- Components obtain the calendar through one function, `resolve_calendar()`. They can share one instance, which `main.py` now creates once for the collection command and passes to the scheduler and the index collector.
- The verified Saturday session 2025-02-01 is collected and processed. Holidays, ordinary weekends, Muhurat and shortened sessions are not collected. Dates after 2026-01-02 are `calendar_not_covered`.
- `calendar_id` is recorded in collection results and quality reports, in the dataset-builder and historical-save reports, in the data-cleaner report, and on the v2 feature result.
- **Operational consequence [M]:** live collection today (2026-12-10) is outside the calendar's coverage, so the scheduler and index collector now refuse with `calendar_not_covered` instead of collecting. This follows the instruction to keep `calendar_not_covered` behaviour and not to extend coverage in this task. Live collection resumes once the calendar is extended from NSE's published lists (section 8).

## 2. Files

### Inspected

`src/utils/trading_calendar.py`, `config/nse_calendar.json`, `config/settings.py`, `src/features/session_context.py`, `src/features/feature_builder_v2.py`, every module in `src/angel/` (`angel_client`, `derivatives_data`, `derivatives_scheduler`, `historical_data`, `incremental`, `index_data`, `instrument_master`), `src/preprocessing/` (`data_cleaner`, `dataset_builder`, `resampler`), `src/features/` (`decision_alignment`, `market_structure`, others), `src/experiments/`, `src/diagnostics/model_diagnostics.py`, `src/utils/`, `main.py`, and all test modules.

### Changed

| File | Change |
|---|---|
| `src/utils/trading_calendar.py` | `collection_status()`, `is_collectable()`, `sessions_between()`, `metadata()`; `parse_dates()` and `resolve_calendar()` (the single entry point); `COLLECT_*` outcomes |
| `src/features/session_context.py` | Uses `resolve_calendar`; the legacy `is_trading_day` and `previous_trading_day` weekday helpers were removed; `parse_dates` is re-exported |
| `src/features/feature_builder_v2.py` | `V2FeatureResult.calendar_id` and `.calendar_verified` properties |
| `src/angel/derivatives_scheduler.py` | Calendar-driven sessions, hours and slots; new `CalendarCoverageError`; calendar identity in results and reports; own holiday parsing removed |
| `src/angel/index_data.py` | Calendar session gate; session grid for missing-interval detection; calendar identity in results and quality report; `calendar=` argument |
| `src/angel/historical_data.py` | `trading_windows_complete` uses the calendar; the save report carries calendar identity and non-session findings |
| `src/angel/derivatives_data.py` | `calendar=` argument; calendar identity in the futures and options quality reports |
| `src/preprocessing/data_cleaner.py` | `DataCleaner(calendar=None)`; coverage and missing sessions from the calendar; new report fields |
| `src/preprocessing/dataset_builder.py` | `audit_missing_intervals` and `prepare_ml_dataset` use the calendar and record its identity |
| `main.py` | Shared calendar for collection; exit codes for the new statuses; `CalendarCoverageError` handling; calendar gate for `snapshot-options` |
| `README.md`, `.env.example` | `NSE_HOLIDAYS` documented as deprecated; the calendar documented |
| `tests/test_incremental_collection.py` | The index-collector helper injects an explicit calendar (section 6) |
| `tests/test_calendar_pipeline_integration.py` | **New**, 29 tests |
| `reports/STAGE_1_3C_CALENDAR_PIPELINE_INTEGRATION.md` | This report |

Not changed: the v1 feature builder and modules, the model, the production schema, raw candles, the processed dataset, the calendar file and any feature formula. [M] SHA-256 prefixes match the earlier recorded values: model `93B02124`, schema `D72300C8`, dataset `7E61143C`, raw `599578BC`, v1 modules `ACD6142D`, `892FC40F`, `BF38A161`, `52B6F870`. No file under `data/`, `models/` or `reports/` was written by the tests.

## 3. Every weekday and holiday rule discovered

| Location | Original rule | Now |
|---|---|---|
| `derivatives_scheduler.py` `_parse_holidays`, `_is_trading_day` | Weekday and `NSE_HOLIDAYS` set; session hours from `settings.market_open/close` | Removed. `calendar.collection_status()` and the session spec's hours |
| `derivatives_scheduler.py` `outside_market_hours_result` | `weekday() < 5` and holiday set | Calendar status; the result carries the reason and the calendar identity |
| `derivatives_scheduler.py` `next_collection_time`, `_missed_slots_before_start` | Weekday and holiday loop | Calendar sessions; unknown dates raise `CalendarCoverageError` |
| `index_data.py` `_collect` | `weekday() >= 5` or `settings.nse_holidays` | Calendar status; session open and close from the spec |
| `index_data.py` `_missing_intervals` | Fixed `settings` hours | The calendar spec grid |
| `historical_data.py` `trading_windows_complete` | `weekday() < 5` and `NSE_HOLIDAYS` from the environment | Calendar status (section 4) |
| `data_cleaner.py` `validate_coverage` | `freq="B"` weekdays minus `NSE_HOLIDAYS`; fixed 09:15–15:25 grid | Calendar sessions and spec grids |
| `dataset_builder.py` `audit_missing_intervals` | Same business-day rule and grid | Calendar sessions and spec grids |
| `session_context.py` helpers | `is_trading_day`, `previous_trading_day` weekday rule | Removed; the context already used the calendar |
| `main.py` `command_collect_derivatives` | Delegated to the scheduler check | Same, with calendar-aware exit codes; shared calendar instance |
| `main.py` `command_snapshot_options` | No date check | Calendar gate |

Inspected and deliberately **not** changed:

- `incremental.py` and `decision_alignment.py` use `settings.market_open/close` as fixed session hours. They do not decide trading days, and the hours are valid for all standard-grid sessions, including the Saturday one. They are reached only after a calendar check.
- `model_diagnostics.py` groups predictions by calendar week (`weekday` is used to find the Monday of each week). That is reporting, not a trading-day rule.
- `src/experiments/` contains no trading-day logic.
- `config/settings.py` keeps the `nse_holidays` field only for compatibility; nothing reads it except the deprecation warning.

## 4. Integration design

**One source of truth.** `resolve_calendar(calendar=None, holidays=None, special_sessions=None)`:

1. `calendar` is returned as given, so components can share one instance.
2. `holidays` or `special_sessions` give an explicit legacy weekday-rule calendar. It is unverified and intended for tests and analysis only. Passing both a calendar and legacy arguments raises `ValueError`.
3. With neither, the verified project calendar is loaded. If `NSE_HOLIDAYS` is set, a single warning says it is ignored.

**One decision function.** `calendar.collection_status(day)` returns `(status, spec, reason)`:

| Status | Meaning | Scheduler result / exit code | Index collector |
|---|---|---|---|
| `ok` | Standard-grid session (regular or special full-length) | collects | collects |
| `closed` | Holiday, or a weekend without a listed session | `outside_market_hours` / 0 | refuses |
| `unsupported_session` | Muhurat or shortened session | `unsupported_session` / 0 | refuses |
| `calendar_not_covered` | Outside coverage | `calendar_not_covered` / 1 | refuses |
| `unverified_calendar` | The calendar is not verified | `unverified_calendar` / 1 | refuses |

**Component behaviour [M].**

- **Scheduler.** Session hours and slots come from the session spec. `next_collection_time` skips closed and unsupported days and raises `CalendarCoverageError` when it reaches a date it cannot judge, so it never guesses a slot. `main.py` reports that as exit code 1 in continuous mode.
- **Index collector.** Refuses before any broker request on non-collectable dates. Missing five-minute intervals are computed from the session grid, reported in the result, and never filled.
- **Historical resume logic.** A window is complete only if every collectable session in it already has at least 50 candles. Holidays, ordinary weekends and unsupported sessions need none. A date the calendar cannot judge (outside coverage or unverified) makes its window incomplete, so it is never skipped on an assumption. The Saturday session now requires candles: under the old weekday rule a Saturday needed none.
- **Data cleaner.** Gap counts use the spec grid for sessions inside coverage. Candles on closed dates are listed as `non_session_dates_with_candles` (no exception). Observed dates outside coverage are listed as `observed_dates_outside_calendar_coverage`. For those dates the gap count still uses the standard session grid, as before, but they are flagged as unverified. Missing sessions are calendar sessions inside the observed range without candles. No weekday fallback is used.
- **Dataset builder.** The audit selects sessions and grids from the calendar and reports observed session types. `prepare_ml_dataset` still includes every cleaned candle; it does not drop rows, so Saturday candles are kept. It accepts an optional calendar.
- **v2 context.** Unchanged and still excluding Muhurat and shortened sessions from context; it already used the calendar.
- **Options snapshot CLI.** Refuses on any non-collectable date, since a live snapshot is prospective data.

## 5. Calendar ID propagation [M]

| Artifact | Field(s) | Source of the value |
|---|---|---|
| Scheduler cycle result | `calendar_id`, `calendar_version`, `calendar_verified`, `calendar_coverage`, `session_type` | `calendar.metadata()` |
| Scheduler skip results (closed, unsupported, uncovered, unverified) | same fields plus `reason` | same |
| `last_scheduled_collection` and `scheduler_runtime` sections of the derivatives quality report | same fields | same |
| Futures and options sections of the derivatives quality report | same fields | `DerivativesDataCollector._calendar_metadata()` |
| Index collection result and `nifty_index_collection_quality.json` (including failure reports) | same fields | index collector's calendar |
| Historical save report | `calendar_id`, `calendar_verified`, `non_session_dates_with_candles`, `observed_dates_outside_calendar_coverage` | data cleaner report |
| `DataQualityReport` | same | data cleaner |
| Dataset audit and `prepare_ml_dataset` report (`nifty_ml_dataset_quality.json` when written by `main.py prepare`) | calendar metadata | the calendar used for the build |
| `V2FeatureResult` / `SessionContext` | `calendar_id`, `calendar_verified` | session context |

The raw CSVs keep their existing columns; the calendar identity is recorded in the metadata and reports, not in the candle files. [R] A future v2 dataset should store `calendar_id` and `structure_window` in its own metadata next to the feature-set version.

## 6. Tests and results

[M] `python -m unittest discover -s tests -t .`: **299 tests passed** (270 before this task plus 29 new). All 270 earlier tests still pass.

**Test change needed.** `tests/test_incremental_collection.py` runs its index-collector scenarios on a clock of 2026-12-10, which is outside the verified calendar's coverage. Those tests exercise checkpoint behaviour, not the calendar, so their helper now passes an explicit `TradingCalendar.weekday_rule()`. This is the only edit to an existing test; no assertion was weakened. The production default stays strict.

| Requested coverage | Tests in `tests/test_calendar_pipeline_integration.py` |
|---|---|
| Regular trading weekdays | `test_regular_trading_weekday`, `test_collection_status_classifies_every_date_kind` |
| NSE holidays | `test_nse_holiday_and_ordinary_weekend_are_not_collected` (Holi 2025-03-14 and weekends; next slot is Monday 09:20:10), index-collector refusal cases |
| Saturday 2025-02-01 | `test_saturday_special_session_is_collected` (slot order, collection, session type, missed slots), `test_saturday_special_session_is_collected_with_calendar_identity` (index candles saved), resume logic, audit and cleaner tests, `test_dataset_builder_records_calendar_id_and_keeps_saturday_rows`, v2 context test |
| Muhurat exclusion | `test_muhurat_session_is_not_collected`, index-collector refusal case, `test_v2_context_still_excludes_muhurat_with_the_default_calendar`, resume logic and audit cases |
| Dates outside coverage | `test_dates_after_coverage_are_not_collected_and_cannot_be_scheduled`, `test_cli_exit_codes_for_calendar_outcomes`, `test_dates_outside_coverage_are_never_skipped_as_complete`, `test_v2_after_coverage_remains_calendar_not_covered` |
| Scheduler behaviour | the scheduler tests above plus `test_unverified_calendar_blocks_collection`, `test_scheduler_accepts_a_shared_calendar_or_legacy_holidays_not_both`, `test_options_snapshot_command_is_gated_by_the_calendar` |
| Historical dataset-builder session selection | `test_resume_logic_uses_calendar_sessions`, `test_audit_selects_sessions_and_grids_from_the_calendar`, `test_audit_reports_missing_holiday_muhurat_and_uncovered_dates`, `test_cleaner_coverage_report_uses_the_calendar`, `test_historical_save_report_carries_calendar_identity` |
| Calendar ID propagation | `test_scheduler_quality_sections_and_results_record_the_calendar_id`, `test_derivatives_collector_metadata_and_explicit_calendar`, `test_v2_feature_row_carries_the_calendar_id`, index quality-file assertions, dataset and audit assertions |
| Missing and incomplete sessions | `test_missing_candles_are_reported_never_created` (the index collector saves only the received rows and reports the 09:20 gap), the audit and cleaner gap counts (a dropped candle on a regular, Saturday and Muhurat session), `test_resume_logic_uses_calendar_sessions` (partial Saturday is incomplete) |
| Resolver and shared dependency | `CalendarResolutionTests` (default, explicit sharing, mutual exclusion, `NSE_HOLIDAYS` ignored with a warning) |

Input frames are asserted unmodified in the audit test, and the dataset-builder test asserts that the raw CSV bytes are unchanged and that the output goes only to a temporary path.

## 7. Behaviour changes to be aware of

1. **Collection beyond 2026-01-02 is refused** until the calendar is extended (section 1).
2. **Default is fail-closed.** A component created without a calendar uses the verified project calendar; if it ever becomes unverified, every collection and the v2 context refuse.
3. **`NSE_HOLIDAYS` is ignored** (warning logged once). `holidays=` arguments remain as an explicit legacy override that builds an unverified weekday-rule calendar.
4. **Audit keys.** `audit_missing_intervals` no longer returns `configured_holidays`; it returns `calendar_holidays_in_range` and the calendar metadata. `missing_weekdays_not_in_holidays` keeps its name but now lists calendar sessions without candles. The existing `reports/nifty_ml_dataset_quality.json` was not regenerated, so it still shows the old keys.
5. **Exit codes.** `calendar_not_covered` and `unverified_calendar` return 1; `unsupported_session` returns 0.
6. **Saturday resume.** `fetch` now treats the Saturday special session as needing candles.

## 8. Unresolved limitations

1. **Live collection is blocked outside coverage.** The calendar ends at 2026-01-02, so the live scheduler and the index collector currently refuse. Extend the calendar from NSE's published lists (the 2026 holiday circular NSE/CMTR/71775 has been read) in a separate task. [R]
2. **`DerivativesDataCollector` is not gated.** It records calendar metadata only. Its range-based `fetch-futures` and the options snapshot called from code are not blocked by date; the scheduler, the index collector, the `collect-derivatives` command and the `snapshot-options` command are. Adding a hard gate there would change many existing tests that run on arbitrary dates. [R]
3. **Historical API range requests are not filtered by the calendar.** `HistoricalDataFetcher.fetch` still requests whole calendar-day windows; unwanted rows are not created, but responses are not pruned to sessions.
4. **Observed dates outside coverage are judged only by the standard grid.** The existing raw file extends beyond coverage, so the cleaner reports those dates but cannot verify missing sessions among them.
5. **Muhurat and shortened sessions are neither collected nor used in features.** Their calendar entries, hours and identity are recorded.
6. **`incremental.py` and `decision_alignment.py` assume the standard hours.** That is valid for every collectable session today; a future standard-grid session with different hours would need these updated.
7. **Older reports describe the earlier weekday rule** (for example `STAGE_1_1_SESSION_CONTEXT_IMPLEMENTATION.md`, `INDEX_PROSPECTIVE_COLLECTION_IMPLEMENTATION.md`, `CONTINUOUS_COLLECTION_READINESS.md`) and were left unchanged as historical records.
8. **No full-history verification.** The existing raw and processed data were not re-audited against the calendar in this task.

## 9. Confirmation

- No v2 dataset was created and no model was trained or evaluated.
- No validation or test partition was read, and no existing raw candle file or the processed dataset was opened or modified. The dataset-builder tests use synthetic candles written to temporary files.
- No Angel One or broker request was made; collector tests use a fake SDK, and the CLI tests patch the client factories.
- `.env` was not read or modified; `.env.example` and `README.md` were updated.
- No package was installed, the calendar coverage was not extended, and no feature formula or v1 artifact changed.
- Work stopped after implementation, this report and the tests; Stage 1.4 was not started.
