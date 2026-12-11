# Stage 3.0: V2 offline dataset readiness

## Final decision: BLOCKED

The local candles and feature code provide a promising **conditional research
baseline**, but they do not establish point-in-time NIFTY candle semantics,
actual historical availability or revision history. The verified calendar
does not cover most of 2026, and the required provenance-preserving dataset
writer and policy integration are not established. Therefore neither a
controlled V2 dataset nor a limited research dataset is approved for
generation on the present evidence.

An explicitly hypothetical, restricted research experiment could be
considered later under the assumptions and approvals in section 7. It would
not establish live feasibility, historical point-in-time correctness or
model performance. No dataset was generated in this assessment.

## 1. Raw candle coverage and quality

A read-only standard-library scan of
[`data/raw/nifty_5min.csv`](../data/raw/nifty_5min.csv) counted all records;
it did not import project modules or create features or labels. The file
SHA-256 was
`599578bc396c24254be92d0de2d294c125fe55616001860233ea08be94cada79`
both before and after the scan. This identifies the **local CSV bytes**, not
the original provider HTTP responses or a point-in-time data version.

| Check | Observation |
|---|---|
| Schema | `timestamp`, `open`, `high`, `low`, `close`, `volume`; no recorded arrival, first-publication time, revision time, response hash or instrument/series provenance column. |
| Coverage | **36,769 rows**, 494 observed dates, from **2024-12-09 09:15** through **2026-12-04 15:25**, inclusive, as stored with `+05:30` offset. |
| Timestamp integrity | All 36,769 parsed with `+05:30`; zero duplicate instants and zero descending adjacent pairs. No malformed or timezone-naive timestamps were found. |
| OHLC | Zero missing, nonnumeric, nonfinite or nonpositive OHLC cells; zero rows with invalid high/low relationships. |
| Volume | All **36,769 values are explicitly zero**; none is missing, negative, nonfinite or nonnumeric. Zero is not evidence that missing volume should be imputed, nor is its economic meaning for this index established. |
| Inside calendar coverage | 19,967 rows on 267 observed dates. All 266 standard-grid sessions in the loaded calendar have exactly the expected 75 ordered stamps and valid OHLC; no calendar-standard session is wholly missing and no covered closed date has rows. The remaining date is the unsupported Muhurat session described below. |
| Outside calendar coverage | **16,802 rows on 227 observed dates**, 2026-01-05 through 2026-12-04. These dates are unknown to the current calendar; counts do not certify sessions or establish whether entire sessions are missing. |

These are structural checks on the present CSV. A full grid and valid prices
do not establish vendor bar boundaries, finality, original response
provenance, missing underlying index updates or whether an index value was
subsequently revised. The stored offset reflects the CSV as processed by the
project; it is not proof of the original vendor timestamp convention.

The earlier
[`nifty_historical_quality.json`](nifty_historical_quality.json) reports
146 duplicates removed during a prior download/merge; the present file scan
finds **zero** duplicate timestamps. The prior quality report's list named
`missing_trading_sessions` includes exchange holidays, so it must not be
interpreted as a verified list of missing sessions. Its reported 281 missing
intervals also uses a standard-day comparison for special sessions; it is
not proof that those special-session slots were actually missing.

### Notable observed gaps

* The calendar identifies **2025-10-21** as Muhurat, not a standard context
  session. The CSV has 17 rows from 11:15 to 14:45; all 12 stamps on the
  calendar's 13:45-14:45 half-open five-minute grid are present, plus five
  stamps outside that grid. Their meaning is not established by this scan.
  The session is excluded, not repaired or treated as a regular day.
* The 2025-02-01 `special_full` Saturday has 75 rows matching the standard
  grid and is eligible for calendar-based context if all other gates pass.
