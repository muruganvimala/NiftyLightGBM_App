# Stage 3.1: implementation authorization checklist

## Status

The project owner has accepted the documented limitations for a **restricted,
assumption-dependent offline research experiment**. This acceptance is
recorded; it does not verify vendor behavior, turn simulated times into
recorded arrivals, authorize production use, or authorize dataset generation,
training or evaluation.

**Implementation is not authorized by this checklist. Dataset generation is
not authorized.** The proposed standalone implementation appears feasible
without changing the protected artifacts below, but safe import isolation
and end-to-end behavior have not been implemented or verified. Resolve the
import-side-effect issue and obtain the separate approvals below before
proceeding.

The governing proposal is
[STAGE_3_1_V2_RESEARCH_EXPERIMENT_PLAN.md](STAGE_3_1_V2_RESEARCH_EXPERIMENT_PLAN.md);
[Stage 3.0](STAGE_3_0_V2_OFFLINE_DATASET_READINESS.md) supplies the raw-data
and calendar audit. The proposed output remains research-only and
assumption-dependent, not point-in-time verified or suitable for live use.

## 1. Protected artifacts and feasibility

| Protected item | Proposed boundary | Assessment |
|---|---|---|
| V1 model and feature schema | Never load, deserialize, overwrite or use as V2 inputs. Hash both before and after future implementation/tests/generation. | No direct dependency is required by the V2 builder; preservation is feasible but not yet proven by an implementation. |
| Raw historical candles | Hash the CSV as bytes for integrity checks; parse its rows only for separately authorized generation, opening it read-only. Synthetic tests use temporary fixtures, never this CSV. | No raw write is needed. A file hash establishes local identity, not original vendor provenance. |
| Processed V1 dataset | Neither parse for data processing nor write it. Read bytes for a before/after integrity hash only. | No V1 processed-data dependency is required. |
| Production provider capability gates | Do not modify or invoke an unverified provider as verified, add a bypass, or enable fetching. | A separately approved static-file research path can leave the gates unchanged, provided governance confirms that use of the archived CSV for this restricted study is permitted without representing it as verified provider data. If a provider-neutral verified gate is mandatory for this use, stop; do not work around it. |
| Calendar configuration | Read the existing configuration, verify file hash and content-derived ID, and pass the calendar explicitly. Do not edit or extend it. | Existing calendar/context interfaces can select covered sessions; semantics and safe import remain separate issues. |

This is a source-level feasibility assessment, not proof that a future
generator has no side effects. Preserve V1 behavior and do not route any
existing V1, live, collector or provider entry point through the proposed
code.

### Critical import-side-effect blocker

[`feature_builder_v2.py`](../src/features/feature_builder_v2.py) imports
[`session_context.py`](../src/features/session_context.py), which imports
[`trading_calendar.py`](../src/utils/trading_calendar.py). The calendar
imports [`logger.py`](../src/utils/logger.py); that imports
[`settings.py`](../config/settings.py). The settings module calls
`load_dotenv(ROOT_DIR / ".env")` at import and reads environment-backed
settings. `get_logger` creates the logs directory and configures a rotating
file handler. [`decision_alignment.py`](../src/features/decision_alignment.py)
also directly imports settings, as do its target and derivatives dependencies.

Thus a simple import of the existing functions is **not** a demonstrated
credential-free, side-effect-free execution path. Explicitly passing a
calendar, threshold and delay does not prevent these earlier import effects.
Before implementation approval, specify and security-review a safe,
reproducible isolation approach that uses the actual reviewed feature and
alignment logic, does not read the user's `.env` or credentials, does not
write production logs, and does not silently change the relevant semantics.
Verify it with synthetic subprocess tests and filesystem/access guards.
Do not assume environment flags, a temporary working directory or a
preconfigured logger alone solve the problem. If the approach requires
changes outside the two proposed new files, stop and request a separately
scoped authorization; do not change the protected artifacts or replace
tested logic with an unreviewed duplicate.

## 2. Exact proposed files

