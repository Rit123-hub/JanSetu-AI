# Extension 10 — Policy-aware SLA model cache

## Problem and fix

Extension 09 correctly refuses to use a stale model after a policy switch, but
its single `ml/artifacts/sla_model.json` file is overwritten whenever another
version is trained. Extension 10 keeps a separately validated JSON artifact for
each master/history fingerprint. The normal local server automatically prepares
compatible models for V1–V4 at startup, before serving requests. A valid
existing legacy model is copied to the cache; the other versions are trained
locally using the original synthetic CSV history. A normal subsequent restart
reuses the validated files and their original training timestamps. Missing or
malformed cache files are repaired at startup when the required data and
predictive dependencies are available.

Stored, integrity-checked snapshots take precedence over bundled CSVs. Not-yet-
imported bundled versions are validated and prepared without activation. The
policy switch neither runs training nor uses a stale artifact. The cache files
are keyed by the full training fingerprint, not a mutable active-version flag.
The existing `JANSETU_SLA_MODEL` path remains supported as a legacy file; its
sibling `<stem>.by-policy/` directory holds the cache files. By default that is
`ml/artifacts/sla_model.by-policy/` (already ignored by Git). No generated model,
real grievance record, account detail, or service credential is included in the
ZIP or used as a training record. New fingerprints cannot authorize older
advisory results; prior prediction runs remain in the audit history. No policy,
SLA, closure, security gate, notification service or external contact is changed.

A ready model does not automatically score every case. Existing open cases whose
policy run changes require a new advisory prediction (`Predict SLA risk` or
`SLA intelligence → Run predictions`). Protected/review-only cases and unsupported
metadata stay unscored. Deadline monitoring remains available if dependencies,
training data, snapshot integrity or artifact writes fail. The fix prevents
routine V1–V4 switching from invalidating the model, rather than bypassing these
intentional protections. Cache files are regenerated on restart if data changes
or files are deleted; do not edit live snapshots or model files manually.

## Installation (Windows)

1. Finish Extension 09 checks and commit its staged source changes. Do not use
   `git add .`; keep credentials, local DB, artifacts and extraction folders out
   of Git. Stop all JanSetu-AI processes that use the database.
2. Extract this ZIP **outside** the Git repository. From the extracted directory:

       powershell -NoProfile -ExecutionPolicy Bypass -File ".\INSTALL_SLA_MODEL_CACHE.ps1" -ProjectRoot "D:\JanSetu-AI"

   The installer checks the exact Extension 09 integration source hashes, backs
   up `.env` and `data` privately beside the project, creates
   `feature/sla-policy-cache`, and stages only the named source/test/doc files.
   It does not commit, push, fit models, overwrite model artifacts or modify
   the database or `.env`. If a source differs, stop rather than force overwrite.

## Regression testing

Open a separate PowerShell terminal in the project. No real delivery or model
provider requests are made by these tests. They use temporary SQLite databases
and local model cache paths.

    cd D:\JanSetu-AI
    $env:JANSETU_SKIP_DOTENV = "1"
    $env:JANSETU_NOTIFICATION_MODE = "off"
    $env:JANSETU_LANGFUSE_EXPORT = "0"
    $env:GEMINI_API_KEY = ""
    & ".\.venv\Scripts\python.exe" -m unittest tests.test_sla_policy_models tests.test_predictive_agent tests.test_policy_switch -v

If dependencies are unavailable, install the project's existing predictive
requirements (`python -m pip install -r requirements-predictive.txt`).

    & ".\.venv\Scripts\python.exe" -m unittest discover -s tests -v
    Get-ChildItem .\tests\*_ui.cjs | ForEach-Object { node $_.FullName; if ($LASTEXITCODE -ne 0) { throw "UI test failed" } }

Close the testing terminal. Start the ordinary server from a new terminal
after tests pass; do not carry the temporary notification-off environment into
the live process.

## Browser acceptance

    cd D:\JanSetu-AI
    & ".\.venv\Scripts\python.exe" -m uvicorn backend.main:app --host 127.0.0.1 --port 8000

First startup may take several seconds longer to fit the missing models. Check
SLA intelligence → Model validation. It should say Trained. On Policy rules,
switch V4 → V1 → V2 → V3 → V4. Verify Model validation stays Trained after each
switch, and use Run predictions or Predict SLA risk for an eligible open case.
Previous scores do not carry over a changed case policy run. Return to the
intended active policy afterwards. If no model can be prepared, inspect the
startup warnings; use the explicit preparation command below if needed.

## Optional manual preparation and status

With the server stopped or after the initial database has been initialized,
use the actual DB path (and your actual data/model directory configuration):

    & ".\.venv\Scripts\python.exe" -m backend.agents.predictive_agent prepare-all --database data/jansetu.db

This reports each version as `trained`, `migrated`, or `reused`. It returns a
nonzero status if one or more versions could not be prepared, retaining the
valid models. It does not change the active policy. The normal server uses its
existing `.env` configuration, including a custom database, raw dataset or
artifact path; when invoking the CLI directly, ensure those same optional
path overrides are exported in the terminal environment. The older `train`
command remains available to explicitly refit one selected policy, refreshing
both its cache entry and the legacy path.

Windows installer acceptance and the real local server must still be checked
on the user's machine; automated tests are run against a reconstructed source
copy and synthetic datasets.