* From **2026-08-03 through 2026-12-04**, excluding the individually
  documented 2026-11-08 Muhurat date, the CSV has rows on **85 observed
  dates**: 10 have 74 rows and 75 have 73. The 15:20 stamp is absent on all
  85, and the 15:15 stamp is absent on 75; 15:25 is present on all 85.
  These are comparisons to the project's standard start-stamp grid, **not**
  proof of what the feed should have supplied, an exhaustive calendar, a
  vendor fault, or proof that CAS caused the pattern. All 85 dates are
  outside the production calendar's coverage.
* If a future verified calendar confirms standard sessions on affected
  dates, these incomplete grids cannot qualify as complete prior sessions
  under the current V2 context policy. An intraday missing successor also
  makes the relevant decision/label pair unusable. Do not synthesize it or
  substitute a prior complete session.

## 2. Calendar and context coverage

The loaded calendar configuration is
[`config/nse_calendar.json`](../config/nse_calendar.json), with computed ID
`nse-verified-2024-12-09_2026-01-02-r2:c531174167a9` and inclusive coverage
**2024-12-09 through 2026-01-02**. Its source and entries are marked
`verified`; the configuration itself states that later revisions,
cancellations and unscheduled sessions were not checked. This status is
limited to its stated evidence scope, not proof of an exhaustive exchange
history. Outside coverage, including 2026-01-03 onward, the calendar returns
unknown; ordinary weekday patterns and observed candles cannot extend it.

[`session_context.py`](../src/features/session_context.py) defaults to
**two immediately preceding calendar sessions**, each complete on the
75-candle standard grid, plus today's uninterrupted prefix through the
decision candle. Its maximum gap is five calendar days. OHLC must be
positive and finite with valid relationships. It does not sort, fill or
skip an unsupported previous session. Muhurat, shortened and other
nonstandard sessions are unsupported; full special sessions with a standard
grid are allowed. A covered closed date with candles in the relevant context
also causes refusal.

Independent structural counting using those calendar/context rules, the
stored CSV timestamps and the default two-session/five-day policy finds:

| Current standard-grid day | Count | Reason |
|---|---:|---|
| Full current day and two structurally complete prior sessions | **262** | Conditional candidates, 2024-12-11 through 2026-01-02. |
| First two covered days, 2024-12-09 and 2024-12-10 | **2** | Earlier required session(s) lie outside coverage. |
| 2025-10-23 and 2025-10-24 | **2** | The strict predecessor chain includes unsupported 2025-10-21 Muhurat. |
| 2025-10-21 | **1** | Unsupported current Muhurat session, counted separately from the 266 standard-grid days. |

These are **session-level structural counts**, not generated feature rows,
labels or an assurance of recorded availability. Historical time assumptions,
vendor semantics, decision-time and target checks must still pass.

## 3. Feature requirements and what is conditionally computable

[`feature_builder_v2.py`](../src/features/feature_builder_v2.py) defines
`v2_session_context_structure_c` with **60** registered features. Its
one-decision builder first checks availability and session context, then
uses the two prior complete sessions and only the current prefix through the
decision. It additively stitches prior sessions to the next open for
cross-session indicators while retaining today's raw prices. Its masks
distinguish unavailable values from zero.

| Feature family | Structural readiness given valid causal input and prior context |
|---|---|
| Session clock, overnight gap, candle geometry/direction and runs | Available from the opening bar, subject to valid prices and a valid previous close. |
| Returns, EMA, MACD, RSI, ATR, ADX, Bollinger and 12/36-bar rolling extremes | Computable from the stitched history once the individual registry and finite-value requirements are met. Some values can remain unavailable for degenerate inputs. |
| Inside/engulfing patterns, bar-to-bar highs/lows, prior-level breaks | Need a contiguous preceding bar **within the same session**; unavailable at the open. |
| BOS, CHoCH, trend and liquidity sweeps | Default structure window is 12 **previous** contiguous same-session bars plus the current one: earliest standard-grid stamp **10:15**. A six-bar configuration is a separate experiment, not the baseline. |
| Previous-session high/low/close distances, range and sweeps | Use raw levels from the immediately preceding complete session. Invalid or zero-range levels make reference features unavailable. |

