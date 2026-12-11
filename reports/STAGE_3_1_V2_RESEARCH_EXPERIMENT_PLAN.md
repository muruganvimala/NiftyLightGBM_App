# Stage 3.1: V2 historical research experiment proposal

## Status and scope

This is a **proposal only**. Dataset generation, training and evaluation
remain blocked; approving this document alone must not start them. It
responds to the findings in
[Stage 3.0](STAGE_3_0_V2_OFFLINE_DATASET_READINESS.md), which found
262 structurally eligible full days but did not certify their vendor
semantics or historical availability. That count is not an approved sample
count.

The proposed experiment examines whether the existing 60-feature
`v2_session_context_structure_c` architecture can classify the next
five-minute NIFTY close-to-close move, **only as an assumption-dependent
offline study**. It cannot establish point-in-time accuracy, live feasibility,
profitability or production readiness.

* Source: the existing local `data/raw/nifty_5min.csv`, read-only.
* Calendar: only the existing verified coverage **2024-12-09 through
  2026-01-02**, ID
  `nse-verified-2024-12-09_2026-01-02-r2:c531174167a9`; unknown dates fail
  closed. The calendar's verification scope explicitly does not establish
  that every later revision or unscheduled session was checked.
* Candidate decision dates: at earliest **2024-12-11**, after two required
  prior sessions; no dates beyond 2026-01-02. Allow the verified full Saturday
  session only if its grid and all other gates pass.
* One index-only tier, existing 60-feature registry in its existing order,
  default structure window **12**, two required previous sessions and
  maximum inter-session gap **5 calendar days**. No derivatives, volume
  features, provider substitution, live data or V1 artifacts as model inputs.
* V1 dataset, raw candles, calendar, schema and model remain read-only and
  unchanged. Research output must be separate, and no experimental result
  may enable production inference.

## Explicit assumptions and unresolved facts

1. For the proposed simulation only, each stored timestamp is treated as the
   **start** of a five-minute candle in Asia/Kolkata, with OHLC belonging to
   the intended NIFTY series. Stage 1.8 did **not** establish the vendor
   start/end convention, series, boundary inclusion, revisions or historical
   point-in-time values. A `+05:30` offset in the transformed CSV does not
   settle those questions.
2. The current CSV is a later historical snapshot, not an archive of values
   known at each decision time. Its file hash identifies the local bytes,
   not the original provider responses or their publication times.
3. All stored volumes are zero; their meaning is unknown. They are neither
   filled nor used as a signal. A complete grid and valid OHLC do not prove
   complete source updates or candle finality.
4. Pre-2026-August dates are not automatically safe merely because they
   precede the later CAS regime. Calendar, vendor series, auction,
   correction and availability evidence must be addressed separately.

Before any run, the project owner must approve a documented research
data-use policy covering the series and timestamp definition, original
response absence, possible revised values, auction handling and the
limits of conclusions. Required evidence and any acceptable assumptions
must be decided explicitly; if the existing fail-closed policy is not
satisfied, the experiment must not run.

## Availability-delay recommendation

Recommend **candle close plus 30 seconds** as one fixed, predeclared
*simulation*, subject to explicit approval. It is a nonzero illustrative
delay, shorter than five minutes and within the source-code default
120-second index delay limit. Neither value is a measured vendor delay or a
service-level guarantee; environment-backed effective settings were not
read. A future run must explicitly set and record the 120-second limit and
all other relevant decision policy values rather than rely on `.env`.

Use the existing explicit
`AvailabilityPolicy(mode="historical_assume_close", historical_delay=30s)`
for this historical-only experiment. Example, under the assumed start-stamp
convention: a 09:15 candle ends 09:20, simulated readiness and decision are
09:20:30, and the 09:20 successor ends 09:25. The successor's actual
publication and arrival are unknown. This does **not** imply that its 09:20
open, the previous close or any intervening price was executable at
09:20:30. The close-to-close label is a classification target, not a
tradable return or P&L estimate.

The raw source has no recorded availability column. When using the existing
policy, pass it as genuinely **absent**, not as a fabricated all-null
recorded series: a supplied recorded series takes precedence and missing
entries are not replaced by assumptions. Keep actual
`index_available_at` and `target_available_at` null; store a separate
simulated decision/readiness time and `historical_assumption` basis. Never
write simulated readiness into fields claiming recorded arrival, first
publication or target availability. Live and prospective use continues to
require actual availability metadata; this proposal does not change it.

Thirty seconds does not protect against late publication, unavailable bars
or subsequent corrections. Do not select or optimize the delay using
validation/test results. Any sensitivity study needs a separately approved,
predeclared design and must not relabel assumptions as observations.

## Session, row and target exclusions

Use the existing verified calendar and `build_session_context` gates, plus
an explicit **full-current-session** quality check for this research
proposal:

1. Exclude unknown, closed, Muhurat, shortened and other unsupported sessions;
   never treat mock sessions as live or infer missing sessions from weekdays
   or the CSV. Include standard-grid full special sessions only when
   explicitly listed and verified in the calendar.
