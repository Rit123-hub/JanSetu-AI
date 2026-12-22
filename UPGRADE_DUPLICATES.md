# Agent 04 — Duplicate Detection & Grouping

Apply this overlay after the Agent 03 case-memory upgrade. Stop Uvicorn, then
extract into your current JanSetu-AI project folder. Replace matching files.
Keep all existing SQLite data, raw CSVs, .venv, embedding cache and vector index.
No new dependencies or historical index rebuild are required.

## Start and verify (Windows PowerShell)

```powershell
cd D:\JanSetu-AI
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
.\.venv\Scripts\python.exe -m uvicorn backend.main:app --reload --host 127.0.0.1 --port 8000
```

Configure your existing Gemini key/model in the terminal when creating and
classifying new fictional cases. Agent 04 itself makes **no Gemini calls**.
The database automatically creates four new tables (duplicate_runs,
incident_groups, incident_members, incident_events) without wiping data.
Visit http://127.0.0.1:8000 and Ctrl+F5.

## Test scenario

1. Use the existing two fictional pothole grievances if both are active,
   routine/eligible as classified by Agent 02, and created within seven days
   of each other. For a fresh example submit two fictional cases:
   - "Several potholes have formed on the main road in Demo Ward 04."
   - "The main road in Demo Ward 04 is damaged and has several potholes."
   Use the exact same public locality: "Demo Ward 04, Demo Town".
   Confirm each draft and opt into policy assessment.
2. Go to Officer dashboard. Open one of the tickets. Under Agent 04 click
   Scan for duplicates.
3. Review the other tracking ID, complaint, locality, score components
   and time difference. Scores are heuristics, not probabilities.
   Only confirm when the reports represent the same physical incident.
4. Select Confirm same incident, approve the confirmation dialog and
   view Incident groups. An INC- identifier and a representative ticket
   appear. All individual JS- tracking IDs, statuses and timelines remain.
5. Inspect Duplicate incidents in the sidebar and Audit & agents. Groups
   persist after restart. A mistaken group can be dissolved without deleting
   or closing a ticket. A third eligible report can join the group only
   after directly matching its representative, not via a chain of duplicates.
6. Negative tests: similar complaint in Demo Ward 07 should not match;
   unrelated issue in the same ward should not match; restricted grievance
   cannot be scanned or returned as a candidate.

## Matching rules

Eligible active tickets only; no historical GRV- records or closed tickets.
The candidate pool is the same approved category, with public locality text
overlap >= 0.75 and at most seven days between recorded submission timestamps.
There is no assumption that issue-duration text is the actual incident date.
Locality uses Unicode-normalized token-set Jaccard overlap; conflicting
numbers or one-token broad localities are excluded. This is not GPS distance
and does not establish a same street/incident.

Reuse the existing multilingual E5 model on the two complaint descriptions
with symmetric query prefixes. Compute cosine similarity from normalized
dense vectors (NumPy dot product; no external inference calls).
Overall score = 0.65 * semantic cosine + 0.25 * locality overlap
+ 0.10 * temporal proximity (linearly decreases over the 7-day window).
Minimum semantic cosine 0.80; overall score >= 0.80. Up to five matches.
At most 100 closest locale/time candidates per scan; a cap is reported.
Thresholds/weights are initial engineering choices, not validated accuracy.
No-match is a valid outcome; possible matches require human verification.

The source policy, candidate policy, category master and active status are
rechecked after inference and at confirmation. Scans expire in 30 minutes.
Separate incident membership has a uniqueness constraint, atomic transactions,
a representative ticket and manual dissolution. Different existing groups
are not automatically merged. If a member becomes policy-restricted, the
group and related association details are withheld for review.

Audit: AI_SYSTEM run ID, UTC timestamp, E5 model, policy reference/confidence,
score components, compared count, decision, latency. Simulated officer
confirmation/dissolution actions recorded separately. No raw complaints are
stored in these audit records; no grievance status or history is modified.

## Limitations

Local fictional-data demo only; no authenticated officer roles, real GIS,
automatic agent handoffs or automated work-order actions yet. Grouping is an
explicit review operation, not an automatic merge. Actual multilingual E5
matching quality and performance must be validated locally. The 61-test suite
uses controlled dense vectors and mocked Gemini classification, plus real
SQLite/API and cosine math; UI binding checks use a simulated DOM.
No live model, data, index, database or credentials are bundled.

## Checkpoint

After the live positive and negative tests pass, commit on
feature/ai-orchestration:

```powershell
git status
git add .
git --no-pager diff --cached --name-only
git commit -m "Implement Agent 04 duplicate detection and reviewed incident groups"
git push
```
