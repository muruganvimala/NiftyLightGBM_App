# Stage 1.5: dataset readiness

## Decision

**Not cleared for V2 dataset generation.** The availability, input-validation,
alignment and prospective derivatives gates below are implemented and tested.
Calendar coverage still ends on 2026-01-02; extending it through 2026-12-10
requires further official exchange evidence. No V2 dataset was generated and
no model was trained or evaluated.

## 1. Calendar coverage and evidence

The entire inclusive interval **2026-01-03 through 2026-12-10** is outside the
current verified calendar. It remains `calendar_not_covered`, including dates
that might ordinarily be weekdays or weekends. The unchanged calendar ID is
`nse-verified-2024-12-09_2026-01-02-r2:c531174167a9`.
The version and ID were not artificially bumped because no supported extension
was established.

The previously retrieved official NSE Capital Market holiday circular
[NSE/CMTR/71775, 12 December 2025](https://nsearchives.nseindia.com/content/circulars/CMTR71775.pdf)
lists these weekday holidays within the requested interval: Jan 26; Mar 3,
26 and 31; Apr 3 and 14; May 1 and 28; Jun 26; Sep 14; Oct 2 and 20;
Nov 10 and 24. It also lists Feb 15, Mar 21 and Aug 15 as weekend holidays,
and states that Muhurat trading will take place on Sunday Nov 8, with hours
to be notified separately. Dec 25 is listed but lies outside the requested
end date. These are evidence, not calendar additions.

Search results pointed to NSE/CMTR/72349 (February 1 live budget session) and
NSE/CMTR/76941 (November 8 Muhurat session), but their official documents could
not be retrieved: direct official downloads timed out. Search snippets were
not treated as proof of session hours or completeness, and mock sessions
were not treated as live sessions. The holiday circular alone does not
establish that no other later changes or exceptional sessions exist.
Official special-session circulars and a sufficiently complete revision check
are still needed before extending coverage, changing the version and deriving a
new ID. No sessions were inferred from candle data.

## 2. Availability and decision policy

`AvailabilityPolicy` defaults to `recorded`. In this mode the V2 feature
builder requires actual `data_available_at` metadata; absent metadata is
explicitly refused, missing per-row values are not substituted, and recorded
timestamps before the candle close are rejected. Live callers must pass the
actual decision time when it differs from candle close. The builder filters
out any candle unavailable at that time. A decision at or after the following
candle's close is refused.

For historical candles without arrival timestamps, callers may explicitly use
`AvailabilityPolicy("historical_assume_close", pd.Timedelta(...))`. This
simulates readiness at candle close plus a non-negative fixed delay; it does
not assert that historical arrival times are known. With no explicit decision
time the feature builder uses that simulated readiness as its decision time.
If recorded metadata is present, even in historical mode, recorded values
take precedence and missing values stay missing. A data source lacking
timestamps must not be presented as live recorded data.

`build_decision_table` keeps `index_available_at` and `target_available_at`
as actual recorded values or missing, and records the index availability
basis separately. `decision_time_*` is the recorded-source decision time or
the simulated historical decision time, not an actual arrival timestamp.
`target_candle_close_time` is the scheduled close of the exact successor;
its recorded arrival can be later or unknown. The label is retrospective and
must never be treated as known at decision time. Historical simulation is an
assumption about readiness, not proof of achievable live execution.

## 3. OHLC and target validation

The V2 session-context boundary refuses selected current and prior-session
rows unless all OHLC values are numeric, finite, positive and satisfy high
at least open and close, low at most open and close, and high at least low.
Rows are not repaired. For decision tables with any supplied open/high/low
columns, the complete OHLC set is required and validated, including successor
rows. The existing close-only decision-table interface remains supported;
non-finite or non-positive current/target closes make labels unusable.

The target remains `close[t+1] / close[t] - 1`: below negative threshold is
DOWN (0), within the inclusive thresholds is SIDEWAYS (1), and above the
positive threshold is UP (2). The default threshold is 0.0002, subject to
configuration. Labels require an exact five-minute successor in the same
regular session with valid positive finite closes. Missing intervals, overnight
boundaries and after-close successors are excluded. Decision tiers are unusable
at or after target close or if the next candle is already available. These
decision-table checks must be combined with the verified calendar and V2
session-context gates; the decision table alone is not an exchange calendar.

## 4. Derivatives collection gate

Direct live option snapshots and futures requests that include the current IST
date now check the shared verified calendar before storage validation,
instrument resolution or broker requests. Explicit prospective futures
collection must target exactly the current IST date; future-dated ranges are
rejected. Holidays, weekends, unsupported Muhurat/short sessions, unverified
calendars and uncovered dates fail closed. The supported 2025-02-01 full
Saturday session passes the calendar gate. CLI futures and options checks
occur before opening an authenticated client, and scheduled collection shares
the same calendar instance with both collectors.

Historical futures requests wholly before the current IST date retain their
existing range behavior; the new prospective gate does not certify their
calendar dates or returned candles. This distinction must be addressed by any
future historical derivatives dataset pipeline. The calendar gate checks a
session date, not whether the current clock time is within market hours;
the scheduler separately enforces its collection schedule.

## 5. Required future dataset metadata

Before any V2 generation, the future dataset builder must persist at least:

| Field | Required contents |
|---|---|
| `calendar_id`, `calendar_verified` | Exact content-derived ID and verified status; record the coverage and refuse uncovered/unsupported sessions. |
| `feature_set_version`, `structure_window` | `v2_session_context_structure_c` and the actual window, normally 12. |
| `historical_availability_policy` | Mode and delay, with an explicit statement that simulated times are not observed arrivals. |
| `decision_time_policy` | Session hours, each source's maximum delay/age and options wait, tier, supersession rule and timestamp timezone. |
| `target_definition`, `target_threshold` | Exact five-minute same-session close-to-close formula, class mapping and effective threshold. |
| `dataset_generation_timestamp` | Actual timezone-aware generation time, not an assumed historical arrival. |
| `source_data_identifiers` | Source, immutable file/content hashes, covered interval, and identifiers for each input; do not include credentials. |
| `code_revision` | Commit identifier if available; otherwise explicitly unavailable and record a reproducible source snapshot/hash. This workspace is not a Git repository. |

This is a metadata design, not an implementation of a V2 dataset writer.
The eventual writer must retain per-feature availability masks, preserve
recorded versus simulated timing, and explicitly enforce partition boundaries.

## 6. Changes and tests

Changed production files: `src/features/availability.py` (new shared policy),
`src/features/feature_builder_v2.py`, `src/features/decision_alignment.py`,
`src/features/session_context.py`, `src/angel/derivatives_data.py` and
`main.py`. Synthetic tests were updated in `tests/test_feature_builder_v2.py`,
`tests/test_decision_alignment.py`, `tests/test_session_context.py`,
`tests/test_trading_calendar.py`, `tests/test_calendar_pipeline_integration.py`,
`tests/test_incremental_collection.py` and `tests/test_pipeline.py`.
Tests needing dates outside the real calendar use clearly synthetic calendars;
they do not extend production calendar coverage.

The full offline command `python -m unittest discover -s tests -t .`, with
dotenv loading and bytecode generation disabled, passed **312 tests**. Tests
cover historical assumptions versus recorded arrivals, missing and early
timestamps, decision supersession, target availability, OHLC geometry,
calendar refusals before side effects, the special Saturday, and existing
session/target/collector behavior. Pylance reported no diagnostics in the
new availability module, feature builder, decision alignment, derivatives
collector or CLI. Session context has a pre-existing unused `parse_dates`
hint. The modified builder and decision-table signatures had 12 and 27
compatible Pylance-resolved call sites respectively.

No actual candle data, validation or test partition was read for this stage;
only synthetic and mocked offline tests were run. The Stage 1.4 report records
the previously approved training-only cutoff and earlier audit. No `.env`,
broker API, production model, schema, raw candles or processed dataset was
accessed for modification. No packages were installed.

## 7. Remaining blockers and limitations

* Obtain and verify official special-session/revision evidence before
  extending the calendar; until then the requested 2026 interval remains
  unavailable to the calendar-aware pipeline.
* Implement and enforce the metadata design in a future dataset-generation
  task, including immutable source IDs, split boundaries and feature masks.
* Select and disclose an appropriate historical readiness delay; historical
  files cannot establish real arrival latency.
* Ensure all future V2 consumers combine feature/session-calendar validation
  with decision-table validation and do not treat retrospective targets as
  features. No 6-versus-12-bar winner or feature selection was made here.