2. Reject a current session unless the entire expected 75-stamp standard
   grid is present, unique, ordered and has finite positive OHLC with valid
   relationships. Do not repair, sort away, de-duplicate or fill bad
   observations. An unsupported or incomplete required prior session
   invalidates dependent decisions; do not skip it.
3. Require the exact two most recent calendar sessions, each complete and
   standard-grid, and no gap over five calendar days. Within today's data,
   use only the uninterrupted prefix available by the simulated decision.
   The actual 2025-10-21 Muhurat session is excluded, as are 2025-10-23 and
   2025-10-24 when their required prior chain includes it. Earliest covered
   days lacking two covered predecessors are excluded.
4. Accept only an exact five-minute **same-session** successor with
   finite positive target close and valid OHLC. A missing interval, absent
   successor, outside-session stamp, or decision at/after target close or
   known target availability excludes the row. The 15:25 start-stamped
   candle has no eligible same-session successor; do not label it from the
   next day's open.
5. Record an explicit exclusion reason and counts by session and partition;
   do not reveal held-out labels through reporting before evaluation is
   separately approved.

The full-current-session check uses information about whether the remainder
of a day is present **after** an early decision. It is a retrospective
quality-selection rule imposed by this proposal, not information available
at that decision. Never expose this future-derived eligibility flag as a
predictor or describe the selected sample as an unbiased live-eligible
population. Report its selection effect and exclusions; an online system
could not know at 09:20 that the full day's file will be complete.

## Target and feature outputs

Fix the threshold at **0.0002** for this proposed experiment, not an
environment-derived value. For exact successor close return
`close[t+1] / close[t] - 1`, label values below `-0.0002` DOWN = 0, above
`+0.0002` UP = 2, and the inclusive interval between them SIDEWAYS = 1.
The label is retrospective and is never a feature.

Persist all 60 feature values in registry order and a separate Boolean
availability mask for each. Preserve unavailable values as null/NaN with
mask false, rather than zero, forward-filled or dropped without an
approved policy. Mask handling in any future model must be fixed in the
protocol: the baseline uses the 60 values and preserves masks as metadata,
not silently adds 60 new predictive features. Confirm model compatibility
with missing values offline before any separately authorized fit.

## Chronological split proposal

Predeclare these **inclusive IST session-date ranges** before inspecting
future split-specific labels or fitting anything:

| Partition | Decision session dates | Purpose |
|---|---|---|
| Train | 2024-12-11 through **2025-08-29** | Fit any learned preprocessing, baseline and eventual model using training rows only. |
| Embargo | **2025-09-01** | No decision or label sample. |
| Validation | **2025-09-02 through 2025-10-31** | Separately authorized, bounded model selection only. Apply all calendar/context exclusions, including Muhurat and its dependent sessions. |
| Embargo | **2025-11-03** | No decision or label sample. |
| Test | **2025-11-04 through 2026-01-02** | Final separately authorized, one-time exploratory assessment after design and model are frozen. |

These are date boundaries, not claims that every date is a session. There
are no sample-count promises: apply verified-calendar and quality gates
first. Both decision candle and its target candle and close must fall within
the assigned date range; no labels from an embargo day or a different split
may be included. Since the successor must be in the same session, a
whole-session split also prevents a next-candle label from crossing a split
boundary.

Past raw OHLC from earlier partitions or an embargo session may provide the
strict two-prior-session context for a later partition **only when that
context was available before the simulated decision**. Such context carries
no labels, future observations, learned preprocessing or fit operations.
An embargo excludes decision/target samples; it is not permission to skip
the calendar's immediately previous sessions.

**Holdout limitation:** Stage 1.4 previously calculated feature
availability, correlations and other descriptive statistics across all
262 accepted days, including portions of these proposed validation and test
dates. Stage 3.0 also inspected the raw file across those dates for quality.
Therefore these newly designated blocks are **not pristine, previously
unseen feature holdouts**. Restrict additional access now and do not claim a
fully blind or independent test. V1's reported training period also overlaps
this entire proposed window; do not load or reuse the V1 model, its fitted
statistics or decisions. A genuinely untouched final test would require
separately sourced, cleared later data and calendar evidence.

## Leakage prevention and eventual evaluation

* Slice input to the simulated decision time; use the validated builder and
  exact two prior sessions, not the low-level frame computation on an
  unrestricted full-history frame. Stitching and prior levels must use only
  then-available input under the declared simulation. Compute and attach the
  future target separately, never passing target candles or labels as
  feature inputs. Recorded or simulated readiness after a decision must not
  feed that decision.
* Predeclare split/embargo rules, target threshold, delay, feature list and
  evaluation protocol. No random row split, future-derived imputation,
  scaling, class weights, feature selection or hyperparameter choice.
  Learn any transforms and class priors on training only. Validation may
  guide only the separately approved, bounded selection; freeze the final
  specification before opening test labels or metrics. Do not tune against
  test results or repeat the test to select a winner.
