# Extension 07 — Reopening and escalating missed deadlines

## What this implements

- A citizen dispute of a reported resolution, including a previously citizen-confirmed
  closed case, reopens **the same tracking ID**. The private verification capability
  and current resolution-event anchor are checked. An exact retry of an already
  processed dispute returns the existing state; a stale retry cannot reopen a later
  resolution.
- Duty officer → supervisor → senior officer. A dispute or missed service deadline
  advances exactly one level. The next deadline uses the current policy's supervisor
  or senior window (V1 defaults 24 / 12 hours; live policy may change them).
- Deadline triggers are keyed to the issued deadline revision; dispute triggers are
  keyed to the resolution event. SQLite write transactions and unique trigger keys
  prevent duplicate escalation or notification.
- A senior-tier missed deadline flags human intervention. It does not invent another
  owner tier, auto-close the case, or repeatedly notify for that same deadline.
- Original submission, initial service deadline, current policy deadline, every
  previous issued deadline and reason, owner, citizen history and prior field
  evidence remain connected to the original ID. A live-policy revision can recalculate
  the duty-level deadline from the original submission; existing elevated deadlines
  are retained and subsequent tiers use current policy windows.
- **Case accountability** in the officer workspace contains the current owner,
  deadline, owner notification inbox (with acknowledgement), full case and escalation
  timeline, and links to retained evidence. The citizen tracking page shows current
  accountability and requires a valid code to dispute.
- Deadline monitoring runs periodically and can be checked manually. It also checks
  before accepting a resolution. It pauses during citizen verification/closure;
  Extension 05 owns citizen reminders. Silence never confirms resolution.
- Protected cases are withheld from this local routing/notification workflow;
  unknown or low-confidence categories do not invent an original service deadline.
  A non-protected citizen dispute without a category goes to the coordinator-level
  supervisor and gets a default review window. Existing historical disputes are not
  replayed automatically on upgrade. Older open cases with reliable policy deadlines
  can escalate on the first monitor scan.
- Owner notices are durable **in-app demo notifications**, not real SMS/email or
  real departmental dispatch. The existing shared officer sign-in represents all
  three fictional owner roles; no independent real officer identities or external
  delivery are claimed. Case responsibility is separate from department task owners
  and mock work order assignees. Agent 05 remains advisory and shows original SLA.
  There is no automated closure, evidence approval, physical repair or new grievance
  created by an escalation. Old evidence is retained but not automatically approved
  for a reopened cycle.

## Installation

Use the incremental installer from the delivery ZIP against the verified merged
main snapshot (Git commit beginning 5bac0ba). Stop all running JanSetu servers first.
The installer creates a private local backup of .env (if present) and data, checks
the full base tracked source tree and all replacement hashes, then creates
feature/case-accountability and stages only the extension's changes. It never
writes into .env, .venv, database or other existing untracked installation files.
No commit, push or database migration occurs in the installer. The two new tables
are additive when the server next initializes a database.

## Automated tests (Windows PowerShell, in D:\JanSetu-AI)

Use a terminal dedicated to testing. Prevent the saved .env from loading; no live
providers or actual notifications are needed.

    $env:JANSETU_SKIP_DOTENV = "1"
    $env:JANSETU_NOTIFICATION_MODE = "off"
    $env:JANSETU_LANGFUSE_EXPORT = "0"
    $env:GEMINI_API_KEY = ""
    & ".\.venv\Scripts\python.exe" -m unittest discover -s tests -v
    Get-ChildItem .\tests\*_ui.cjs | ForEach-Object { node $_.FullName; if ($LASTEXITCODE -ne 0) { throw "UI test failed" } }

Tests build their own temporary SQLite cases. Expected: 191 Python tests and 13
Node frontend scripts, including actual concurrent trigger processing, stale
retries, independent simulated clocks, policy updates, evidence retention,
protected cases, citizen authentication and the original integrated suite.

## Required demo: isolated database, same original source folder

Do not use the user's 36-case database for the synthetic test. Use port 8001 and
an explicitly named validation DB to avoid confusing original data and browser
tracking lists. In the same test terminal:

    $env:JANSETU_DB = "D:\JanSetu-AI\data\extension07-validation.db"
    $env:JANSETU_OFFICER_PASSWORD = [System.Net.NetworkCredential]::new('', (Read-Host 'Choose a temporary demo password (12+ characters)' -AsSecureString)).Password
    & ".\.venv\Scripts\python.exe" -m uvicorn backend.main:app --host 127.0.0.1 --port 8001

1. Sign in → **Case accountability** → **Create dispute demo**.
2. Note the case ID, original submission, original deadline and **Duty officer**;
   it starts awaiting citizen confirmation with a fictional repair report.
3. Click **Open citizen tracking**; the demo citizen code is saved in the browser.
   Add an optional reason and click **Still unresolved**. Even while signed in
   as officer, the independent citizen capability is required.
4. Return to **Case accountability**. The case must remain **Reopened** with the
   identical ID, Supervisor, new deadline, and an unread notification to that owner.
5. Click **Advance past current deadline**. The isolated case clock moves just
   past the supervisor deadline, and the Senior officer receives a new deadline
   and in-app notice. The same timeline shows dispute and deadline escalation.
6. Click **Advance past current deadline** once more to show **Human intervention
   required**. Rechecking the deadlines produces no duplicate notices. The ticket
   remains open. Optionally acknowledge a notice in the inbox.

The demo explicitly uses a 24/12-hour fictional schedule, and advances only that
one synthetic case. It cannot change the real application's clock or other cases.
For the original project after testing, stop the test server, open a **new** terminal
(to restore normal .env loading), explicitly set JANSETU_DB to
D:\JanSetu-AI\data\jansetu.db, and use port 8000. Verify the original database and
keep the backup before committing. The initial real monitor may escalate overdue
open cases according to their validated current policy; it never closes them.

## Git

Review the staged changes and run tests before committing. Push the feature branch
with a normal non-force push, open a PR to main, and merge only after verification.
Never use git add . because the user's existing untracked installation archives
and nested project remain present.
