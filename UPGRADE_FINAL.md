# JanSetu AI v1.0 — Integrated hackathon demonstration

Apply this upgrade on top of Agent 06. It preserves your SQLite database,
official organiser CSVs, memory index, SLA model, existing virtual environment,
Gemini API key and untouched files. Back up the project before extracting.
The archive contains code, tests and documentation, not private data.

## 1. Start the project (Windows PowerShell)

Stop Uvicorn (Ctrl+C) and back up your existing project. This full portable
archive has a JanSetu-AI top-level folder; extract it to D:\ (or use the parent
of your existing project directory) and allow the matching source files to be
replaced. Do not delete the existing folder: the ZIP deliberately omits .env,
.git, .venv, data/jansetu.db and caches. Preserve those local files, including
your current Langfuse configuration and officer password. For a clean install,
use the setup commands in README.md and configure credentials privately.

From D:\JanSetu-AI, set a private local officer password (at least 12 characters)
if not already configured. Do not paste it in chat, Git, or source code.

```powershell
$env:JANSETU_OFFICER_PASSWORD = [System.Net.NetworkCredential]::new('', (Read-Host 'Choose officer password (12+ characters)' -AsSecureString)).Password
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
.\.venv\Scripts\python.exe -m uvicorn backend.main:app --reload --host 127.0.0.1 --port 8000
```

Keep your existing Gemini variables (or configure the key using the previous
instructions if running a new terminal). No additional dependencies are needed.
Refresh http://127.0.0.1:8000 with Ctrl+F5. Select Officer sign in and enter
your private password. No default password is provided. Without the password,
administrative APIs fail closed while citizen services remain available.

## 2. Main demonstration

1. Use the citizen conversation in English/Hindi/Marathi; submit a fictional
   routine streetlight or pothole complaint with Gemini policy consent.
2. The reviewed registration is persisted, policy is assessed, and an
   advisory-only workflow is queued automatically. The browser stores the
   private verification code issued at registration. Copy/save it securely.
3. Sign in to the officer workspace, open Workflow center and inspect the six
   stages. Agent 01 records confirmed registration (not a fabricated Gemini
   call); Agent 02 checks the saved policy against today's category master;
   Agent 03 retrieves historical evidence locally; Agent 04 scans possible
   duplicates; Agent 05 evaluates SLA risk or deterministic deadline;
   Agent 06 waits for the officer. The worker runs every two seconds.
4. Open the case in Officer dashboard. After the advisory run, click
   Run + mock resolution and explicitly confirm. The workflow reruns analysis
   and rechecks policy before action. No action on missing evidence index,
   failed/blocked analysis, changed policy, current duplicate candidates,
   restricted ticket or invalid state. Review candidate associations and
   confirm groups in Duplicate incidents first. For separate incidents,
   review the current candidates and use Agent 06's manual explicit-review
   control; the unified workflow intentionally stops if new matches exist.
5. Action center shows the mock order and local receipts. The status becomes
   Awaiting confirmation. In Track grievances, enter the independent citizen
   verification code if it is not already saved in that browser, then Confirm
   resolution or Still unresolved. An officer login alone cannot confirm.
6. A fictional restricted case never enters the automated analysis/action
   stages. Protected details remain withheld; specialized human-review
   resolution is out of scope for this demo.
7. Background SLA monitoring updates a persisted snapshot every 60 seconds
   by default. It does not send notifications or change ticket status.
   Use JANSETU_MONITOR_SECONDS (30–3600) to configure the interval.

### Existing cases (migration)

Old tracking IDs still work for ordinary random-ID tracking. The previous
version did not issue citizen verification codes, so old tickets cannot be
confirmed/reopened merely from their IDs. Prefer a new fictional case for
the full demo. If you need to recover an old fictional case, the trusted local
developer can explicitly issue a new code offline (never through the API):

```powershell
.\.venv\Scripts\python.exe -m backend.core.issue_demo_code YOUR_TRACKING_ID --confirm-fictional
```