The following are proposed only; none is created by this assessment:

1. `src/research_v2_dataset.py` — an isolated, explicit-entry-point
   research generator and manifest writer. It must not be imported or
   registered from existing production entry points; it must default to no
   data generation and must not call a broker, load a model or train.
2. `tests/test_research_v2_dataset.py` — synthetic fixtures and mocked or
   isolated-subprocess tests for the complete research path and its
   side-effect boundaries.

No separate package initializer, dependency, production configuration or
`main.py` change is proposed. If safe reuse requires another source file,
refactor, launcher or package, revise this list and obtain approval before
making it. An implementation-stage report may be requested separately; it
is not authorized by this checklist.

For a **later separately approved run**, planned outputs are only:
`data/research/v2/stage_3_1/<run_id>/train.csv`, `validation.csv`,
`test.csv`, `manifest.json` and `exclusions.json`. No model output is
authorized. Use an explicitly selected unique run ID, a restricted research
root, no-overwrite semantics and atomic completion; never target `data/raw`,
`data/processed`, or existing V1 model/schema paths. Reject path traversal,
symlink/junction escape and collisions, and clean up only specifically
created staging paths. These outputs do not exist because of this report.

## 3. Required implementation contract

* Explicit input path, calendar file/ID and output root; no implicit
  production defaults, network access, SDK login or credential loading.
  Preserve the 60 registry values and 60 separate Boolean masks; NaN means
  unavailable, not zero. Do not silently add masks as model features.
* Use the existing `build_v2_features`, strict two previous complete
  sessions, five-day maximum gap, verified calendar and 12-bar structure
  baseline. Full current session completeness is a **retrospective
  research-selection rule**; never expose it as a predictive feature or
  claim it was known at decision time.
* Explicit historical close-plus-30-second simulation and 120-second maximum
  index delay, pending parameter approval. With no actual availability
  column, use the historical assumption mode; do not supply a fabricated
  all-null recorded series. Keep recorded index/target availability null
  and separately record the simulation basis and decision time. If genuine
  availability metadata is provided, preserve the existing precedence and
  fail-closed missing-value behavior.
* Require valid finite positive OHLC, exact same-session five-minute target
  successor, non-superseded decision, same-day session bounds, no skipped
  missing intervals, and the unchanged threshold/class mapping. Do not pass
  the target candle to the feature builder.
* Enforce the proposed date splits and embargoes exactly as written in the
  plan; permit only genuinely prior raw OHLC as context across a split, with
  no labels or fitted state. Do not claim the proposed holdouts are pristine:
  Stage 1.4 already described their features in aggregate, and V1 training
  overlaps the period.
* Persist source/calendar hashes, calendar coverage and verification scope,
  timestamp/series assumptions and unknown provenance, approved delay,
  version/window, target definition/threshold, split/embargo definitions,
  exclusion counts, code/dependency fingerprints, output checksums and
  timezone-aware actual generation time. Do not include secrets.
* The new generator does not itself constitute approval to run it. Access
  to held-out labels, model fitting and evaluation require separate
  authorization and controls.

## 4. SHA-256 baselines and checks

The following hashes were calculated read-only during this assessment; they
are current baselines, not proof of vendor origin or approval of data use.
Hashing model and dataset files does not deserialize the model or inspect
their samples. Recompute immediately before and after implementation,
synthetic tests and any later authorized generation; a missing file,
unexpected mismatch or change during a run must stop the process and be
reviewed, not silently accepted.

### Protected input and V1 boundaries

