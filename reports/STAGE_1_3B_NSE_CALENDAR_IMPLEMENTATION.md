# Stage 1.3B: NSE trading-calendar implementation

Status: implemented and tested offline. No v2 dataset was generated, no model was trained or evaluated, no validation or test data was read, no broker or Angel One request was made, and `.env` was not read or modified.

Labels: **[M]** measured or read from code or test output. **[I]** interpretation. **[R]** recommendation.

## 1. Summary

- The project previously treated "trading day" as *a weekday that is not in `NSE_HOLIDAYS`* (empty by default). Saturday special sessions, Muhurat sessions and shortened sessions could not be expressed, and a Monday following a Saturday session silently used Friday as its previous session.
- The v2 session context now takes sessions from an explicit, versioned `TradingCalendar`. The previous session is the most recent *calendar session*, not the previous weekday. Special and shortened sessions are modelled with their own session type and are never skipped over.
- **Verification update (second pass).** The calendar was first shipped as `observed` (derived from candles) because NSE could not be reached. It has now been **verified against the five official NSE circulars** (section 2): all 14 holidays, the 2025-02-01 special session and the 2025-10-21 Muhurat session are `verified`, the source is `verified`, no entry remains unverified, and the Muhurat hours are recorded as 13:45–14:45 IST. Version `nse-verified-2024-12-09_2026-01-02-r2`, calendar ID `nse-verified-2024-12-09_2026-01-02-r2:c531174167a9` (previously `nse-observed-2024-12-09_2026-01-02-r1:05810070c435`). Coverage is unchanged and still ends at 2026-01-02.
- [M] On the training-only prefix, Monday 2025-02-03 now uses the Saturday 2025-02-01 session: prior-session levels (PDH 23632.45, PDL 23318.30, PDC 23495.30) and the overnight gap (−0.7489%) come from the Saturday session. Using Friday would have given a gap of −0.9115%.

## 2. Calendar source and verification

**Official sources.** NSE Capital Market Segment circulars, downloaded from `nsearchives.nseindia.com` on 2026-12-10. (The first attempt through the web-fetch tool timed out; the PDFs were then retrieved with `curl`, HTTP 200, and their text extracted with the locally installed PyMuPDF. No package was installed.) Each file's SHA-256 is stored in the calendar next to its reference.

| Circular | Date | Title | Used for | SHA-256 (first 16 hex) |
|---|---|---|---|---|
| NSE/CMTR/59722 (154/2023) | 2023-12-12 | Trading holidays for 2024 | 2024-12-09 → 2024-12-31: the only holiday is 2024-12-25 | `7157229ba94c179d` |
| NSE/CMTR/65587 (170/2024) | 2024-12-13 | Trading holidays for 2025 | All 2025 holidays; lists 2025-10-21 Diwali Laxmi Pujan with Muhurat trading | `1e0f85615fbbcde9` |
| NSE/CMTR/65729 (172/2024) | 2024-12-23 | Live Trading Session on February 01, 2025 (Union Budget) | Saturday 2025-02-01, normal market 09:15–15:30 | `84d12e29654e75f7` |
| NSE/CMTR/70319 (124/2025) | 2025-09-22 | Muhurat Trading session on account of Diwali | Tuesday 2025-10-21, normal market 13:45–14:45 | `19b7d88003cb05eb` |
| NSE/CMTR/71775 (172/2025) | 2025-12-12 | Trading holidays for 2026 | 2026-01-01 and 2026-01-02 are regular sessions (first 2026 holiday is 2026-01-26) | `aa97e0afc0ce3940` |

Full URLs, dates, titles and full hashes are in `config/nse_calendar.json` (`source.circulars`); every verified entry carries an `evidence` field naming its circular.

**Entry-by-entry comparison [M]** (parsed from the circular text and compared with the existing file):

