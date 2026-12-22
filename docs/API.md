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