| Path | SHA-256 |
|---|---|
| `data/raw/nifty_5min.csv` | `599578bc396c24254be92d0de2d294c125fe55616001860233ea08be94cada79` |
| `data/processed/nifty_ml_dataset.csv` | `7e61143cc3c569c5828e52b8f27db5e710947641f97d4b9652dd9d586761afb4` |
| `models/nifty_lightgbm.joblib` | `93b02124e8b7560cbe3474919dd208bcae243b00a8e5e4f914525463829d9170` |
| `models/nifty_feature_schema.json` | `d72300c84299789e795ccbebb5a846e4d612d4ae05b018513e8ebe5213ce8c46` |
| `config/nse_calendar.json` | `e3c8a785e229a6646960ed26693162c849edc6606a14159c11f317f63ea7ff91` |
| `src/market_data.py` | `f947f9caa920709dc6bd2c378929b14c4edc7e8841be51cac0cf7dc3e8a102e2` |
| `src/angel/market_data_provider.py` | `ec4d4396a60ebb26d49fc437f4659b28b0be6ef2b2668a85ec70fab367b1b615` |

The calendar's **content-derived ID**, distinct from its file SHA-256, is
`nse-verified-2024-12-09_2026-01-02-r2:c531174167a9`. Require both the
approved ID and file hash and verify coverage/verification status. The
Stage 3.0 raw CSV hash matches the current baseline.

### Reviewed source and policy fingerprints

| Path | SHA-256 |
|---|---|
| `src/features/feature_builder_v2.py` | `c4c9d2b1899810ff4d737248ad25c27f63e366834ecf4b4ec7131257d75e06b9` |
| `src/features/session_context.py` | `8cf7d9258d83b7f71d49ee117b3f9e1ad0d7ff4763d17cc09fdf8ddc9f9f9c11` |
| `src/features/market_structure_v2.py` | `f0dda905a7b389c7eef4756553c83aeda9561bcf9b67910f9ff046bdfca090c5` |
| `src/features/market_structure.py` | `892fc40f4076781bf39796fd89ba50a6c7562c6bfed1a6119c0ece43d0be807b` |
| `src/features/technical_indicators.py` | `52b6f870ab501b48037ab765bb1b4d207f166e451b0223705c3e265a2e792fe7` |
| `src/features/availability.py` | `8ef94558bafb95aa480cb89e0a0027a9e6079fe5ed13a4070ec0173b7ccfeeec` |
| `src/features/decision_alignment.py` | `a5f17b3a80619209c984146a4c5334fd241f9fa5ac884b20434ed3d6c25a9525` |
| `src/features/derivatives_features.py` | `38815093e9d53379d9b2946085a5ce42d7911139878dad5ccb5e7898542aadb6` |
| `src/labeling/target_generator.py` | `d4d76fd155a98ec8f6b81e2237e562200d8c4b3d5fb69ed276fcd21c68962e9c` |
| `src/utils/trading_calendar.py` | `486bdf295061b6c31a42aeddd501c707afffb8320ca8657748b0c16b0c9f22f5` |
| `src/utils/logger.py` | `21de6f87e5accee90745d250a43887093e2bc221c81532b73bb3b4784a3da054` |
| `config/settings.py` | `80eb7eb187bf12ff27407c5261af66de002954389b08359ecbdb4caf08058e75` |
| `requirements.txt` | `dec43ec02cef2d4d8c2524a1ce68196dcaaf44b4a8db5966b1e0015c10f26765` |
| `reports/STAGE_3_1_V2_RESEARCH_EXPERIMENT_PLAN.md` | `7c5add1de90e664e0899298ec0d60335db02eb523a16150a932ff6f932ac8e60` |

This list captures the inspected core, not a proven complete dynamic
dependency graph. Before a real run, record hashes for the new generator,
tests, package initializers, any additional imported project code and
effective non-secret configuration; record interpreter and installed
dependency versions. The workspace is not a Git repository, so record
`code_revision: unavailable` unless independently established. Never hash
or record `.env` or credential contents. Hash checks alone do not prove
access control, unchanged file metadata, code correctness or absence of
side effects.

## 5. Required synthetic tests

All tests must use artificial candles/calendars and isolated temporary output
paths; no production raw data, V1 dataset/model, `.env`, credentials, SDK
or broker/network calls. Cover the composed generator end-to-end:

1. **Isolation and protected paths:** imports and execution do not read the
   user's `.env`/credentials, use the network, write production logs or
   modify the protected paths. Guard filesystem and network access in an
   isolated subprocess; verify protected hashes before/after as an
   additional check. Confirm no existing production entry point is wired to
   the generator and unknown provider capabilities still reject fetching.
