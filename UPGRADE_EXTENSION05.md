# HackFusion Extension 05 — Silent citizens and poor connectivity

Problem statement: save an unfinished report and resume it later; when a
connection drops, retain the confirmed submission, retry on reconnect and
create only one grievance/reference. Remind citizens when a reply is missing,
flag urgent cases for human attention, and never treat silence as agreement.

This builds on the Extension 04 release, preserving the six agents, active
policy, safety restrictions, evidence review and citizen verification.
Extension 03 code is not included. No new mandatory Python dependencies.

## Install in the existing project

Stop Uvicorn (Ctrl+C). Back up the database and commit or back up local source
changes first. Download the ZIP and extract to a temporary directory (not
inside D:\JanSetu-AI). The installer only copies the Extension 05 files and
verifies the original Extension 04 file hashes before modifying anything.
It refuses to overwrite conflicting changes. Existing .env, SQLite data,
.venv and Git history are preserved.

```powershell
$zip = "$env:USERPROFILE\Downloads\JanSetu-AI-Extension05.zip"
$temp = Join-Path $env:TEMP ("JanSetu_Ext05_" + (Get-Date -Format "yyyyMMdd_HHmmss"))
Expand-Archive -LiteralPath $zip -DestinationPath $temp
powershell -ExecutionPolicy Bypass -File "$temp\JanSetu-AI\INSTALL_EXTENSION05.ps1" -ProjectRoot "D:\JanSetu-AI"
cd D:\JanSetu-AI
.\.venv\Scripts\python.exe -m unittest tests.test_citizen_continuity -v
node tests/test_citizen_continuity_ui.cjs
node tests/test_offline_shell_ui.cjs
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
.\.venv\Scripts\python.exe -m uvicorn backend.main:app --reload --host 127.0.0.1 --port 8000
```

The server initializes the additive tables automatically; no database reset.
If Extension 03 is merged or shared files changed, stop on installer conflict.
Use a fresh branch and inspect the patch instead:

```powershell
git status
git switch -c feature/citizen-continuity
git apply --check "$temp\JanSetu-AI\EXTENSION05.patch"
```

If the check succeeds, `git apply "$temp\JanSetu-AI\EXTENSION05.patch"`.
If it fails, coordinate merging the overlapping files (especially database,
grievances, policy, orchestrator, main and frontend) with your teammate.
The patch includes the source, documentation and tests, not the installer.

## Demo 1 — Unfinished draft and offline registration

Use Chrome at the same origin throughout (http://127.0.0.1:8000, not a mix of
localhost and 127.0.0.1). Start online so the service worker can cache the
public app shell. The Application tab in Chrome DevTools should show the
service worker active. A reload once online helps establish control. On a
fresh browser the app must be loaded at least once online.

1. Go to Report a problem. Select Local guidance so the intake does not require
   live Gemini. Type a fictional complaint, e.g. "A pothole is damaging the
   fictional road near the public square." Send it. The page says the draft
   is saved on this browser.
2. Reload the page (Ctrl+R); open Report a problem or Resume saved draft.
   The conversation and any typed/edited text should remain. Enter the public
   locality Nanded. Review the draft, select Nanded taluka if appropriate.
3. Press F12, open the Network tab, select **Offline** from the throttling
   dropdown. Keep the page open. Click Confirm & submit.
4. The Pending submission panel shows that the confirmed request is saved on
   this device and awaits connection. No fake tracking ID is displayed.
   Reload while offline; after service worker activation the app shell and
   pending report should reappear. Clicking Retry while offline stays pending.
5. Select **No throttling / Online**. The saved request retries automatically,
   or use Retry saved submission. Once acknowledged, it moves to Track
   grievances with the server-issued tracking ID and private verification code.
6. Open the officer dashboard and check the new case. One confirmed intent
   creates exactly one ticket, one submission receipt and the same tracking ID.
   Repeat the backend test for the harder "server saved but response lost" case.

Gemini and policy classification need network/API availability. Offline local
intake produces an advisory editable draft; safety/policy checks still run on
the server when it receives the confirmed request. If a local submission lacks
Gemini consent or the provider is unavailable, an officer can assess the
fictional case when online, as in the previous extensions.

## Demo 2 — Silent citizen with a short demonstration waiting period

Default schedule: first reminder after 24 hours, urgent cases after 1 hour,
at most two reminders per waiting episode; urgent cases flagged at the urgent
threshold, other prolonged silence flagged after 72 hours. Urgent means
HIGH/CRITICAL policy priority or active SLA due within 24 hours. No external
notifications: reminders are durably delivered to the in-app tracking timeline.

For the judge demonstration set short thresholds in PowerShell **before**
starting Uvicorn. This accelerates the waiting periods without backdating
complaints or changing their actual SLA:

```powershell
$env:JANSETU_REPLY_REMINDER_SECONDS = "20"
$env:JANSETU_URGENT_REPLY_SECONDS = "10"
$env:JANSETU_REPLY_ATTENTION_SECONDS = "40"
.\.venv\Scripts\python.exe -m uvicorn backend.main:app --reload --host 127.0.0.1 --port 8000
```

