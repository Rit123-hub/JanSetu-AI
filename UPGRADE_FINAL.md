# JanSetu AI v1.0 — Integrated hackathon demonstration

Apply this upgrade on top of Agent 06. It preserves your SQLite database,
official organiser CSVs, memory index, SLA model, existing virtual environment,
Gemini API key and untouched files. Back up the project before extracting.
The archive contains code, tests and documentation, not private data.

## 1. Start the project (Windows PowerShell)

Stop Uvicorn (Ctrl+C), extract the ZIP into D:\JanSetu-AI, and allow file
replacement. From that directory, set a private local officer password (at least
12 characters) when prompted. Do not paste it in chat, Git, or source code.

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
To enable opt-in metadata-only export, create a Langfuse project, obtain your
project public/secret API keys privately, and set:

```powershell
$env:LANGFUSE_PUBLIC_KEY = Read-Host 'Langfuse public key'
$env:LANGFUSE_SECRET_KEY = [System.Net.NetworkCredential]::new('', (Read-Host 'Langfuse secret key' -AsSecureString)).Password
$env:LANGFUSE_REGION = "eu"
$env:JANSETU_LANGFUSE_EXPORT = "1"
```

Restart Uvicorn. Region may be eu, us or jp (choose your actual project
region). Only completed/error/review/interrupted workflow traces are exported:
random trace ID, generic agent names, stage outcomes and timestamps. No
ticket IDs, intake prompts, locality, evidence, policy category, citizen
codes, audio, or model keys. The server uses Langfuse's OTLP/HTTP JSON endpoint
with Basic Auth. Sources: https://langfuse.com/integrations/native/opentelemetry
and https://langfuse.com/faq/all/opentelemetry-logs-metrics-span-links.

Workflow center shows local/opt-in status, sent/failed counts and retry control.
Sent means the endpoint accepted the request, not that the trace was manually
confirmed in your dashboard. Check the actual Langfuse project before judging.
Export is asynchronous and failure never blocks case processing. Turning it on
also exports previously unsent workflow metadata. Disable with
`$env:JANSETU_LANGFUSE_EXPORT = "0"` and restart. No LangSmith integration is
needed; Langfuse is the selected observability provider.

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