* Future synthetic offline tests must verify exact prefix invariance, future
  tampering, missing targets, decision supersession, delayed/missing
  availability, boundary and embargo isolation, invalid OHLC, incomplete
  sessions, Muhurat chaining and per-feature masks. Test the composed
  generator, not only individual helpers. No such tests are run here.
* If separately authorized after implementation, report sample/exclusion
  counts, class balance, macro F1, balanced accuracy and confusion matrix
  alongside a training-derived majority-class baseline. Treat uncertainty
  and temporal dependence explicitly, for example with predeclared
  session-block confidence intervals. These would be exploratory metrics
  on previously described data, not evidence of trading performance.

## Proposed isolated outputs and metadata

No paths below are created in this stage. In a separately authorized
generation stage, use a unique immutable run ID and refuse overwrite:

```text
data/research/v2/stage_3_1/<run_id>/
  train.csv
  validation.csv
  test.csv
  manifest.json
  exclusions.json
models/research/v2/stage_3_1/<run_id>/   # only if later training is approved
```

Keep test labels and split-specific results access-restricted until their
separately authorized use. Write atomically with failure cleanup and validate
the final manifest and hashes; do not write into `data/raw`,
`data/processed`, or existing V1 model paths.

Each row must carry its split, candle start, simulated decision time, target
start and scheduled close, recorded index/target availability (null when
unknown), availability basis, target class, 60 ordered feature values and
60 named Boolean masks. Exclusions should be tracked separately from model
features. The manifest must include:

* Run ID, timezone-aware generation time, research-only status and approval
  identifiers; exact source path, SHA-256, byte length, observed input scope,
  provider/instrument/series **claims and their evidence status**, unknown
  original response hashes, original retrieval and revision times.
* Calendar ID, verified status, coverage and verification-scope limitation;
  actual approved source snapshot/hash; accepted/rejected counts and
  exclusion reasons. Record current-session completeness as a retrospective
  selection criterion.
* Feature version, ordered 60-name schema, feature-mask schema, structure
  window, context count, maximum gap and handling of missing feature values.
* Assumed timestamp zone/convention and evidence status, availability mode,
  30-second delay, 120-second index-age limit, actual recorded availability
  status, decision-time policy and supersession rules.
* Target formula, interval, threshold, exact class mapping; partition date
  boundaries, embargo dates, cross-boundary prior-context policy and the
  Stage 1.4/3.0 prior-exposure caveat.
* Code revision if available, otherwise `unavailable` plus hashes of all
  relevant source/config files; interpreter and dependency versions; output
  schema version, row counts and checksums. No credentials or `.env`
  contents.

The Stage 3.0 source hash is an audit snapshot, not authorization to assume
the source has remained unchanged. A future run must recompute it and stop
on an unapproved mismatch.

## Required approvals and implementation steps

1. **Data owner and research governance:** approve the scope, split
   boundaries, 30-second hypothetical delay and retrospective completeness
   selection. Resolve or explicitly approve a research policy for the
   unverified timestamp/series, missing response provenance, revisions and
   auction semantics; do not claim those facts have been verified.
2. **Safety owner:** confirm the existing production and provider gates
   remain unchanged. Static CSV review is not a verified provider
   capability; do not set `VERIFIED`, bypass a required validator, enable
   fetching or create a live path to make the experiment run.
3. **Separate implementation authorization:** build an isolated,
   provenance-recording generator with the specified combined gates and
   synthetic tests, keeping V1 untouched. Verify source/calendar identity,
   use only covered sessions, freeze metadata and isolate outputs. Approval
   of this plan does not authorize implementation or generation.
4. **Separate generation authorization:** only after evidence, policy,
   implementation review and offline tests pass, generate the restricted
   artifacts. Confirm exclusion counts and output hashes without exposing
   holdout labels for design decisions.
5. **Separate training and evaluation authorization:** freeze the protocol,
   fit on train only, use validation only as approved, and open the
   previously exposed-in-aggregate test period once for an explicitly
   exploratory assessment. No production deployment or trading follows
   from this experiment.

## Risks and limitations

Missing original observations and possible historical revisions can cause
undetectable lookahead despite correct code. The completeness-based
exclusion introduces future-conditioned selection. Observed feature
statistics already include the proposed holdout periods; excluded special
sessions, only one covered year, two-session context and zero index volume
also limit representativeness. No execution prices, costs or live
availability are established. Repeated attempts or selecting favorable
boundaries would further invalidate a purported holdout.

## Verification

Read-only inspection of the Stage 3.0 report, prior audit and relevant source
contracts. No datasets, features or labels were generated; no model was
trained or evaluated. No tests were run. No project code or settings module
was executed, no `.env`, credentials or broker APIs were accessed, and no
source, configuration, calendar, data or V1 artifacts were changed.

## Decision: NOT READY

The proposal can be reviewed, but the experiment is **not ready to run**:
vendor timestamp/series and revision assumptions, research data-use policy,
the historical-delay choice, isolated generator and safety approvals remain
unresolved. Do not proceed to generation, training or evaluation until the
separate prerequisites and authorizations above are satisfied.