| Entry | Official text | Result |
|---|---|---|
| 2024-12-25 | Christmas, Wednesday (59722, sr. 14) | verified |
| 2025-02-26 | Mahashivratri, Wednesday (65587) | verified |
| 2025-03-14 | Holi, Friday | verified |
| 2025-03-31 | Id-Ul-Fitr (Ramadan Eid), Monday | verified |
| 2025-04-10 | Shri Mahavir Jayanti, Thursday | verified |
| 2025-04-14 | Dr. Baba Saheb Ambedkar Jayanti, Monday | verified |
| 2025-04-18 | Good Friday, Friday | verified |
| 2025-05-01 | Maharashtra Day, Thursday | verified |
| 2025-08-15 | Independence Day, Friday | verified |
| 2025-08-27 | Ganesh Chaturthi, Wednesday | verified |
| 2025-10-02 | Mahatma Gandhi Jayanti/Dussehra, Thursday | verified |
| 2025-10-22 | Diwali-Balipratipada, Wednesday | verified |
| 2025-11-05 | Prakash Gurpurb Sri Guru Nanak Dev, Wednesday | verified |
| 2025-12-25 | Christmas, Thursday | verified |
| 2025-02-01 `special_full` | Saturday live session "as per the standard market timings"; Normal Market 09:15–15:30; pre-open 09:00–09:08 (65729) | verified, hours 09:15–15:30 |
| 2025-10-21 `muhurat` | Special live Muhurat session on Tuesday; Normal Market 13:45–14:45; pre-open 13:30–13:45 (70319). 65587 lists the date (Diwali Laxmi Pujan) as a holiday for regular trading with Muhurat trading | verified, hours set to 13:45–14:45 |

- The circulars list no other weekday holiday between 2024-12-09 and 2026-01-02, and none on 2026-01-01 or 2026-01-02. The calendar's 14 holidays plus the Muhurat date equal the official lists for that window, so **no entry was added, removed or inferred**. The 2025 list in 65587 has 14 rows; 13 are weekday holidays in the file and 2025-10-21 is modelled as the Muhurat session.
- Weekend holidays named in the circulars (for example 2025-06-07) need no entry because weekends are closed unless listed as special sessions. The only weekend session in evidence is 2025-02-01.
- **Muhurat schema.** The existing schema already supports explicit `open`/`close` for `muhurat`, so no structural change was needed. The expected candle grid is 12 stamps, 13:45 to 14:40.
- [M] Observation, not used for any calendar decision: the candle data for 2025-10-21 has 17 stamps (11:15, 11:40, 13:30, 13:35, 13:45–14:45), several of which fall outside the official normal-market window 13:45–14:45 (pre-open and stray stamps). The session remains refused for v2 regardless.

**What the verification covers.** Only the five circulars above. Later NSE circulars (revisions, cancellations, unscheduled sessions) were not checked, and this is stated in `source.verification_scope`. Dates after 2026-01-02 remain outside coverage.

**Loader hardening.** A `verified` source must list circulars (reference, ISO date, https URL, no duplicates), and every `verified` holiday or special session must cite one of them in `evidence`. Otherwise the file is rejected. A file cannot be marked verified without recorded evidence.

**Future extension [R].** To cover later dates, add the dates from the NSE circulars, cite the circular, bump `calendar_version` and extend `coverage`. Do not infer dates from validation or test candles.

## 3. Supported session types

| Type | Meaning | Grid | Used as v2 context / current session |
|---|---|---|---|
| `regular` | Weekday not listed as a holiday | 09:15–15:30, 75 candles | Yes |
| `special_full` | Full-length session on a non-standard day (for example a special Saturday) | Must be 09:15–15:30, 75 candles | Yes |
| `muhurat` | Muhurat trading | Explicit open/close, or unknown (null) | **No**: refused as `special_session` |
| `shortened` | Early close or similar | Explicit open/close required | **No** |
| `special` | Any other exceptional session | Optional | **No** |

