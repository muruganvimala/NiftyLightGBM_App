# Phase 2.2 — V1 model bundle verification plan

## Status

**Planning only; model verification and inference have not been performed.**
Proceed only after separate authorization and approval of the artifact origin,
restricted environment, dependencies and synthetic test. Matching hashes do
not make a pickle safe or establish model quality.

## Artifact identity

Read-only SHA-256 calculations match the values recorded in the
[Phase 2.1 assessment](./PHASE_2_1_LIGHTGBM_INTEGRATION_ASSESSMENT.md):

| Artifact | Size | SHA-256 |
| --- | ---: | --- |
| `models/nifty_lightgbm.joblib` | 495,709 bytes | `93b02124e8b7560cbe3474919dd208bcae243b00a8e5e4f914525463829d9170` |
| `models/nifty_feature_schema.json` | 1,790 bytes | `d72300c84299789e795ccbebb5a846e4d612d4ae05b018513e8ebe5213ce8c46` |

These are comparisons to a prior local observation, not an independently
authenticated release manifest. Obtain owner confirmation and a trusted
reference before allowing deserialization.

## Bundle format: expected versus observed

[`ModelManager.save`](../src/training/model_manager.py) writes a joblib
serialization of the following dictionary; its loader accepts a dictionary
containing at least these keys and requires `format_version == 1`:

```text
model           fitted estimator
feature_names   ordered feature-name list
classes         class list
format_version  1
```

The training source supplies `[0, 1, 2]`, and the sidecar declares 75 ordered
names and `0=DOWN`, `1=SIDEWAYS`, `2=UP`. Neither source nor sidecar proves the
contents of the present bundle. A read-only, non-deserializing opcode probe
observed pickle protocol 4, a dictionary start, and a
`lightgbm.sklearn.LGBMClassifier` reference. The probe stopped at byte 494159
on joblib array data; it did **not** inspect the remaining metadata. The
bundle's actual keys, embedded feature names, classes, version, fitted state
and class order remain unknown.

`joblib.load` can execute arbitrary code *before* any format checks. Do not
load an untrusted artifact, and do not treat successful post-load validation as
protection against malicious deserialization.

## Python and dependencies

The project README specifies Python 3.11+. The existing requirements declare:

| Package | Project minimum |
| --- | --- |
| pandas | 2.1 |
| numpy | 1.26 |
| lightgbm | 4.3 |
| scikit-learn | 1.4 |
| joblib | 1.3 |
| python-dotenv | 1.0 |
| smartapi-python, logzero, websocket-client, pyotp, matplotlib, requests | See [`requirements.txt`](../requirements.txt); not all are needed for direct model inspection. |

These are lower bounds, not a tested compatible combination. Exact Python,
LightGBM, scikit-learn, NumPy, pandas, joblib, native library, OS and
architecture versions used to create the current artifact are not established
by the inspected training configuration. No package versions were installed,
imported or certified in this phase.

Before verification, recover a trusted training-environment manifest where
possible and approve an exact compatible, offline-provisioned runtime. Record
the interpreter build, platform and installed distribution versions inside the
restricted environment. Missing or incompatible version provenance is a
blocker, not permission to guess or install packages silently. This is separate
from the VS Code-selected interpreter, which was not assessed.

## Import and side-effect risks

- `predict_latest` and `ModelManager` import `config.settings`, which calls
  `load_dotenv` at import time and constructs environment-backed settings,
  including credential fields. Passing a model path or `current_time` does
  not prevent those imports.
- The direct feature builder and validators do not initialize the project
  logger themselves. Importing `DataCleaner` or `main.py` follows the logger
  and calendar chains; `get_logger` creates a logs directory and may attach a
  rotating file handler. `main.py predict` also writes the latest prediction
  file. Do not run that CLI for this plan.
- Disabling dotenv alone does not remove inherited environment values or
  prevent logging. The previously observed `PYTHON_DOTENV_DISABLED` behavior
  applies only to the inspected dotenv version, not every allowed version.
  Python `-I` alone neither enforces network denial nor reliably provides all
  required dependencies.

## Proposed restricted environment — not yet established

1. Use an owner-approved disposable VM or equivalent **OS-enforced** isolation:
   non-admin identity, networking disabled including host/loopback access,
   no host shares, no inherited credentials or tokens, and no access to the
   original workspace, user profile, `.env`, datasets, model directory, logs
   or broker resources. Configure external controls and audit them before
   placing the artifact inside; a Python monkey-patch is not a security
   boundary. Verify that outbound and local connections and forbidden file
   access fail.
2. Provide only a vetted interpreter and approved, pre-provisioned
   dependencies; do not install anything as part of this phase. Construct an
   allowlisted environment from scratch, disable user-site/path injection,
   use controlled temporary storage, and verify import origins. Use Python
   isolation flags where compatible, but do not claim those flags alone
   provide a sandbox.