Use the output privately as the verification code. This rotation invalidates a
previous code. The predefined JS-DEMO-* seed records are officer-only lookups
when logged out, because their IDs are predictable.

## 3. Optional real Langfuse traces

The default workflow audit is local and works without external credentials.
To enable opt-in Langfuse OTLP/HTTP JSON export, use your existing Langfuse
project secret key, project ID and region. If these are already configured
in your local .env file, keep that file unchanged. Otherwise set:

```powershell
$env:LANGFUSE_PROJECT_ID = Read-Host 'Langfuse project ID'
$env:LANGFUSE_SECRET_KEY = [System.Net.NetworkCredential]::new('', (Read-Host 'Langfuse secret key' -AsSecureString)).Password
$env:LANGFUSE_REGION = "eu"
$env:JANSETU_LANGFUSE_EXPORT = "1"
```

Restart Uvicorn. Region may be eu, us or jp (choose your actual project
region). The exporter sends terminal workflow runs via
`/api/public/otel/v1/traces` with Bearer authentication, the project-ID
header and ingestion-version 4, preserving the original transport.

Each new trace has a root span and six child observations of type `agent`.
Click each agent in Langfuse to inspect its structured Input and Output.
Inputs describe the operation and approved flags; outputs describe the
result, including retrieval and duplicate counts, SLA alert band, and mock
execution/confirmation status where available. Blocked, waiting, skipped
and error stages include a generic outcome. Interrupted recovery does not
replay mock actions and marks unconfirmed stages accordingly. No raw
ticket IDs, complaints, names, locality, prompts, retrieved documents,
policy rules, verification codes, audio, credentials or external API
responses are exported.

Run the focused offline export regression tests with:

```powershell
.\.venv\Scripts\python.exe -m unittest tests.test_langfuse_agent_io -v
```

Create a new fictional grievance and open the resulting trace. For example,
a routine advisory run should show Agent 06 waiting for officer authorization;
a policy-blocked run should show Agents 03–06 skipped. Older unsent records
without summaries show "not_recorded" rather than invented values; previously
sent traces are unchanged. Do not requeue successful old traces to add I/O.

Workflow center shows local/opt-in status, sent/failed counts and retry control.
Sent means the endpoint accepted the request, not that the trace was manually
confirmed in your dashboard. Export is asynchronous and failure never blocks
case processing. Disable with `$env:JANSETU_LANGFUSE_EXPORT = "0"` and restart.

Reference: https://langfuse.com/integrations/native/opentelemetry
and https://langfuse.com/integrations/native/opentelemetry/migration-to-v4.

## 4. Reliability and security boundaries

- Single-machine localhost fictional-data demo, single Uvicorn worker. The
  officer account is configured through an environment variable. Cookie is
  HttpOnly/SameSite Strict, expires after 8 hours; logout revokes the session.
  Cross-origin mutations and guessing attempts are limited. All administrative
  route families are protected server-side. Random tracking IDs are bearer
  read capabilities; private verification codes are separately hashed in SQLite.
- The browser saves the code in localStorage for convenience on a trusted
  demo device; do not use a shared/public device. Clear its site data after
  the demo. No account enrollment, identity proof, enterprise IAM, production
  secret management, TLS deployment, production privacy compliance, or
  specialized restricted-case review workflow is implemented.
- Persistent jobs are single-flight per ticket. Stale running jobs time out
  after 30 minutes and are marked interrupted rather than automatically
  replaying a potentially completed mock action. A monitor checks only
  eligible active cases; all actions require current policy and confirmation.
- Actual external department operations and auto-closure are prohibited.
  Trained models use synthetic history and scores are advisory.
- Regression tests substitute controlled Gemini responses and dense vectors;
  they verify logic, not live provider uptime or real-world model accuracy.

## 5. Git checkpoint and judging

```powershell
git status
git add .
git diff --cached --name-only
git commit -m "Integrate six-agent workflow, access controls and observability"
git push
```

Before committing confirm no .env, databases, official CSVs, generated model
artifacts, session tokens or keys are staged. The .gitignore already excludes
these. See docs/DEMO_SCRIPT.md for a short judging sequence.
