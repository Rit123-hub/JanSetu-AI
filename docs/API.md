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

## Agent 05 — Predictive SLA intelligence (Phase 6)

| Method | Path | Purpose |
|---|---|---|
| GET | /api/predictive/overview | Model evaluation, current deterministic deadlines and ranked eligible queue |
| POST | /api/predictive/refresh | Batch-score routine unresolved grievances and audit results |
| POST | /api/predictive/tickets/{id}/predict | Per-ticket prediction/deadline check with audit |
| GET | /api/predictive/runs | Minimal latest 100 prediction run records |

JSON training artifact is generated locally by the predictive_agent CLI.
Model absence/staleness gives deadline-only checks, not fabricated risk.
Unassessed/restricted/closed/awaiting-verification tickets cannot be scored.
The read-only overview recomputes deadlines from original submission
timestamps; recorded predictions are available only for the current model
and policy evaluation. Actual deadline level overrides model risk. Scores
are synthetic and uncalibrated; no auto-routing, status update or contact.

## Agent 06 — Mock action execution

| Method | Path | Purpose |
|---|---|---|
| GET | /api/actions/overview | Visible mock orders, escalation records, counters |
| GET | /api/actions/tickets/{id} | Current policy/state gate, available actions |
| POST | /api/actions/tickets/{id}/execute | Explicit confirmed action and decision audit |
| GET | /api/actions/audit | Latest 100 minimal tool decision records |

Execute body: `{"action":"automate","confirm":true,"duplicate_reviewed_as_separate":false}`.
Valid actions: assign, complete, automate, apply_shared, escalate, cancel.
Blocked decisions return structured runs with status blocked; they do not
change case state. Re-checks current policy, mock department directory and
confirmed incident ownership in a transaction. A pending duplicate alert
requires group review or explicit confirmation that candidates are separate.
All tool receipts are generated locally. A completion moves an individual
ticket to Awaiting confirmation; only the separate citizen endpoint can
close it. Escalation has no status change and no real notification.
No production authentication or external tool access is implemented.

## v1.0 final integration

Default app requires an officer session on administrative API families
(including queue, policy, memory, duplicates, prediction, work orders, audit
and workflow). Earlier phase documentation predates authentication.
Citizen registration and random-ID tracking remain available; confirm and
reopen require the private verification_code returned only when creating a
new grievance. Officer resolve requires a valid officer session. Legacy
verification-code recovery is offline CLI only. Restricted cases remain
withheld even in officer view.

| Method | Path | Purpose |
|---|---|---|
| GET | /api/auth/status | Access configuration and session state |
| POST | /api/auth/login | Officer password; HttpOnly session cookie |
| POST | /api/auth/logout | Invalidate officer session |
| GET | /api/tickets/{id}/progress | Minimal citizen-safe analysis state |
| GET | /api/workflows/overview | Recent workflow runs and counts (officer) |
| GET | /api/workflows/tickets/{id} | Latest workflow for ticket (officer) |
| POST | /api/workflows/tickets/{id} | Enqueue explicit workflow (officer) |
| GET | /api/workflows/monitor | Monitor cycles and trace export counts (officer) |
| POST | /api/workflows/retry-export | Requeue failed or stranded trace exports (officer) |

Workflow POST body: `{"execute_mock":true,"confirm_mock":true}`.
Omit/false for advisory-only. Response 202 means queued, not completed;
poll latest workflow. A concurrent run for that ticket returns 409.
Workflow authorization is not inferred from stored LLM text. The worker
rechecks policy and evidence stages before calling the action service.