3. Copy only the two approved artifacts read-only into the isolated area.
   Verify their hashes against the trusted manifest immediately before use;
   preferably hash the exact immutable bytes passed to `joblib.load` through
   a verified supported in-memory file interface. If that interface cannot be
   demonstrated, stop rather than leave a hash/load race. Do not load from
   the original workspace. Hash original and staged files again afterward,
   without using deserialization, to detect accidental changes.
4. For direct bundle checks, a small separately approved verifier can import
   `joblib` and the vetted dependency stack without importing project settings.
   For the later full-pipeline test, stage the minimal **byte-identical**
   project sources with recorded hashes in a separate private root. Resolve
   dotenv and logging side effects first, prove no `.env` or credentials are
   accessed and no production path is writable, and retain the original
   feature/gate semantics. If those controls cannot be demonstrated, stop;
   do not duplicate or patch feature logic as a shortcut. See the prior
   [import-isolation investigation](./STAGE_3_1_IMPORT_ISOLATION_INVESTIGATION.md).
5. Apply bounded CPU, memory, process and time limits. Capture only minimal
   synthetic results and diagnostics in temporary storage; do not save or
   rewrite the model, schema, datasets, or production predictions. Log the
   environment, source/artifact hashes and pass/fail results without secrets.
   Remove only explicitly identified temporary files after owner-approved
   verification.

These are requirements for a future environment, not claims that one exists
or has been tested here. A matching model hash alone is not a substitute for
artifact provenance or an OS security boundary.

## Verification sequence after approval

Stop on any missing evidence, unexpected type, exception, warning suggesting
incompatibility, or mismatch; do not fall back to a model or schema.

1. Verify the trusted artifact hashes, runtime and isolation controls before
   any load. Deserialize **only** the copied trusted bundle in the restricted
   process. Confirm it is a dictionary with required keys and version `1`;
   record any extra keys without treating them as proof of compatibility.
2. Parse the copied JSON sidecar as data. Check it has 75 unique names, target
   `target`, and the documented class mapping. Compare the embedded
   `feature_names` **exactly in order** to the sidecar; no set-only comparison.
3. Verify that `model` is a fitted, compatible LightGBM classifier. Compare its
   feature count and model/booster feature names, where provided by the
   approved LightGBM version, to the embedded ordered list and sidecar.
   Unavailable or inconsistent evidence is a blocker.
4. Confirm the embedded `classes` are the Python numeric values `[0, 1, 2]`
   expected by the current mapping; inspect `model.classes_` and normalize its
   scalar types only for comparison. Verify its order equals the embedded
   list and the sidecar maps each index to DOWN/SIDEWAYS/UP. The current
   prediction code zips probabilities with bundle classes without checking
   the estimator's class order, and calls `int(model.predict(...)[0])`;
   class-label incompatibility must fail closed.
5. For a synthetic feature row, assert `predict_proba` returns shape `(1, 3)`,
   all values are finite and in `[0, 1]`, and the sum is approximately one
   using a documented floating-point tolerance. Associate column `i` with
   `model.classes_[i]` only after order validation. Compare `predict()` with
   the class or tied classes having maximum probability; ties do not prove
   column identity. One sample cannot independently prove semantics for all
   possible inputs.
6. If the separately approved full-pipeline check passes its isolation gates,
   compare `predict_latest`'s named probabilities and direction to the direct
   estimator results for the same feature row. Verify each DOWN/SIDEWAYS/UP
   value, probability sum, maximum, candle timestamp and output shape.
   Unavailable/error results are not success and must not be filled with
   fabricated values.

## Proposed one-input synthetic test

Reuse the fixture construction described by
[`test_prediction_availability_gate.py`](../tests/test_prediction_availability_gate.py)
without importing that test module or using its fake classifier. In memory,
construct 50 five-minute IST-indexed synthetic OHLCV rows from 09:15 through
13:20 on a fixed synthetic date. For row `i = 0..49`, use
`close = 100 + 0.1*i + sin(i)`, `open = close - 0.03`,
`high = close + 0.1`, `low = close - 0.1`, and `volume = 100 + i`.
Set `current_time` to the same date at 13:25 IST. These are fabricated
test-only values, not market candles.

Run the staged existing feature builder, require a complete latest row and the
exact 75 ordered columns, then perform the checks above with this **one
synthetic input**. The first 50-bar window is the existing minimum; it does not
justify truncating real longer blocks because recursive indicators depend on
their earlier history. Do not persist the fixture. The existing test uses a
fake classifier and therefore is not evidence that the actual model works.

## Current verification and limitations

Only artifact hashing, source/sidecar inspection and a non-executing,
incomplete pickle-opcode scan were performed. No model was deserialized or
executed, no inference was run, no packages were installed, and no broker,
database, `.env`, credentials, dataset or production artifact was accessed
for execution or changed.
