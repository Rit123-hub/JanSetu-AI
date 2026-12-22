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
| 05 — Predictive intelligence | Pending |
| 06 — Mock action execution | Pending |

The portal also includes ticket tracking, simulated officer review, citizen
verification and a local execution audit. End-to-end autonomous orchestration,
authenticated roles, and external observability (Langfuse/LangSmith) remain
future milestones. No retrieved precedent can authorize closure or override
policy. Agents 03 and 04 are explicitly initiated from an eligible ticket.

## Windows / VS Code

From the project root (PowerShell):

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m pip install -r requirements-memory.txt
```

If your venv already exists, keep it and skip creation. Place the three
synthetic organiser CSVs in `data/raw/` according to [DATASET_SOURCE.md](docs/DATASET_SOURCE.md).
Build the local vector corpus once (first model download needs internet):

```powershell
.\.venv\Scripts\python.exe -m backend.agents.memory_agent build
.\.venv\Scripts\python.exe -m backend.agents.memory_agent status
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
```

Configure Gemini in your PowerShell process, never commit a key. If your
actual key is copied to the clipboard, retrieve it without printing:

```powershell
$env:GEMINI_API_KEY = (Get-Clipboard -Raw).Trim()
$env:GEMINI_MODEL = "gemini-3.5-flash-lite"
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
3. Open the ticket and select **Find similar cases**. Agent 03 searches only
   approved same-category history, showing up to five source records and
   cosine scores. Optional Gemini generation sends only permitted synthetic
   historical resolution evidence. It does not send the current complaint.
4. Inspect Agent 03 executions under **Audit & agents**.
5. In Officer dashboard, scan two similar active fictional complaints and confirm an incident group only if they describe the same incident. Each tracking ID remains independent. Inspect [UPGRADE_DUPLICATES.md](UPGRADE_DUPLICATES.md).
6. For a fictional protected case, verify retrieval is disabled and the
   tracking view withholds details. Do not trigger real-world actions.

More setup, design details and limitations: [UPGRADE_MEMORY.md](UPGRADE_MEMORY.md).
The CSVs, vector index, database and secrets are excluded from Git.

## Project structure

- `backend/agents/`: AI engines
- `backend/api/`, `backend/schemas/`, `backend/services/`: APIs and workflows
- `backend/core/`: SQLite and migrations
- `backend/observability/`, `backend/workflows/`: future integration
- `frontend/index.html`: local web portal
- `data/raw/`, `data/processed/`: ignored data and generated dense vectors
- `tests/`: automated regression tests
- `docs/`: API and dataset source documentation
