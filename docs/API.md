# Phase 1 API contract (local sandbox)

These routes are stable for the first integration. Response models are in backend/schemas/grievance.py. Open /docs for interactive examples.

| Method | Path | Input | Result |
|---|---|---|---|
| GET | /health | — | Database connectivity |
| POST | /api/tickets | locality, complaint | Ticket, id, status, events (201) |
| GET | /api/tickets/{id} | tracking ID | Ticket with events |
| GET | /api/queue | — | Items awaiting review or reopened |
| POST | /api/tickets/{id}/decisions | action, note | Updated ticket with events |

Create request:
```json
{"locality":"Demo locality","complaint":"A fictional water pipeline is leaking near the bus stop."}
```

Officer resolution:
```json
{"action":"resolve","note":"Fictional repair recorded."}
```
Citizen confirmation: {"action":"confirm"}; citizen dispute: {"action":"reopen"}.
Invalid state transitions return 409; missing IDs return 404; invalid payloads return 422.

## Status lifecycle

Awaiting review -> Awaiting confirmation -> Closed
                              |
                              +-> Reopened -> Awaiting confirmation

The service writes status and history in one database transaction.
This prototype has **no authentication or real access control**. The UI switches mock roles; the backend is not appropriate for public deployment or real complaints. Member 2 must add real auth, role checks, object-level authorization and PostgreSQL before deployment.

## Agent 03 — Case memory (Phase 4)

| Method | Path | Input | Result |
|---|---|---|---|
| GET | /api/memory/status | — | Dataset and index status, model, threshold, search engine, run count |
| POST | /api/memory/tickets/{id} | {"generate_brief": false} | Run metadata, ranked safe historical evidence, optional cited brief |
| GET | /api/memory/runs | — | Latest 100 minimal audit records |

Run status is success, no_match, blocked or error, returned in the structured
response. Blocked and error runs contain no evidence. The current case must
pass Agent 02 against the current category master; changed policy is checked
again before return. Unknown ticket IDs return 404.

Retrieval is read-only for the grievance; the only database mutation is the
memory_runs audit insert. No raw complaint, history resolution text or generated
brief is saved in audit rows. The optional generate_brief flag means consent
to send permitted historical resolution excerpts to Gemini, not the current
complaint or locality. Similarity is normalized-vector cosine, not calibrated
confidence. The stored policy confidence is independent. This is a local
unauthenticated demo, not an access-control implementation for production.

## Agent 04 — Duplicate detection and incident grouping (Phase 5)

| Method | Path | Purpose |
|---|---|---|
| GET | /api/duplicates/status | Model, design thresholds, scan count |
| POST | /api/duplicates/tickets/{id}/scan | Scan same-category eligible active local cases |
| GET | /api/duplicates/alerts | Current ungrouped candidate alerts (latest eligible scans) |
| POST | /api/duplicates/tickets/{id}/confirm | Confirm a candidate with run_id, candidate_id, confirm: true |
| GET | /api/duplicates/groups | Visible confirmed associations; protected groups withheld |
| POST | /api/duplicates/groups/{id}/dissolve | Remove association with confirm: true |
| GET | /api/duplicates/audit | Minimal scan and grouping-event audit |

Scanning logs a read-only recommendation (matches/no_match/blocked/error).
Confirm requires a fresh matching run and current policy eligibility. A
conflict or absent confirmation returns HTTP 409. Group members are never
deleted from the tickets table, and no case state or status history is
changed. A group is a distinct INC- entity; its representative is not an
authorization to close or act on member grievances. Dissolution removes
only the current association and records the simulated officer action.
No authentication is implemented; fictional local data only.