1. With V4 active, submit a fictional pothole report (C001), have Agent 02
   classify it with consent, and intentionally leave one required answer
   missing. The Live policy panel shows which answer is required.
2. Sign in as an officer. Scroll the sidebar to **Citizen follow-up**.
   A waiting case should be listed with its priority and missing-details
   reason. Wait at least 10 seconds, then click **Check now**. A durable
   in-app reminder and an urgent human-attention flag are recorded.
3. Click Check now again immediately; no duplicate notification. After the
   appropriate second interval another reminder may be recorded, and after
   two no further reminder is created for the same waiting episode.
4. Open Track grievances for that case: the follow-up panel shows the reminder
   and requests missing details. Supply the missing information using the
   existing policy follow-up form. The missing-details wait disappears,
   while reminder history and the same tracking ID remain.
5. To demonstrate missing resolution confirmation, use an eligible fictional
   case that is already Awaiting confirmation. If none exists, use a new
   routine example that does not require before/after evidence (e.g. C004
   irregular water supply under V4, fill required fields and have the officer
   record the permitted mock/manual note). All policy and evidence restrictions
   still apply. Leave the citizen reply unanswered, go to Citizen follow-up,
   wait for the configured threshold and click Check now.
6. After reminders and human-attention flagging, the complaint must stay
   Awaiting confirmation, not Closed. A citizen confirmation or dispute still
   requires the private verification code. A dispute reopens the same ID;
   future resolution cycles can have a new follow-up episode.

Restore defaults for ordinary demonstration by stopping Uvicorn and removing
the three override variables before restarting:

```powershell
Remove-Item Env:JANSETU_REPLY_REMINDER_SECONDS -ErrorAction SilentlyContinue
Remove-Item Env:JANSETU_URGENT_REPLY_SECONDS -ErrorAction SilentlyContinue
Remove-Item Env:JANSETU_REPLY_ATTENTION_SECONDS -ErrorAction SilentlyContinue
```

## Implementation and safety boundaries

- One local unfinished draft and one confirmed outbox entry are stored in
  the same browser/origin. Recognized private text is masked; only fictional
  information should ever be entered. No audio, service credentials or raw
  provider records are saved by the draft mechanism. Browser storage is not an
  encrypted vault. Do not clear site data while a submission is pending.
- Secure random 256-bit request key is generated before the HTTP request.
  The original normalized body and key are stored together. Every retry uses
  that same key and body; failed or uncertain requests are never converted
  into new grievances. A definite 422 validation rejection can be repaired
  and resubmitted. Other permanent errors retain the request for inspection.
- The SQLite transaction inserts the report, citizen capability and receipt
  atomically. The receipt stores only key digest, keyed payload digest,
  ticket ID and processing state; it does not store the raw key, report body
  or plaintext verification code. Matching secret-key replay recovers the
  same verification code; a changed payload under the same key is rejected.
  The private key is a capability, not a tracking ID: never share or log it.
- A receipt processing claim coordinates concurrent calls, a bounded lease
  permits recovery after interruption, persisted policy runs are reused and
  initial advisory workflow enqueue is transactionally idempotent. Legacy
  API clients that omit Idempotency-Key still use the original registration
  behavior. Clients must reuse their secret key to obtain retry guarantees.
- The service worker caches only the static HTML application shell, never
  API responses, user data, credentials, photos or officer pages. Retry is
  driven by the active browser page (reconnect, retry button or backoff);
  a completely closed tab cannot run background retries. Opening the app
  again resumes the queue. A first-ever visit needs connection.
- Follow-ups are scoped to unanswered policy fields or a specific citizen
  confirmation episode. Two reminders at most per episode, with unique
  database constraints for retry and monitor safety. Urgent cases are
  flagged for officer attention; then long-unanswered routine cases too.
  Notification content is generic. Protected grievances are excluded from
  this routine follow-up view and remain on their separate human-review path.
- A reply, status change or new confirmation episode ends/supersedes the
  previous wait. The original ticket and audit events remain. Follow-up
  monitoring does not update ticket status, escalate ownership, bypass
  evidence, schedule live communication or create work orders. Extension 07
  is separate.
- Officer-only follow-up dashboard / manual check endpoint; citizen-facing
  status contains only generic waiting kind and counts, not private keys.
  No draft, receipt capability, verification code or reminder text is added
  to Langfuse.
- Local SQLite implementation, not multi-device synchronization, production
  notifications or guaranteed delivery while the browser is closed. Gemini
  cannot work without network. A new intentional report gets a new key;
  duplicate detection is separate from idempotent retries.

## Tests

The new backend test suite covers atomic registration, key/payload binding,
concurrent retries, interrupted receipts, repeat policy/workflow avoidance,
invalid requests, urgent and routine silence, deduplicated reminders, citizen
confirmation, reopening, protected cases, and officer access. Node-based
tests cover draft recovery, pending retries and shell caching. The optional
Chromium script can run on a machine with Playwright browser binaries:

```powershell
.\.venv\Scripts\python.exe -m pip install playwright
.\.venv\Scripts\python.exe -m playwright install chromium
.\.venv\Scripts\python.exe -m tests.check_offline_browser
```

The optional real-browser check needs a runnable Chromium binary. It could
not run in the build environment; verify the above Chrome demo locally.