The prior [Stage 1.4 audit](STAGE_1_4_V2_FINAL_FEATURE_AUDIT.md) reported
44 available features at the opening stamp, 53 at 09:20, and 60 at 10:15
for its specified in-memory historical sample; those are prior conditional
sample findings, not measurements rerun here or guarantees for every row.
The default 60-feature registry contains no volume feature. Zero index
volume cannot support volume-dependent features or be interpreted as
missing without independent evidence.

**Safe** here means the formulas and input-selection rules can be causal
under verified time/series assumptions; it does **not** certify these
particular historical values as point-in-time safe. The lower-level
`compute_v2_feature_frame` alone does not enforce session or availability
gates and must not be used as a shortcut.

## 4. Timestamp, availability and provenance blockers

* The project treats timestamps as five-minute **start stamps** and the
  09:15-15:25 sequence as a 09:15-15:30 session. The existing fetcher
  localizes naive timestamps to IST or converts aware timestamps; neither
  operation proves the vendor's start/end convention, bar-boundary
  inclusivity or exact NIFTY index series. The
  [Stage 1.8 vendor audit](STAGE_1_8_ANGEL_ONE_CANDLE_CAS_AUDIT.md) did not
  establish those semantics, historical revisions, publication delay or
  CAS handling.
* [`AvailabilityPolicy`](../src/features/availability.py) defaults to
  `recorded`. The CSV has no `data_available_at`, so the default V2 feature
  builder refuses it. Explicit `historical_assume_close` plus a chosen
  nonnegative delay simulates readiness; it does **not** recover actual
  arrival, publication, revision or finality. Recorded values, when
  supplied, take precedence and missing values are not silently assumed.
* `Candle` and the Angel adapter are not integrated into a usable
  provenance-preserving fetch path. The provider-neutral layer requires
  verified timestamp semantics; the Angel adapter currently reports native
  capability as `UNKNOWN` and refuses fetch. Angel documentation describing
  a five-minute request is narrower than proof of a complete, timely,
  point-in-time series. Samco native five-minute NIFTY support remains
  `NOT_CONFIRMED` ([Stage 2.0](STAGE_2_0_SAMCO_FIVE_MINUTE_VERIFICATION.md)).
* Existing CSV contents were produced from decoded and transformed responses;
  original response bytes and retrieval times cannot be recreated from the
  local file. Stages [2.4](STAGE_2_4_ANGEL_ONE_RAW_PROVENANCE.md) and
  [2.5](STAGE_2_5_ANGEL_ONE_TRANSPORT_INTEGRATION.md) provide offline capture
  primitives for future responses only. Authentication and cross-process
  quota readiness remain blocked
  ([Stage 2.8](STAGE_2_8_AUTH_AND_RATE_LIMIT_READINESS.md)); they are not
  reasons to bypass offline data-semantic gates.
* The exchange's CAS regime and actual versus indicative index series differ
  across 2026; whether Angel's candles reflect these or later revisions is
  unknown. Even pre-CAS rows do not become verified merely by excluding
  later dates. A quarantined last bar also compromises prior close,
  high/low references and stitched context for dependent days; do not
  truncate or replace the required prior session to evade that dependency.

## 5. Target and decision alignment

[`TargetGenerator`](../src/labeling/target_generator.py) uses the return
`close[t+1] / close[t] - 1` for the **exact** five-minute successor.
Configured threshold equality belongs to SIDEWAYS; below the negative
threshold is DOWN (0), above the positive threshold is UP (2), and between
them inclusive is SIDEWAYS (1). The source default is `0.0002`; the effective
environment-backed setting was not read and must be recorded explicitly by
any future job.

