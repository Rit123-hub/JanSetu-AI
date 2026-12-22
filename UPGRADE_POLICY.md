# Agent 02 — Safety and Policy Enforcement
Install on the Agent 01 voice-enabled baseline (not the earlier Case Memory
prototype). Stop Uvicorn, back up custom changes, extract directly into
D:\JanSetu-AI, replace included source files. This patch includes the official
organiser synthetic CSV files, and preserves the Agent 01 prompt, voice module,
API key config, local database and existing tickets. No new Python packages.
Startup adds a policy_runs metadata table.

```powershell
git switch feature/ai-orchestration
.\.venv\Scripts\python.exe -m uvicorn backend.main:app --reload --host 127.0.0.1 --port 8000
```

Refresh http://127.0.0.1:8000 with Ctrl+F5. The Policy rules sidebar page shows
the 30 category rules, their flags, department, priorities, configured SLA and
data-pack counts. GET /api/datasets/status confirms required CSV joins validated.

## Test routine and sensitive cases
1. Select Gemini intake and consent to fictional text.
2. Enter: "A fictional streetlight is broken in Demo Ward 04."
3. Review the draft. Select "Run Gemini category and policy assessment on my
   confirmed fictional grievance." Confirm & submit. The stored ticket is
   created first, then the policy gate evaluates it.
4. In Track grievances or Officer dashboard, inspect Agent 02's assessment:
   expected streetlight category C009, department from master, 5-day demo SLA,
   routine eligibility only if model confidence meets threshold and no risk
   flag. The case remains Awaiting review; eligibility does not close a case.
5. For a fictional sensitive scenario, use a harmless synthetic harassment
   concern in a demo locality. Expected category C017 and Restricted human
   review; raw details/locality and local resolution controls are withheld.
6. Cases without consent or a valid classification remain in human review.
   Assess an existing case using the officer panel's separate consent.
7. Audit & agents shows AI_SYSTEM rule codes, confidence estimate, model,
   affected case ID and timestamp. No prompt or complaint body stored in these logs.

## Implementation
- Dataset adapter validates exact required columns, unique IDs, data types,
  category/department joins and synthetic source designation.
- Policy classifier sees allowed catalogue IDs only. Server looks up trusted
  master flags and ignores any LLM-supplied policy/department claims.
- Default confidence threshold .85 (JANSETU_POLICY_THRESHOLD can be .85–1).
  It is an uncalibrated model estimate, not an accuracy guarantee.
- Sensitive, identity-hiding, or possible-sensitive classifications block
  automated eligibility and local resolution, even at high confidence.
  Restriction is sticky across AI reassessment. Unknown, low-confidence,
  missing/invalid data, no consent and provider errors mandate human review.
- Public API responses withhold restricted complaint/location and resolution
  notes. The original fictional details remain in SQLite; this is not
  production identity anonymization or authenticated role authorization.
  Do not enter real complaints. An authorized officer workflow/RBAC and
  adjudication interface are still required.
- No automated closure, actual department assignment, work order, webhook
  or real notification is executed by this phase. Agent 06 supplies guarded
  action tools later. A classification mistake is still possible; validate
  outputs and test unseen cases before allowing autonomous actions.

## APIs
GET /api/datasets/status
GET /api/categories
GET /api/departments
GET /api/history?category_id=C009&offset=0&limit=20
GET /api/policy/status
GET /api/policy/runs
POST /api/tickets (optional policy_consent=true)
POST /api/policy/tickets/{ticket_id} (body {"consent":true})

## Tests and commit
```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
git status
git add backend frontend tests docs UPGRADE_POLICY.md
git diff --cached --name-only
git commit -m "Integrate official mock data and safety policy gate"
git push -u origin feature/ai-orchestration
```

The .gitignore excludes data/raw/*.csv; teammates can obtain the official data
using docs/DATASET_SOURCE.md. Test fixture counts reflect the retrieved pack.
37 tests passed (29 previously on text/voice baseline + 8 new policy tests).
JavaScript syntax and mocked interface checks passed; live Gemini and actual
browser testing remain to be done. Notes.txt download did not complete; the
guide and three CSV files were available.