- Closed dates are explicit: listed holidays and unlisted weekends. A weekend is a session only if it appears in `special_sessions`.
- Dates outside `coverage` are **unknown**: lookups return `unknown`, and the context is refused with `calendar_not_covered`. Nothing is assumed beyond the stated window.
- A non-standard session is never used as context and never skipped to reach an older one. The session after a Muhurat day is refused (`special_session`), because the immediately preceding session is not a standard-grid session. [I] This is conservative: skipping it would label an older session as "previous", which is exactly the mislabelling being removed.
- No candles are ever created. The grid of a session is used only to *validate* the candles that exist (`SessionSpec.expected_index`).

## 4. Rules and behaviour [M, from code]

1. **Calendar selection** (`build_session_context` / `build_v2_features`):
   - `calendar=`: an explicit `TradingCalendar` (preferred).
   - `holidays=` / `special_sessions=`: the legacy weekday rule, now built into an explicitly *unverified*, unbounded `weekday_rule` calendar (id `legacy-weekday-rule:<hash>`).
   - Neither: the project default (`config/nse_calendar.json`, or `NSE_CALENDAR_PATH`), loaded strict. Passing both `calendar` and the legacy arguments raises `ValueError`.
2. **Verification gate.** A strict calendar must be `verified` (source and every entry). Otherwise the context is refused with `unverified_calendar` and the message states how many entries are unverified. `TradingCalendar.from_file(path, require_verified=False)` explicitly allows analysis on an unverified calendar; results then carry `calendar_verified=False`.
3. **Current session.** Must be a calendar session with a standard grid (`non_trading_day`, `calendar_not_covered` or `special_session` otherwise). Candles must run from the session open to the decision candle with no gap, duplicate or disorder (as before).
4. **Previous sessions.** Each is `calendar.previous_session(cursor)`: the most recent calendar session, scanning backwards over closed days. If the scan leaves coverage the result is `calendar_not_covered`. The calendar-gap limit (`max_gap_days`) is unchanged. Each prior session must match its own expected grid exactly (`session_incomplete`, `duplicate_or_unordered`, `insufficient_history`, `special_session` as before).
5. **Unlisted-session guard (new).** If candles exist on any date from the oldest chosen session onward that the calendar marks as closed, the context is refused with `unlisted_session_data`. It is the safeguard for a *missing special-session calendar entry*: the data would otherwise be silently ignored and the wrong session used as "previous". The guard applies to the legacy rule as well.
6. **Identity.** `TradingCalendar.calendar_id` = `<calendar_version>:<first 12 hex of SHA-256 of the canonical JSON>`. `SessionContext` now carries `calendar_id` and `calendar_verified`; `V2FeatureResult.session_context` exposes them, so a training row or a live row can record the calendar that produced it.
7. **Loader validation.** The file is rejected (`CalendarError`) for: wrong exchange, timezone or regular hours; missing version; reversed coverage; invalid dates, times (must be on a 5-minute boundary) or statuses; duplicate holiday or special dates; dates out of ascending order; a date listed as both holiday and special session; weekend holidays; entries outside coverage; `special_full` outside 09:15–15:30; `shortened` without explicit times; open not before close; a `verified` source without listed circulars (each needs a reference, ISO date and https URL; no duplicates); a `verified` entry without an `evidence` reference to a listed circular.
8. **Downstream effect.** `prior_session_levels` and `stitch_overnight` operate on the chosen context, so PDH, PDL, PDC and the overnight gap follow the calendar automatically. v2 feature formulas are unchanged.

## 5. Files changed

