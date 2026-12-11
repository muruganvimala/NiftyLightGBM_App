# Stage 3.1: import isolation investigation

## Decision: NOT READY

A concrete, non-duplicating isolation design is proposed below, but it has
not been executed or security-validated. In particular, an approved Windows
process/file/network isolation mechanism and a verified dependency-loading
configuration have not been established. A future **synthetic-only
prototype** can be considered under separate authorization; neither this
investigation nor the owner's acceptance of research limitations authorizes
dataset generation, training or production use.

The direct import path is unsuitable for a credential-free, no-production-log
research process. Source inspection confirms that it loads environment-backed
settings and initializes file logging before a caller can provide explicit
research arguments. This report does not modify those modules.

## Scope and evidence

Inspected the project-local dependency closure of
[`feature_builder_v2.py`](../src/features/feature_builder_v2.py) and
[`decision_alignment.py`](../src/features/decision_alignment.py), including
their package initializers, plus the
[implementation checklist](STAGE_3_1_IMPLEMENTATION_AUTHORIZATION.md).
The five relevant project package initializers (`src`, `src.features`,
`src.utils`, `src.labeling`, and `config`) are empty.

This is static project-source inspection, not an exhaustive audit of the
internals of Python, NumPy, pandas, native libraries or every dependency.
No project module or SDK was imported. A terminal interpreter's installed
`python-dotenv` source and distribution version were inspected without
importing `dotenv`; that does not establish the VS Code-selected or eventual
deployment interpreter.

## Exact project-local import graph

The following are module imports, not calls to feature computations:

```text
src.features.feature_builder_v2
  -> src.features.availability                 -> pandas
  -> src.features.market_structure             -> pandas
  -> src.features.market_structure_v2          -> numpy, pandas
  -> src.features.session_context              -> numpy, pandas
       -> src.utils.trading_calendar           -> pandas
            -> src.utils.logger
                 -> config.settings            -> dotenv
  -> src.features.technical_indicators         -> numpy, pandas
  -> src.utils.trading_calendar                -> same module as above

src.features.decision_alignment                -> numpy, pandas
  -> config.settings                            -> dotenv
  -> src.features.availability                  -> pandas
  -> src.features.derivatives_features          -> numpy, pandas
       -> config.settings                       -> same module as above
  -> src.features.session_context               -> trading_calendar chain above
  -> src.labeling.target_generator              -> pandas
       -> config.settings                       -> same module as above
```

In addition, these modules import standard-library modules:

| Project module | Other direct imports |
|---|---|
| `feature_builder_v2` | `collections.abc`, `dataclasses`, `__future__` |
| `availability` | `dataclasses`, `typing`, `__future__` |
| `market_structure` | `__future__` |
| `market_structure_v2` | `dataclasses`, `datetime`, `__future__` |
| `technical_indicators` | `__future__` |
| `session_context` | `collections.abc`, `dataclasses`, `datetime`, `__future__` |
| `trading_calendar` | `hashlib`, `json`, `collections.abc`, `dataclasses`, `datetime`, `functools`, `pathlib`, `typing`, `__future__` |
| `logger` | `logging`, `logging.handlers`, `__future__` |
| `settings` | `os`, `dataclasses`, `datetime`, `pathlib`, `__future__` |
| `decision_alignment` | `dataclasses`, `datetime`, `typing`, `zoneinfo`, `__future__` |
| `derivatives_features` | `typing`, `zoneinfo`, `__future__` |
| `target_generator` | `__future__` |

`dotenv` itself imports additional Python modules, including its own parser and
variables modules; pandas and NumPy have extensive Python/native dependency
trees. This graph accounts for the project-local closure and direct external
imports, not every transitive external module or platform-dependent library.
Future runtime tests must inspect actual module origins and effects.

## Import-time and call-time effects

