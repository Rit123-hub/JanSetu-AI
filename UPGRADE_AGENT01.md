# JanSetu AI — Agent 01: Conversational Intake
Apply this patch only after the Phase 2 portal upgrade. Back up any custom source code,
stop Uvicorn (Ctrl+C), then extract the archive directly into D:\JanSetu-AI.
Replace the included source files. The archive contains no database, .venv or credentials.
The existing SQLite DB gains a new intake_runs table when the server starts; existing tickets
are preserved. No new Python packages are required.

## Start with a Gemini key
Visit https://aistudio.google.com/apikey and create a key. In your **VS Code PowerShell**
terminal, enter:

```powershell
$secret = Read-Host "Enter your Gemini API key" -AsSecureString
$env:GEMINI_API_KEY = [System.Net.NetworkCredential]::new("", $secret).Password
Remove-Variable secret
$env:GEMINI_MODEL = "gemini-3.5-flash-lite"
.\.venv\Scripts\python.exe -m uvicorn backend.main:app --reload --host 127.0.0.1 --port 8000
```

Never share the key in chat, screenshots, source code or GitHub. The env variables
are process-local; repeat configuration after opening a new terminal. To use a
different model your project supports, set GEMINI_MODEL before starting the server.
Provider quotas/availability vary.

## Test
Open http://127.0.0.1:8000, press Ctrl+F5, and select Report a problem.
Set Intake engine to Gemini — AI-assisted extraction. Check the consent box.
Use only fictional text.

1. Send "A fictional water pipeline has been leaking for the last three days."
2. The agent should extract issue/duration and ask which locality is affected.
3. Send "Demo Ward 04, near the fictional bus stop."
4. Check the editable draft. The citizen can correct the complaint and locality.
5. Confirm & submit: this is the only operation in this UI that creates a ticket.
6. Open Audit & agents to view actual successful or failed Gemini calls and measured latency.
7. The local mode remains available when offline, without sending anything to Gemini.

The Gemini API currently documents structured output in the Interactions API:
https://ai.google.dev/gemini-api/docs/structured-output
The adapter uses the documented REST endpoint with an environment-only key,
stateless requests (store=false), server-side Pydantic validation and metadata-only local logging.
Requests can still be processed by the provider subject to its terms; do not submit real complaints.
The limited email/number redaction is not a guarantee of anonymity. The local app has no authentication.

## Automated checks

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
```

18 backend tests pass in the development environment using mocked HTTP provider
responses. This verifies logic and request format, not live Gemini availability.
JavaScript syntax is checked; the browser layout remains to be verified on your computer.

## Scope
* Actual API adapter, context-aware structured extraction, language-appropriate
  deterministic missing-field prompts, editable draft, explicit confirmation.
* Category and sensitivity are descriptive hints, never official policy or authorization.
  Only locality and complaint are persisted on confirmation in the existing schema.
* No voice transcription, other five agents, official policy enforcement, PostgreSQL,
  role-based authorization, or Langfuse integration yet.
* The local audit stores IDs, model code, result and measured latency only, not prompts/output.
* Obtain the real grievance_category_master.csv, mock_grievance_history.csv and
  department_directory.csv next. They are needed to implement official categories and RAG.