[`build_decision_table`](../src/features/decision_alignment.py) additionally
requires the two stamps to lie in the same regular session, finite positive
current and target closes, and a decision before target close or known target
availability. Its target availability remains missing when actual recorded
availability is missing; a simulated historical decision time is not a
recorded arrival. Under the project's **unverified start-stamp assumption**,
15:20 can target 15:25, which closes at 15:30; 15:25 has no
same-session successor. The feature builder alone does not label rows, and
the decision table alone does not enforce the exchange calendar, full prior
context, timestamp semantics or point-in-time integrity. A future dataset
job must combine all gates and prevent the target from entering features.

## 6. V1 and existing reports

Read-only V1 metadata in
[`nifty_feature_schema.json`](../models/nifty_feature_schema.json),
[`nifty_training_config.json`](../models/nifty_training_config.json) and
[`nifty_ml_dataset_quality.json`](nifty_ml_dataset_quality.json) describes a
75-feature V1 schema, three-class mapping and 12,055 reported usable samples.
The current V2 registry has 60 different features; the V1 model/schema
cannot be assumed compatible with V2. These are stored metadata claims,
not a fresh model evaluation or a validation of dataset contents.

Stages 1.4-1.9 and 2.0/2.2-2.8 were consulted; no Stage 2.1 report was
identified in the reports directory. The earlier reports document the
calendar, CAS, vendor, provider/provenance and transport blockers summarized
above. Searching the project `src` and `main.py` found the V2 builder and
decision-table definitions but no established integrated V2 dataset
generation call path. The Stage 1.5 metadata design is not itself a
dataset writer.

## 7. Could a limited research dataset be considered later?

**Not cleared now.** A proposal restricted to the verified-calendar,
structurally eligible portion could be reviewed as a **hypothetical** research
artifact only after explicit project approval of the remaining assumptions
and data-use risks. At minimum:

1. Establish an approved NIFTY series and timestamp/boundary definition,
   revision policy and treatment of historical values without original
   responses. If these cannot be verified, explicitly classify the result as
   assumption-dependent and do not call it point-in-time or production safe;
   this report does not waive the existing fail-closed policy.
2. Obtain approval for a fixed historical close-plus-delay simulation and
   document that actual availability is unknown. Use only a verified
   calendar with its strict prior-session rules and retain all causal
   availability masks. Do not assert that even pre-August rows are inherently
   unaffected by auctions, revisions or index-series ambiguity.
3. Implement and independently test a separate controlled generator that
   enforces context, decisions, exact successor labels, session boundaries,
   source lineage and partition isolation together. Do not weaken the
   provider capability gate or alter V1 paths. Include explicit source-file
   hashes, calendar ID/coverage, feature version/window, availability and
   decision policies, label threshold, generation timestamp and code snapshot
   or revision. Persist recorded and assumed times separately.
4. Predeclare training/validation/test boundaries and prevent feature or
   label leakage across them. Assess selection bias from excluded dates and
   missing late-day bars. Keep held-out data untouched until a separately
   authorized evaluation.
5. Resolve or deliberately exclude uncovered sessions and dependent contexts;
   never infer sessions, fill missing candles/volume, skip an unsupported
   prior session, or infer vendor semantics from observed prices.

The 262 structural candidates above are a starting point for such a
proposal, **not** authorization or a count of approved dataset samples.
Production use additionally requires independently verified vendor
semantics, complete relevant exchange evidence, approved arrival/revision
and CAS policies, and secure provenance.

## 8. Verification and scope

The raw-file scan used Python's standard library only and reported aggregates;
it neither generated nor wrote a dataset. The calendar ID was independently
derived from the JSON content in the scan. No project modules were executed:
the settings module loads `.env` and the logger can write files. No tests
were run, and prior-stage test results were not rerun or represented as new
results.

The entire raw CSV was read as requested, including dates that overlap V1's
historical validation/test time periods; the processed V1 dataset, model
binary and actual V1 validation/test partitions were not opened. Only V1
metadata and prior reports were inspected. No network/broker call, credential
or `.env` access, package installation, training, production-code change,
calendar change, raw-data modification or V1 artifact modification occurred.
