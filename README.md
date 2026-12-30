# JanSetu AI

Agentic AI-powered multilingual grievance redressal prototype for HackFusion 4.
**Fictional data only. Local demonstration, not an authenticated government
system.** Do not enter real complaints, personal identifiers or contact details.
Do not contact the dataset's mock department endpoints.

## Current milestone

| Agent | Implementation |
|---|---|
| 01 — Conversational intake | Text and consent-based Gemini audio transcription, editable draft, citizen confirmation (English, Hindi, Marathi) |
| 02 — Safety and policy | Validated organiser category master, Gemini classification, deterministic restriction and confidence checks |
| 03 — Case memory | Local 384-dimensional multilingual E5 embeddings; persisted vector corpus; FAISS exact cosine retrieval (explicit NumPy fallback); optional source-cited Gemini evidence brief |
| 04 — Duplicate detection | Local semantic/location/time scoring, officer-confirmed incident associations, preserved individual tracking IDs |
| 05 — Predictive intelligence | Ridge duration regression, logistic SLA-risk classification, chronological evaluation and demo deadline alerts |
| 06 — Mock action execution | Policy-gated simulated department work orders, local receipts, incident-aware coordination, SLA escalations and independent citizen verification |

The v1.0 local demo includes persistent six-agent orchestration, automatic
advisory analysis on submission, authenticated officer operations, independent
citizen verification codes, a periodic SLA monitor and optional metadata-only
Langfuse OTLP trace export with privacy-safe Input and Output for each of the
six agents. No retrieved precedent can authorize closure or
override policy. Mock actions still require explicit officer approval.
See [UPGRADE_FINAL.md](UPGRADE_FINAL.md) and [DEMO_SCRIPT.md](docs/DEMO_SCRIPT.md).
This is not production deployment or a real government integration.

## HackFusion Extension 01

Live policy and schema updates are available under **Policy rules**. See [UPGRADE_EXTENSION01.md](UPGRADE_EXTENSION01.md) for installation and the V1–V4 demo.

## HackFusion Extension 02

Prompt-injection screening, historical-evidence quarantine and a metadata-only Security center are available. See [UPGRADE_EXTENSION02.md](UPGRADE_EXTENSION02.md) for the safe installer, demo, regression tests and limitations.

## HackFusion Extension 04

**Field evidence** adds officer-only paired-photo screening (reuse, possible crops,
available time/location metadata, image quality) and optional consent-based Gemini
visual comparison. Human evidence approval is required before mock completion
when the current policy requires before/after photos. AI never proves a repair
or closes a case. See [UPGRADE_EXTENSION04.md](UPGRADE_EXTENSION04.md) for safe
incremental installation, demo cases, integration and limitations. Extension 03
is intentionally not included.

## HackFusion Extension 05

Offline-friendly citizen intake saves one unfinished draft and one confirmed
pending report on the browser. Registration uses an idempotency capability
and a transactional SQLite receipt, so retries recover the same tracking ID.
An officer-only **Citizen follow-up** dashboard records in-app reminders
and attention flags for missing replies; silence never closes a grievance.
See [UPGRADE_EXTENSION05.md](UPGRADE_EXTENSION05.md) for installation, demo
timers, testing, and limitations. Extension 03 remains separate.

## HackFusion Extension 07

Case accountability adds a retained per-grievance owner/deadline timeline,
citizen-dispute and missed-SLA escalation, in-app owner notifications and
a senior-tier human-intervention flag. The isolated simulated clock demonstrates
the full chain without changing real case deadlines. See
[UPGRADE_EXTENSION07.md](UPGRADE_EXTENSION07.md) for installation, tests and demo.

## Windows / VS Code

For an existing installation with Extension 04, use the incremental
Extension 05 installer or Git patch in [UPGRADE_EXTENSION05.md](UPGRADE_EXTENSION05.md).
Do not overwrite teammate changes. Keep .env, .venv, .git and data/jansetu.db.
They are intentionally omitted from the ZIP. See [UPGRADE_FINAL.md](UPGRADE_FINAL.md)
for Langfuse configuration and fresh-trace verification.