| Location | Effect established from source | Boundary |
|---|---|---|
| [`config/settings.py`](../config/settings.py#L10) | Imports `load_dotenv`, resolves `ROOT_DIR` from the settings file location, and immediately calls `load_dotenv(ROOT_DIR / ".env")`. | Import time. Passing an explicit calendar or policy later cannot undo it. |
| [`Settings`](../config/settings.py#L24) | Class-body default expressions immediately call `os.getenv` for credential fields and other settings, then `settings = Settings()` creates the instance. Defaults include policy values and paths. | Import/class-definition time, including if dotenv loading is disabled. Actual environment values were not inspected. |
| [`logger.get_logger`](../src/utils/logger.py#L11) | Calls `settings.logs_dir.mkdir` **before** checking existing logger handlers; if none exist, attaches a rotating file handler at `logs/application.log` and a console handler. | Called immediately by `trading_calendar` at import. Preinstalling a handler does not avoid the directory operation. |
| [`trading_calendar`](../src/utils/trading_calendar.py#L32) | Imports the logger and calls `get_logger(__name__)`; defines constants/classes. | Import time. It does not read the calendar JSON at import. |
| [`TradingCalendar.from_file`](../src/utils/trading_calendar.py#L306), [`load_default_calendar`](../src/utils/trading_calendar.py#L486), [`resolve_calendar`](../src/utils/trading_calendar.py#L517) | A later `from_file` reads the supplied path. Default calendar resolution can consult settings and the configured calendar path; explicit `calendar` returns the supplied object without that default lookup. | Call time. `resolve_calendar` can also log a warning on the default-settings branch. No source URL is fetched by parsing calendar references. |
| [`feature_builder_v2`](../src/features/feature_builder_v2.py#L70) | Creates constants including `pd.Timedelta`, builds the 60-entry feature registry and binds imported definitions/defaults. | Import time; feature rows are not computed until functions are called. |
| [`availability`](../src/features/availability.py#L13), [`session_context`](../src/features/session_context.py#L30), [`market_structure_v2`](../src/features/market_structure_v2.py#L23) | Define dataclasses, constants and pandas timedeltas; session context imports the calendar chain. | Import time. Their feature/session functions do not run just because they are defined. |
| [`decision_alignment`](../src/features/decision_alignment.py#L33) | Creates `ZoneInfo("Asia/Kolkata")`, timedeltas and class/function defaults derived from settings. | Import/definition time. Timezone lookup may use system files or installed timezone data. |
| [`derivatives_features`](../src/features/derivatives_features.py#L11) | Creates a timezone and `MAX_STALENESS` from settings. | Import time even for an index-only call, because alignment imports `_snapshot_feature_rows`. |
| [`target_generator`](../src/labeling/target_generator.py#L7) | Imports settings and binds `settings.sideways_threshold` as the constructor default. | Import/definition time, even when a caller later supplies a threshold. |
| `market_structure`, `technical_indicators` | Import pandas/NumPy and define functions; no project-local file or network call is present in their top-level source. | Import time for libraries; computations run on later calls. |

No direct broker SDK, `requests`, socket or project network call is present
in this inspected project-local import closure. That is **not** proof that
arbitrary third-party initialization, startup hooks, native libraries or a
future changed dependency cannot access a network or filesystem.

The user environment is a separate risk from `.env`: even with dotenv
disabled, the current settings class asks the process environment for
credential-named variables. A future process must not inherit those values.
Do not print, record, hash or inspect their contents.

## Evidence about dotenv and Python isolation

The terminal interpreter resolves `python-dotenv` **1.2.3**. Its inspected
`dotenv/main.py`, SHA-256
`697eb33eee75d78b73db61eaf96bf9a6547548c1811c93501b67e056e5470dea`,
checks `PYTHON_DOTENV_DISABLED` and returns before reading a file when the
value is truthy. This is a source fact about that installed copy only:
[`requirements.txt`](../requirements.txt) specifies `python-dotenv>=1.0`
without pinning this implementation. The flag alone does not remove
credential values already inherited in the environment or redirect logging.

A harmless `python -I` lookup did not find `dotenv` in the terminal's
isolated module search path, whereas a normal, non-importing lookup located
the terminal user-site copy. Therefore `-I` alone is not a ready-to-use
dependency solution in this environment. Python interpreter isolation also
does not itself provide an operating-system filesystem/network sandbox.
Exact dependencies, versions and import origins must be checked for the
interpreter selected for a later approved implementation.

## Recommended approach: staged, restricted subprocess

Prefer a separately authorized **synthetic-first subprocess prototype** over
changing feature formulas or patching the running production interpreter:

1. A small research launcher copies only the reviewed project source closure
   and required empty package initializers, **byte-for-byte**, into a
   private, newly created temporary project root. It does not copy `.env`,
   credentials, raw/processed data, models or SDK code. Do not use hard
   links, symlinks or junctions to the original files. Hash every staged
   source and compare it with an approved source manifest; reject
   unexpected modules, changed bytes and path escapes.
2. Launch a new Python process with a **constructed allowlisted environment**,
   not a copy of the parent's environment. Include only operating-system and
   interpreter essentials, isolated temporary paths and
   `PYTHON_DOTENV_DISABLED=1`; do not inherit credential or research-policy
   variables. Before trusting the flag, verify the actual selected dotenv
   version and source/hash have the inspected early-return behavior. The
   staged settings file's `ROOT_DIR` points to the temporary root, so its
   logging target is also temporary; neither a production log nor the
   workspace `.env` should be needed.
3. Use a reviewed bootstrap with Python isolated/no-site/no-bytecode options
   such as `-I -S -B`. Explicitly supply the staged root and vetted,
   version-identified dependency paths in the child; do not rely on the
   current directory, arbitrary `PYTHONPATH`, `.pth` startup hooks or
   unreviewed user-site contents. Verify actual import origins and native
   dependencies at runtime. The terminal `-I` lookup above shows this
   dependency wiring cannot simply be assumed to work.
4. Require an **approved OS-enforced restricted identity/sandbox** that
   cannot read workspace `.env` or credential locations, cannot write
   production paths and has network access denied, while allowing only
   vetted interpreter/dependency reads and its private scratch area. A
   scrubbed environment, private directory, Python audit hook or mocked
   socket alone is not a security boundary against arbitrary native code.
   If this enforcement cannot be established on the target Windows host,
   stop; do not fall back to a normal process.
5. In that child, import the unchanged staged modules and call the existing
   `build_v2_features`, `build_decision_table`, `TargetGenerator` and
   `TradingCalendar` code. Use an explicitly supplied verified calendar,
   full `DecisionTimePolicy`, threshold, availability policy, decision
   time, window and context parameters. Validate source/calendar hashes and
   loaded origins. Do not use default calendar resolution or infer a
   `VERIFIED` provider capability from the static CSV.
6. Only a **later separately approved** dataset run may provide a read-only
   handle/path to the specifically approved CSV and its verified calendar,
   and may write to the specifically approved research output root.
   Before that, use synthetic candles and a synthetic calendar only. Record
   staged source hashes, actual dependencies and explicit policies; remove
   only specifically identified temporary staging files after completion.

Copying the same source bytes into a temporary root is a deployment snapshot,
not a second feature implementation. Nevertheless it changes `__file__`,
`ROOT_DIR`, settings defaults and logging location by design. It does not
prove semantic equivalence: import-time defaults such as
`DecisionTimePolicy` fields, `MAX_STALENESS` and the target threshold must
be controlled and checked, including unused branches. Windows ACLs,
dependency loading, race/link protection, external data permissions and
OS-level network denial require review and tests. Do not describe the
proposed subprocess as isolated until those checks pass.

### Why not the simpler alternatives?

* **Only pass explicit arguments:** too late to prevent import-time dotenv,
  credential-environment lookups and logger setup.
* **Only disable dotenv:** the inspected flag is version-specific, does not
  remove inherited credentials, and does not redirect file logging.
* **Change the working directory:** settings derives `ROOT_DIR` from
  `__file__`, not the current directory.
* **Preconfigure the logger:** the directory `mkdir` runs before the handler
  check.
* **Inject fake `config.settings`, monkeypatch global imports or copy the
  feature formulas:** can conceal missing policy fields, alter import-bound
  defaults, affect other code, or diverge from production semantics. Not
  recommended as proof of equivalence or as a production-gate workaround.
* **Refactor production settings/logging first:** potentially cleaner
  long-term, but it changes existing source and initialization behavior and
  requires separate authorization and V1 compatibility review. It is not
  part of this source-only stage.

## Potential files for a later authorized stage

Candidate new files, subject to revising the prior checklist and obtaining
approval:

* `src/research_v2_launcher.py` — staged-source validation, restricted
  subprocess bootstrap, explicit environment and scratch lifecycle.
* `src/research_v2_dataset.py` — separately gated research composition
  using the existing feature and alignment functions; no automatic run.
* `tests/test_research_v2_isolation.py` — synthetic subprocess isolation
  and equivalence tests.
* `tests/test_research_v2_dataset.py` — future synthetic integration tests.

No production source change is required by the **proposed staging approach**,
but that has not been demonstrated. If a necessary OS control, dependency or
semantic guarantee cannot be achieved this way, report the blocker; seek a
separate narrowly scoped refactor approval rather than changing
[`settings.py`](../config/settings.py), [`logger.py`](../src/utils/logger.py),
the calendar, V1 code or provider gates without authorization.

## Synthetic verification strategy

Run only after separate authorization, using synthetic data and temporary
calendars; no real raw candles, V1 artifacts, secrets or broker calls.

1. Instrument and, where possible, enforce OS-level denial of file opens
   outside approved roots, `.env`/credential access, network access and
   production writes. Verify the child has a minimal environment, temporary
   `ROOT_DIR`, correct logger destination, no `SmartApi` import and no
   production logger activity. Test absent/disabled/unrecognized dotenv
   settings and fail closed before importing project modules.
2. Check `-I -S -B` dependency discovery, approved module origins,
   third-party/native versions, timezone availability and source hashes.
   Missing dependencies, unexpected origins, altered source, stale manifest,
   links or inaccessible OS controls must terminate explicitly.
3. Compare the **same unchanged code** in two independently controlled,
   credential-free temporary environments with the same explicitly set
   policy and dependency versions. Compare exact feature values, NaNs,
   all 60 masks, column order/dtypes/index/timezone and alignment tables,
   errors and labels. Do not use the real workspace `.env` as the baseline.
4. Include opening/structure boundaries, overnight stitching and prior
   levels; historical versus recorded availability, late/missing arrivals,
   invalid OHLC, exact successor, missing interval, target supersession and
   session/partition boundaries. Verify that feature results are invariant
   under future-candle tampering.
5. Confirm the provider gate still returns `UNKNOWN` and refuses fetch;
   verify no V1/production entry point points to the isolated launcher.
   Test cleanup, child crashes, cancellation and no partial success, plus
   unchanged hashes of any explicitly approved protected artifacts.

Mocks and Python-level audit hooks are useful observations but cannot prove
the absence of native network or filesystem activity; corroborate them with
the actual approved OS controls. Tests above are a plan, not results.

## Verification and restrictions

No tests or isolation prototype were run. The two terminal `find_spec`
probes did not import `dotenv`; distribution metadata and the installed
dotenv source were inspected as text. No project module or SDK was imported
or executed, no `.env` or credentials were read, and no broker/network call
was made. No source code, V1, raw data, processed data or calendar file was
changed. This report is the only file created.

## Final decision: NOT READY

The staged-subprocess design requires approved OS controls and synthetic
isolation/equivalence verification before implementation can be cleared.