| File | Change |
|---|---|
| `src/utils/trading_calendar.py` | **New (first pass).** `TradingCalendar`, `SessionSpec`, `CalendarError`, `derive_observed_calendar`, `load_default_calendar`. **Second pass:** circular and evidence validation for `verified` calendars |
| `config/nse_calendar.json` | **New (first pass, observed).** **Second pass:** version `nse-verified-2024-12-09_2026-01-02-r2`; source and all 16 entries `verified` with circular references, dates, URLs, hashes and per-entry evidence; Muhurat hours 13:45–14:45. Coverage unchanged |
| `config/settings.py` | Added `nse_calendar_path` (env `NSE_CALENDAR_PATH`) and `nse_calendar_file` property |
| `src/features/session_context.py` | Calendar-driven sessions; new reason codes `calendar_not_covered`, `unverified_calendar`, `unlisted_session_data`; `calendar_id` / `calendar_verified` on `SessionContext`; new `calendar=` argument. Legacy helpers `parse_dates`, `is_trading_day`, `previous_trading_day` remain but are no longer used by the context |
| `src/features/feature_builder_v2.py` | Keyword-only `calendar=` argument passed through |
| `.env.example` | Documented `NSE_CALENDAR_PATH` (no secrets; `.env` untouched) |
| `tests/test_trading_calendar.py` | **New (24 tests), extended in the second pass to 30 tests** |
| `reports/STAGE_1_3B_NSE_CALENDAR_IMPLEMENTATION.md` | This report |

Not changed: v1 `FeatureBuilder`, `candle_features.py`, `market_structure.py`, `technical_indicators.py`, the Stage 0 gate, the model, the 75-feature schema, raw candles, the processed dataset, and the collectors and scheduler (`derivatives_scheduler.py`, `index_data.py`, `historical_data.py`, `data_cleaner.py`, `dataset_builder.py`), which keep the weekday rule. [M] SHA-256 prefixes match the earlier recorded values: model `93B02124`, schema `D72300C8`, dataset `7E61143C`, raw `599578BC`, and the v1 modules. A modification-time check after the second pass showed only the files listed above changed.

## 6. Tests

[M] `python -m unittest discover -s tests -t .`: **270 tests passed** (240 before Stage 1.3B plus 30 in `tests/test_trading_calendar.py`). All existing session-context and v2 builder tests pass unchanged on the legacy path.

**Second-pass tests (verification):**

| Required check | Test |
|---|---|
| All existing entries verified, source metadata and circular references, dates, URLs | `test_project_calendar_file_is_verified_with_official_evidence` (every entry `verified` with evidence in the official circulars; references, dates and URLs equal the five circulars; SHA-256 recorded; `unverified_entries()` is empty) |
| Holidays equal the official lists | `test_project_calendar_holidays_equal_the_official_lists` (the 14 weekday holidays; 2025-10-21 is not a holiday; evidence 59722 for 2024, 65587 for 2025; 2026-01-01 and 2026-01-02 are regular sessions) |
| 2025-02-01 special session | `test_special_saturday_session_is_represented_per_circular_65729` (`special_full`, 09:15–15:30, 75-candle grid, Sunday closed, previous session of 2025-02-03 is 2025-02-01; end to end with the project calendar and synthetic candles) |
| 2025-10-21 Muhurat hours | `test_muhurat_session_hours_are_13_45_to_14_45_per_circular_70319` (13:45–14:45, 12-stamp grid 13:45–14:40, not a standard grid, the next day is a holiday) |
| Muhurat excluded from v2 context | `test_muhurat_stays_out_of_context_and_is_never_skipped_with_the_project_calendar` (with complete regular sessions before it, the session after Muhurat is `special_session`; the current Muhurat session is refused; `build_v2_features` refuses) |
| Dates after 2026-01-02 | `test_dates_after_the_coverage_end_remain_not_covered` (lookup `unknown` for 2026-01-03, 01-05, 01-26, 02-02; decisions on 2026-01-05 refused as `calendar_not_covered` in both the context and the feature builder; 2026-01-02 itself is covered) |
| Identity changes with content or version | `test_calendar_identity_changes_with_content_and_version` (differs from the previous observed ID; changes with a version bump, an edited close time, a removed holiday and a status change; unchanged by key order) |
| Evidence rules | New cases in `test_malformed_calendars_are_rejected`: verified source without circulars, circular without reference, non-https URL, bad date, duplicate circular, verified holiday or special without evidence, evidence not listed |

