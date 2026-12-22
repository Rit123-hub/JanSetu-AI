# JanSetu AI — Portal upgrade (Phase 2)
This is a patch for the Phase 1 project. Stop Uvicorn with Ctrl+C, then
extract this archive directly into your existing JanSetu-AI folder.
Replace the listed source files when prompted. Do not delete .venv or data.
The patch has no database file and uses the existing SQLite schema, so your
local fictional cases are preserved. Back up local code first if you edited
any of these files yourself.

No new packages needed:
```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
.\.venv\Scripts\python.exe -m uvicorn backend.main:app --reload --host 127.0.0.1 --port 8000
```
Open http://127.0.0.1:8000 and refresh with Ctrl+F5.
Choose Officer dashboard > Load fictional demo cases to populate the queue.
Try Report a problem > Use example complaint > Send > Use example locality >
Send > Confirm & submit. Then open that ID in Officer dashboard, enter a
resolution note, and use Track grievances to reopen or confirm.

New endpoints:
- GET /api/overview: real local ticket status counts, queue and total event count
- GET /api/audit: latest 100 actual case-event metadata records, free-text notes omitted
- POST /api/demo/seed: insert 5 labeled fictional cases idempotently
- POST /api/intake/preview: draft from a supplied locality and complaint using local keyword hints

The guided intake supports three sets of localized prompts, not free-form LLM
conversation/translation. Its category and sensitivity hints are temporary
advisory rules; they are not official policy, permissions or safety enforcement.
No full AI agents, incident grouping, SLA model, LangGraph or Langfuse are integrated.
The existing access model simulates roles without authentication; run on localhost
only with fictional data. The audit is case-event history, not agent execution traces.
React migration and PostgreSQL/auth remain future team milestones.

Validation: 12 API tests pass; JavaScript syntax checked. Full browser interaction
and rendered layout still need verification on your computer.