From the project root (PowerShell):

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m pip install -r requirements-memory.txt
.\.venv\Scripts\python.exe -m pip install -r requirements-predictive.txt
.\.venv\Scripts\python.exe -m pip install -r requirements-evidence.txt
```

If your venv already exists, keep it and skip creation. Place the three
synthetic organiser CSVs in `data/raw/` according to [DATASET_SOURCE.md](docs/DATASET_SOURCE.md).
Build the local vector corpus once (first model download needs internet):

```powershell
.\.venv\Scripts\python.exe -m backend.agents.memory_agent build
.\.venv\Scripts\python.exe -m backend.agents.memory_agent status
.\.venv\Scripts\python.exe -m backend.agents.predictive_agent train
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
```

Configure Gemini in your PowerShell process, never commit a key. If your
actual key is copied to the clipboard, retrieve it without printing:

```powershell
$env:GEMINI_API_KEY = (Get-Clipboard -Raw).Trim()
$env:GEMINI_MODEL = "gemini-3.5-flash-lite"
$env:JANSETU_OFFICER_PASSWORD = [System.Net.NetworkCredential]::new('', (Read-Host 'Choose officer password (12+ characters)' -AsSecureString)).Password
.\.venv\Scripts\python.exe -m uvicorn backend.main:app --reload --host 127.0.0.1 --port 8000
```

- http://127.0.0.1:8000 — portal
- http://127.0.0.1:8000/docs — API documentation
- http://127.0.0.1:8000/health — health check

## Demo flow

1. Submit a fictional streetlight or drainage grievance through Agent 01.
   Confirm the reviewed draft and select Gemini policy assessment consent.
2. Agent 02 classifies the issue, verifies the supplied category master and
   decides eligibility, while sensitive/identity-hiding cases remain restricted.
3. Sign in to Officer dashboard and open Workflow center. Analysis runs automatically after submission; you can also inspect the ticket and select **Find similar cases**. Agent 03 searches only
   approved same-category history, showing up to five source records and
   cosine scores. Optional Gemini generation sends only permitted synthetic
   historical resolution evidence. It does not send the current complaint.
4. Inspect Agent 03 executions under **Audit & agents**.
5. In Officer dashboard, scan two similar active fictional complaints and confirm an incident group only if they describe the same incident. Each tracking ID remains independent. Inspect [UPGRADE_DUPLICATES.md](UPGRADE_DUPLICATES.md).
6. Run SLA predictions in the SLA intelligence view and inspect the ranked advisory queue. See [UPGRADE_PREDICTIVE.md](UPGRADE_PREDICTIVE.md).
7. Open an eligible ticket in Officer dashboard and run Agent 06 mock resolution. Inspect the work order and local receipts in Action center, then independently confirm or reopen through Track grievances with the private verification code. For grouped tickets, use the representative and apply shared completion to other members individually. See [UPGRADE_ACTIONS.md](UPGRADE_ACTIONS.md).
8. For a fictional protected case, verify retrieval and mock actions are disabled and the
   tracking view withholds details. Do not trigger real-world actions.

More setup, design details and limitations: [UPGRADE_MEMORY.md](UPGRADE_MEMORY.md).
The CSVs, vector index, database and secrets are excluded from Git.

## Project structure

- `backend/agents/`: AI engines
- `backend/api/`, `backend/schemas/`, `backend/services/`: APIs and workflows
- `backend/core/`: SQLite, migrations and access controls
- `backend/observability/`, `backend/workflows/`: persistent orchestration, monitoring and opt-in traces
- `frontend/index.html`: local web portal
- `data/raw/`, `data/processed/`: ignored data and generated dense vectors
- `tests/`: automated regression tests
- `docs/`: API and dataset source documentation

### Extension 05 optional notification delivery

Optional consent-based SMS/email reminders use the same follow-up events. Default delivery is simulated; live delivery is restricted to an operator-approved test inbox/phone and configured SMTP/Twilio credentials. The app continues to record in-app reminders and never closes on silence. See [notification upgrade](UPGRADE_EXTENSION05_NOTIFICATIONS.md) and the blank `NOTIFICATIONS.env.example` configuration template.
