# Extension 01 — Live policy and schema changes

This release is the first of the seven HackFusion 4 extensions and includes
the previously prepared Langfuse agent I/O improvements. It uses the supplied
synthetic V2–V4 snapshots in order and keeps the original three V1 CSVs, 800
history records, and case database. It never imports policy_cases.csv as live
grievances or retrieval history.

## Install on existing Windows project

Stop the running Uvicorn process. Back up the existing SQLite database.
Download the ZIP, extract it into a temporary folder, and from PowerShell run
the included INSTALL_EXTENSION01.ps1, specifying your existing project path.
The installer copies only the new/updated files, backed up locally first. It
never copies .env, .venv, .git, or a live SQLite database. If script execution
is blocked, use the manual file-copy instructions in the chat response.
Do not delete your existing installation.

```powershell
cd D:\JanSetu-AI
.\.venv\Scripts\python.exe -m unittest tests.test_live_policy -v
.\.venv\Scripts\python.exe -m unittest tests.test_langfuse_agent_io -v
.\.venv\Scripts\python.exe -m uvicorn backend.main:app --reload --host 127.0.0.1 --port 8000
```

The existing SQLite initializer adds three tables automatically: policy_snapshots,
policy_update_log, ticket_policy_context. Old tables and records are not
replaced. No new Python packages or PostgreSQL migration are required.

## Live demo

1. Start at V1 in a fresh demo database or your existing V1 installation.
2. Report a fictional C001 pothole in Nanded (choose Nanded taluka; consent to
   Gemini classification). Note the tracking ID, original submission time,
   Public Works Department and five-day SLA. If the classifier does not assign
   C001, choose an unambiguous fictional pothole description and reassess with
   consent. A grievance may be reviewed but never auto-closed.
3. Sign in as officer, open **Policy rules**, choose **V2**, and click
   **Validate & activate**. Confirm activation. Do not restart the server.
4. Open the original ticket. Road Inspection Cell now owns the default route;
   the deadline is original submission + 4 days. Nearest public landmark is
   required. In Track grievances, enter only the missing landmark and authorize
   the update with the original citizen verification code. The ID is unchanged.
5. Back in Policy rules, select each invalid V3 variant and activate. Each
   should reject with a row/cause; V2 remains active. Repeated V2 is unchanged.
6. Activate valid V3: the same Nanded C001 has a two-day SLA and additionally
   asks whether access is blocked. The evidence mode is before/after photos.
7. Activate V4: the Nanded C001 SLA becomes three days and days_seen is now
   required; supervisor/senior policy windows are 12/6 hours. Answers already
   provided are preserved and revalidated using the new schema.
8. Try a C001 case in Bhokar while V2 is active to see the local override
   (D001, three days); a Hadgaon case additionally requires human review.

All updates are fictional. The version change is authorized by the signed-in
local officer and is atomic. The entire proposed policy snapshot is validated
before activation; the version log and open-case reevaluation occur in one
SQLite write transaction. The original submission date and prior policy runs
remain in the database. Existing stale assigned mock orders are cancelled and
retained for audit, with no automatic replacement or dispatch. Pending citizen
confirmation affected by changed policy reopens for fresh review. Closed
history remains unchanged; current protection rules also mask its displays.

New rules retain master protection even when local require_review=False.
Missing or invalid fields are reported for the existing case, not treated as
a new submission or silent consent. Urgent/overdue open cases remain visible
for human review. All mock completion gates, citizen verification and Langfuse
privacy-safe allowlists are preserved. Langfuse should be tested with new traces.

## Scope and later extensions

The supplied before_after evidence mode blocks mock or manual completion
until Extension 04 implements paired evidence collection and human review.
The officer_note mode requires an officer work note; automatic completion
is deliberately blocked and a manual note-based resolution remains available
subject to existing safety and work-order rules. The V4 escalation windows
are loaded, shown and validated now; actual multi-level escalation timers
and notifications belong to Extension 07. On changing policy the old SLA
model may be stale; runtime safely uses deterministic deadline-only forecasts.
The validated V1 vector index may be reused for a permitted subset; newly
protected rows are excluded. It is not rebuilt or queried with new citizen
data during activation. No new authorization levels beyond the existing
authenticated demo officer were introduced in this extension.

Tests: 112 backend unit/integration tests plus six UI scripts, including a
local comparison of all 24,000 independent policy examples (8,000 per version).
These are offline/mocked external-service tests, not proof of a live external
Gemini or Langfuse session. The supplied sample dates are used for the batch
checks; the running app computes deadlines from its actual original submission
timestamps. No external government action is performed.