**First-pass tests** (still passing): the mapping below.

Mapping to the requested cases (new file `tests/test_trading_calendar.py`, synthetic candles unless stated):

| Requested case | Test |
|---|---|
| Friday followed by a normal Monday | `test_friday_followed_by_a_normal_monday`, `test_friday_to_monday_without_special_sessions_uses_friday` |
| Saturday special session followed by Monday | `test_saturday_special_session_followed_by_monday`, `test_saturday_can_itself_be_a_decision_session` |
| Regular exchange holiday | `test_regular_holiday_is_skipped_and_holiday_candles_are_refused`, `test_previous_session_is_the_calendar_session_not_the_previous_weekday` |
| Muhurat session | `test_muhurat_session_is_never_context_and_never_skipped`, `test_session_after_muhurat_is_refused_by_the_feature_builder` |
| Shortened session | `test_shortened_session_is_refused_without_fabricating_candles`, `test_expected_grids_do_not_fabricate_candles` |
| Missing special-session calendar entry | `test_missing_special_session_entry_is_refused_not_mislabelled`, `test_weekday_only_rule_cannot_silently_use_friday` |
| Duplicate session date | Calendar: `test_malformed_calendars_are_rejected` (duplicate holiday, duplicate special, date both holiday and special). Candles: `test_duplicate_and_misordered_candles_are_refused` |
| Incorrect session ordering | Calendar: unsorted holiday and special lists in `test_malformed_calendars_are_rejected`. Candles: misordered prior session in `test_duplicate_and_misordered_candles_are_refused` |
| Previous-session PDH, PDL, PDC | `test_previous_session_levels_and_gap_come_from_the_saturday_session` |
| Overnight gap calculation | Same test (gap and stitch shift against the Saturday close; the Friday level is asserted different) |
| Verification, coverage, identity | `test_unverified_calendar_is_refused_unless_explicitly_allowed` (an unverified calendar is still refused; the verified project calendar is accepted), `test_verification_requires_source_and_every_entry`, `test_coverage_limits_are_enforced`, `test_dates_outside_coverage_are_unknown_never_assumed`, `test_calendar_id_is_reproducible_and_content_sensitive`, `test_calendar_and_legacy_arguments_are_mutually_exclusive` |
| Observed-data candidates | `test_derive_observed_calendar_lists_candidates_only` |

Each malformed-calendar case asserts its specific error message, so a case cannot pass for an unrelated reason. (This caught a fixture problem during the second pass: appended test entries lacked evidence and failed the new evidence check instead of the intended one, and they were corrected.)

### Real-data check (training-only prefix, probe script, not part of the suite)

[M] Run in the first pass, when the calendar was still `observed` and loaded with `require_verified=False`. The calendar's dates and special sessions are unchanged by verification, so the session logic and results are unchanged. 267 session days with candles inside the calendar coverage were evaluated at 09:15, comparing the legacy weekday rule (with holidays inferred from the data) and the project calendar:

| | Legacy weekday rule | Project calendar |
|---|---|---|
| available | 259 | **262** |
| `non_trading_day` | 1 (the Saturday) | 0 |
| `unlisted_session_data` | 2 (2025-02-03, 2025-02-04) | 0 |
| `special_session` | 0 | 2 (2025-10-23, 2025-10-24; the two days after the Muhurat day) |
| `session_incomplete` | 2 (same two days) | 0 |
| `calendar_not_covered` | 0 | 2 (2024-12-09, 2024-12-10; the first two days of coverage) |
| `insufficient_history` | 2 (same first two days) | 0 |
| `no_current_candles` | 1 | 1 |

