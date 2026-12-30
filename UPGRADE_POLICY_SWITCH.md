# Extension 09 — Policy version management (V1–V4)

This incremental upgrade is based on Extension 08 and the existing role portals.
It makes the administrator's policy version selection reversible, while keeping
the original sequential snapshot import workflow and validation tests.

## How to use

1. Sign in as administrator (existing username/password).
2. Open **Policy rules**.
3. In **Live policy & schema updates**, find **Switch active policy**.
4. Select a previously validated version: V1, V2, V3 or V4.
5. Click **Switch policy version** and confirm.
6. The active badge, category master, new complaint policy, open-case review and
   version history update immediately. No restart is needed for subsequent switches.

V1 is the original validated base CSV master. V2, V3 and V4 are the stored
snapshots that were imported and validated earlier. The initial import flow
still requires sequential activation (use the separate Import and validate
a new snapshot controls). If you have already reached V4, all four versions
are available to switch directly. Invalid imports remain available for the demo
and are rejected as before. Missing or corrupted snapshots are refused.
A stale browser tab must refresh and explicitly confirm again.

## Database preservation and behavior

The first server startup creates an additive active-policy pointer table,
a retained-protection table and a combined protection view. For an existing
database, the pointer starts at the last previously imported policy (V4 in the
current project); it does not reset to V1. The active pointer persists across
server restarts. The three imported snapshot rows remain immutable, and every
successful/rejected switch is logged. Same-version switching changes nothing.
The switch and open-case reassessment are one SQLite write transaction: a
failed reassessment leaves the prior active policy and case records unchanged
apart from the rejected-operation audit entry.

- Citizen accounts, ownership links, verification codes, stored complaint text,
  original submission dates, case IDs, previous decisions and history are kept.
- Open grievances receive a new policy assessment using the selected snapshot.
  Effective duty-tier service deadlines are recalculated from the original
  submission. Prior original deadlines, already-issued supervisor/senior
  deadlines, escalation levels and notices are retained. Simulated demo clock
  schedules remain isolated.
- A category absent in an older version has no current rule or invented SLA;
  it goes to human review. Its classification ID is retained so re-selecting
  a version containing the category can restore the rule without a model call.
- Existing protected cases are never made routine by switching backwards,
  including closed cases whose previous active master required protection.
  No closed-case policy runs, status or event history are rewritten. If a
  non-protected closed grievance is later reopened, it is reassessed against
  the then-active policy.
- Assigned mock work orders for affected open cases are cancelled (not deleted).
  Pending citizen confirmations return to review. Evidence, completed work
  records, department task history and prior advisory results are retained;
  old results/approvals tied to a prior policy run cannot authorize new actions.
  Existing department tasks may require manual review/reassignment.
- No automatic closure, real external dispatch, provider call or predictive
  training is performed by the switch itself. The existing background
  monitors continue working under the active policy.

## Predictive intelligence

A model trained against a different category master may become stale after
switching. Deadline monitoring still works. If the SLA intelligence page
shows Setup needed, train against the currently active policy database
(with your normal project environment and the local server already initialized):

    & ".\.venv\Scripts\python.exe" -m backend.agents.predictive_agent train --database data/jansetu.db

If the server uses a custom database path, supply that exact path instead.
The optional database argument reads the active policy, not citizen records;
training continues to use the original synthetic history, and writes only
the existing model artifact. No training happens automatically. The original
CLI without --database still trains against the V1 master.

## Installation

Complete the Extension 08 checks and commit its staged source before installing.
Stop all local JanSetu processes using the database. Extract the ZIP outside
the Git repository, then run from the extracted directory:

    powershell -NoProfile -ExecutionPolicy Bypass -File "INSTALL_POLICY_SWITCH.ps1" -ProjectRoot "D:\JanSetu-AI"

The installer checks the package and relevant committed source hashes, backs
up .env and data in a private directory beside the project, creates
feature/policy-switching and stages only the named files. It does not commit,
push, modify the original data, or change .env. The additive schema initializes
when you start the ordinary server.

## Regression tests

From the project folder:

    Get-ChildItem .\tests\*_ui.cjs | ForEach-Object { node $_.FullName; if ($LASTEXITCODE -ne 0) { throw "UI test failed" } }

In a separate testing terminal (do not start the normal server from this
terminal with live services disabled):

    $env:JANSETU_SKIP_DOTENV = "1"
    $env:JANSETU_NOTIFICATION_MODE = "off"
    $env:JANSETU_LANGFUSE_EXPORT = "0"
    $env:GEMINI_API_KEY = ""
    & ".\.venv\Scripts\python.exe" -m unittest discover -s tests -v

Tests use temporary isolated SQLite databases and synthetic records.
Close the test terminal, then start your usual server from a new terminal.

## Browser acceptance

- Open the app and Ctrl+F5 if the old shell is cached. Do not clear site data.
- Verify the policy badge initially still says V4.
- Choose V1 in the new Switch active policy selector and confirm. Verify
  active V1, original master category count, and unchanged tracked IDs.
- Switch to V2, V3, and V4. The existing policy history expands; earlier
  versions are not reimported, and the stored snapshots are not erased.
- Verify citizen sign-in and existing account-owned complaints still work.
- Check existing protected cases remain protected, closed cases remain
  closed, missing categories show human review, and any stale predictions
  are not treated as valid.
- Return to the intended policy version and, only if required, retrain the SLA
  model with the command above.

Automated backend and frontend scripts were tested in a separate scratch copy.
The real Windows installer and interactive browser acceptance still need
verification on your machine.
