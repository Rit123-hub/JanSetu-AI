# JanSetu AI — Agent 06 mock action execution

Requires the Agent 01–05 upgrades (including duplicate and predictive
intelligence), the existing three synthetic organiser CSVs and Python 3.12
environment. This is an overlay, not a replacement repository. Do not delete
the database, datasets, virtual environment, trained artifacts or local key.
All work orders, departmental assignees, receipts and escalation records are
fictional. No external email, webhook, notification or repair is sent.

## Install (Windows PowerShell)

1. Stop the running uvicorn server with Ctrl+C.
2. Extract the downloaded ZIP directly over D:\JanSetu-AI (allow overwrite).
   Ensure backend, frontend and tests are merged rather than nested.
3. From D:\JanSetu-AI run:

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
.\.venv\Scripts\python.exe -m uvicorn backend.main:app --reload --host 127.0.0.1 --port 8000
```

No new dependency or index/model training is required for this upgrade.
If using a fresh terminal, configure the Gemini key securely as before; no
Gemini API call is required to execute an already approved mock action.
Refresh http://127.0.0.1:8000 with Ctrl+F5. The existing SQLite database is
migrated in place by creating four new tables.

## Verify the complete action flow

1. Open Officer dashboard; select a fictional routine policy-approved active
   ticket. If pending duplicate alerts exist, review them first.
2. For staged execution click Create mock work order, confirm, inspect
   assigned state, then Simulate department completion. Alternatively use
   Run mock resolution, which performs both local operations atomically.
3. Check the Action center: work order WO-..., mock department, assignee,
   SLA due date, assignment and completion MOCK-... receipts, SIMULATED_OK.
4. The tracking status is Awaiting confirmation. In Track grievances open the
   same ID and choose Confirm resolution (Closed) or Still unresolved
   (Reopened). This is a fictional demo verification, not a real declaration.
5. For your already-confirmed pothole group, open the representative from
   Duplicate incidents. Run its mock resolution. The other ticket stays
   Awaiting review until its own Apply shared mock completion action.
   There is one order and two independent tracking IDs / citizen decisions.
   If a linked member reopens after previously applying the shared completion,
   review the incident grouping; do not reuse the old receipt.
6. In SLA intelligence run predictions. Where a current forecast indicates
   high risk or the deterministic deadline is due soon/overdue, the active
   officer ticket offers Record mock escalation. This is a local review
   record only and does not close or change the case status.
7. Open a synthetic sensitive/identity-hiding ticket. Agent 06 should not
   offer action buttons. Policy rechecks also block direct API calls.
8. Audit & agents now shows all six agent cards and action decision records
   (ACT-..., outcome, rule codes, tool, actor, latency, receipts).

## Boundaries and next integration tasks

This phase supplies deterministic mock tool execution, explicit operator
confirmation, fresh policy and category checks, duplicate-aware scoping,
atomic assignment/completion, local idempotency, escalation and audit logs.
It uses no LLM to authorize a tool. The demo roles are not authenticated.
Current policy must still allow completion of any pending order; stale
assigned orders can be cancelled when policy allows. Restricted records
are withheld. Manual review is necessary for stale/restricted orders.
The project still needs full orchestration, background monitoring and
external observability integration, production access controls, and final
end-to-end live verification. Scores and historical evidence are advisory.
