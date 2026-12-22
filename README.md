# JanSetu AI — Phase 1

HackFusion 4 local development starter based on the earlier four-file JanSetu
prototype. It divides the backend into API, service, schema and data layers
and provides a functional manual grievance workflow with durable local storage,
an HTML reference interface, a documented API contract and integration tests.

**Local sandbox only:** no login or authenticated roles yet. Use fictional data.
Do not deploy publicly or input real grievances. No AI model/agent or Langfuse
integration has been implemented in this phase. SQLite is temporary; PostgreSQL
is the intended shared infrastructure once the backend team sets it up.

## Windows / VS Code

Extract this ZIP. Open the folder containing this README in VS Code.
Open Terminal > New Terminal (PowerShell), then run these commands from this folder:

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
.\.venv\Scripts\python.exe -m uvicorn backend.main:app --reload --host 127.0.0.1 --port 8000
```

If Python 3.12 isn't installed, install it or use a compatible installed Python
version. The commands use the venv Python directly to avoid activation policy issues.
Keep the server running and open:
- http://127.0.0.1:8000 — citizen and officer sandbox
- http://127.0.0.1:8000/docs — interactive API
- http://127.0.0.1:8000/health — health check

Stop with Ctrl+C. On later launches, only the uvicorn command is needed.

## Walkthrough

1. In Citizen desk, submit a fictional damaged-water-pipe complaint.
2. Save the assigned JS tracking ID.
3. Switch to Officer desk, open the ticket, and enter a fictional repair note.
4. Switch to Citizen desk; track the ID and select Still unresolved.
5. Repeat officer resolution, then confirm closure as the citizen.
6. Verify the status and case history. Data is stored in data/jansetu.db.

## Project structure

- backend/api: FastAPI routes
- backend/core: temporary SQLite infrastructure
- backend/schemas: validated request and response models
- backend/services: grievance lifecycle logic
- backend/agents, workflows, observability: future agent integration
- frontend: existing lightweight reference UI; React is the next frontend task
- data/raw: place the three actual organiser CSVs here
- ml: future training and artifacts
- tests: end-to-end API tests
- docs/API.md and docs/TEAM.md: integration and team handoff

## Next milestone

Inspect the actual three organiser datasets before designing category rules,
routing, duplicate matching or training models. Then add authentication and
the shared workflow state, PostgreSQL, and the first Intake Agent.