2. **Calendar/context:** verified coverage boundaries; closed, uncovered,
   unverified, Muhurat, shortened and missing prior sessions; no skip across
   a special session; full special session; duplicate, unordered, missing
   and invalid current/prior OHLC; two-prior-session and max-gap limits.
3. **Availability:** recorded default rejects absent timestamps; explicit
   close-plus-30-second simulation yields the correct decision time while
   recorded availability stays null. An all-null recorded series must not
   be silently treated as absent; recorded late, missing and early values
   must follow existing policy. A decision at/after target close is refused.
4. **Causality and target:** tamper with future target and later bars and
   verify earlier features/masks do not change; reject missing/noncontiguous
   successors, cross-session labels and invalid target prices; verify
   threshold equality and DOWN/SIDEWAYS/UP mapping, including last session
   candle. Never pass a future target as a feature input.
5. **Masks and selection:** exact registry names/order and Boolean masks;
   preserve unavailable values as NaN rather than zero. Verify full-current-
   session exclusion is recorded as retrospective and never a model
   feature; test valid prefixes on subsequently incomplete days do not
   become eligible samples.
6. **Partitions:** exact inclusive train/validation/test dates, no samples
   for either embargo, no target crossing a partition; allow only earlier
   valid raw candles as cross-boundary context and no label/learned-state
   carryover. Check no row or held-out label leaks to training output.
7. **Output and provenance:** correct metadata, assumed/recorded time
   separation, source/calendar/code hashes, checksums and exclusion counts;
   reject mismatches, output collisions, traversal and link escapes.
   Simulate interrupted writes and permission/storage failures; never
   publish a partial run as successful.

Run the smallest focused offline test command after implementation, with
the approved isolation mechanism; run broader existing tests only when
needed for the changed boundary. Do not claim these tests have passed until
they are actually run. No tests were run in this assessment.

## 6. Approval checks before generation

### Before authorizing implementation

- [x] Owner accepts documented research limitations for this restricted
      offline experiment. This is not a claim that the unknowns are resolved.
- [ ] Authorize the exact proposed new files and confirm that no other code
      or dependency changes are in scope.
- [ ] Approve and demonstrate the side-effect-free import/isolation strategy,
      including handling of environment settings and production logging.
- [ ] Confirm safety governance permits a static historical research path
      without weakening or bypassing any applicable provider or production
      gate; otherwise remain blocked.

### After implementation, before any dataset generation

- [ ] Review the implementation and passing synthetic tests, including
      protected-file hashes, no-network/no-credentials checks and
      output-path containment.
- [ ] Explicitly approve or amend and freeze the proposed **30-second**
      delay, 120-second index limit, `0.0002` target threshold, structure
      window, exact split/embargo dates, retrospective completeness rule and
      holdout-exposure caveat. Owner acceptance of limitations alone is not
      treated as approval of every numeric choice.
- [ ] Record the accepted research data-use policy for unverified
      timestamp/series, missing response provenance, historical revisions,
      auction behavior and non-point-in-time limitations; retain unknown
      statuses rather than asserting they are verified.
- [ ] Recompute and approve source and calendar identities, full source
      fingerprint/dependency manifest, calendar ID/coverage, generator
      version and explicit immutable run ID/output root. Stop on mismatch.
- [ ] Confirm held-out access controls, no production use, no training or
      evaluation, and explicit separate authorization for this particular
      dataset-generation run.

Model training, validation/test evaluation and any production or trading use
require further distinct authorization; none is granted here.

## Verification

Read-only source/report inspection and SHA-256 hashing of the listed files.
Hashing read raw and processed file bytes; no sample rows were parsed or
analyzed. No project module, SDK or model was executed. No `.env`, credential or broker access,
network request, package installation, dataset generation, model training,
source/config/calendar change or protected artifact modification occurred.
This checklist is the only file created.
