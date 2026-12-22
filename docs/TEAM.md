# Team handoff — 3 members

## Team leader (Ritesh) — AI and integration
- Review the shared grievance model; obtain and inspect the three official CSV files.
- Develop Intake then Case Memory, first using confirmed redacted drafts.
- Define shared workflow state and LangGraph conditional branches.
- Instrument actual tool/agent executions with privacy-safe Langfuse traces.
- Coordinate PR reviews, integration tests and final demo.

## Member 2 — Backend and ML
- Own backend/api, core, services and ML.
- Replace local SQLite with PostgreSQL, add auth/RBAC and ownership checks.
- Build policy gate, duplicate detection, SLA prediction and authorized action tools.
- Keep state updates transactional; enforce idempotent work orders.
- Agree ML feature ownership with Ritesh if workload is uneven.

## Member 3 — Frontend
- Own frontend; existing HTML is a temporary reference, not the final React UI.
- Build React/Tailwind citizen chat, tracking, officer queue, evidence confirmation and audit views.
- Build against docs/API.md; keep mock interfaces clearly labeled.
- Coordinate authentication contracts with Member 2.

## Day 1 acceptance
All three members can launch the local starter, call /health and /docs,
submit a fictional grievance, resolve/reopen/confirm it and run the tests.

Before touching the official policy or ML logic, obtain:
- grievance_category_master.csv
- mock_grievance_history.csv
- department_directory.csv

Use data/raw (gitignored). Agree on actual CSV columns and train/test split.
No synthetic results should be portrayed as genuine model performance.
Confirm organiser rules before doing pre-event implementation.