Days whose chain differs: 2025-02-01 (Saturday now a valid session with context 2025-01-30, 2025-01-31), 2025-02-03 (context 2025-01-31, **2025-02-01**), 2025-02-04 (context **2025-02-01**, 2025-02-03). For 2025-02-03 09:20: prior-session levels PDH 23632.45, PDL 23318.30, PDC 23495.30 equal the Saturday values (Friday: 23546.8 / 23277.4 / 23533.85); Monday's open was 23319.35, giving a gap of −0.7489% from the Saturday close against −0.9115% from the Friday close. Under the legacy weekday rule the same Monday is now refused (`unlisted_session_data`) instead of being silently mislabelled.

## 7. Unresolved limitations

1. **Verified only against five circulars.** All 16 entries are verified, and none remains unverified, but the verification covers only the listed circulars. Later NSE circulars (revisions, cancellations, unscheduled sessions) were not checked. The statement is recorded in `source.verification_scope`.
2. **Coverage is 2024-12-09 to 2026-01-02.** Anything later (including all validation and test dates and live inference) is `calendar_not_covered` until the calendar is extended from NSE's published lists. The 2026 circular (NSE/CMTR/71775) has been read and could support an extension, but the extension was deliberately not made in this task. The first two sessions of coverage cannot form a context.
3. **Muhurat and shortened sessions are only identified and refused.** The Muhurat hours (13:45–14:45) are now official, but v2 features are not defined for such sessions, so they stay out of context and are never skipped.
4. **Two sessions after a Muhurat day are lost.** The next two sessions after a non-standard session are refused. This is conservative and cost 2 days in the prefix (the same two days the legacy rule lost, now with a precise reason).
5. **No early-close session is in the coverage.** That type is exercised only by synthetic tests.
6. **Other components still use the weekday rule.** The scheduler, collectors, `data_cleaner.py` and `dataset_builder.py` read `NSE_HOLIDAYS` and treat weekends as closed, so they would not collect a Saturday special session. Aligning them is a separate change and was out of scope.
7. **Legacy callers now refuse more, not less.** Any caller using `holidays=` with candles on a date the weekday rule treats as closed (for example a Saturday session) now gets `unlisted_session_data` instead of a wrong "previous" session. This is the intended behaviour.
8. **Saturday sessions change one feature's range.** `day_of_week` becomes 5 on a Saturday session; the v2 feature definitions themselves are unchanged and the feature-set version was not bumped. Datasets should record `calendar_id` next to the feature-set version.
9. **Stale reports.** `STAGE_1_1_SESSION_CONTEXT_IMPLEMENTATION.md` (weekday rule), the Stage 1.3A validation and market-structure reports (calendar findings, the Saturday risk) describe the earlier behaviour. Their calendar-dependent measurements should be re-run now that the calendar is verified.
10. **The default calendar is now verified.** Unlike the first pass, a call without `calendar=` or `holidays=` no longer refuses with `unverified_calendar`; it uses the verified project calendar (inside its coverage). The refusal path remains for any unverified calendar.

## 8. Confirmation

- No v2 dataset was created and no model was trained or evaluated.
- Only the first 20,000 raw rows, asserted to end before 2026-04-22 14:15 IST, were opened (first pass, read-only). The verification pass read no candle data at all: only the five NSE circulars. No validation or test data was read.
- No broker or Angel One request was made. The only network access was downloading the five public NSE circular PDFs from `nsearchives.nseindia.com` (saved in the session folder, outside the project), after earlier fetches of public pages had timed out.
- `.env` was not read or modified (only `.env.example` gained a documented optional setting in the first pass). No package was installed; PyMuPDF was already present.
- The v1 builder, the 75-feature schema, the model, raw candles and the processed dataset are unchanged (hashes above). No collector, scheduler or dataset-builder file was changed. Probe scripts and the PDFs are in the session folder and are not project files.
