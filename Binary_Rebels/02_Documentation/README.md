# JanSetu AI

**Binary Rebels · HackFusion 4.0 · Multilingual grievance redressal**

A resident reports a burst pipe that has damaged a road and a streetlight. Water Supply and Electricity can begin work together. The road crew must wait until the leak stops. JanSetu AI keeps the tasks, deadlines, evidence and any dispute under **one citizen tracking ID**.

[Project overview](Project_Overview.pdf) · [Architecture diagram](Architecture_Diagram.png) · [Installation guide](../06_Setup_Instructions/Installation_Guide.md) · [Test cases](../04_Test_Cases/Test_Cases.pdf)

> [!IMPORTANT]
> This is a local prototype for fictional complaints. Department assignments, repair orders and escalation notices are simulated. Live SMS and email are limited to consenting test recipients. Never enter real complaints or personal identifiers.

[Workflow](#workflow) · [Architecture](#architecture) · [Extensions](#extensions) · [Policy versions](#policy-versions) · [Models](#models) · [Security](#security) · [Database](#database) · [API](#api) · [Setup](#setup) · [Validation](#validation) · [Limitations](#limitations)

## Workflow

1. **Report.** A citizen types or dictates in English, Hindi or Marathi. The microphone fills an editable text box. The citizen reviews the draft and confirms submission. A saved draft and a persistent submission key support recovery after a disconnect.
2. **Assess.** The system identifies a category, applies local policy and requests any missing details. Sensitive or uncertain cases require human review.
3. **Coordinate.** Officers can inspect previous resolutions, compare potential duplicates and track linked tasks. A shared incident keeps each reporter’s tracking ID and verification rights.
4. **Verify.** An officer reviews required evidence. After completion of eligible work, the citizen can confirm the outcome or dispute it. An unanswered request leaves the case open.
5. **Escalate.** A dispute reopens the same case. A dispute or missed service deadline can change the responsible owner. The timeline retains previous deadlines, evidence and reasons.

| Workspace | Primary responsibility |
|---|---|
| [Action center](../03_Demo/Screenshots/Action_center.webp) | Tracks assigned and completed mock orders, escalation receipts and decisions to allow or withhold action. |
| Citizen follow-up | Tracks missing answers, pending confirmations, reminders and requests needing human attention. |
| Case accountability | Records ownership, deadlines, dispute history and escalation notices for each grievance. |
| [Security center](../03_Demo/Screenshots/Security_center.webp) | Reports input screening, masking and denied permissions. Counts represent events and can overlap. |

## Architecture

[![Citizen and officer portals connect to FastAPI, six workflow agents, local storage and human review.](Architecture_Diagram.png)](Architecture_Diagram.png)

The [browser application](../01_Source_Code/Frontend/index.html) uses HTML, CSS and JavaScript. A [service worker](../01_Source_Code/Frontend/sw.js) caches the public interface. The [FastAPI application](../01_Source_Code/Backend/main.py) checks permissions and serves the portal. A [workflow coordinator](../01_Source_Code/Backend/workflows/orchestrator.py) records each step. A [background monitor](../01_Source_Code/Backend/workflows/monitor.py) checks outstanding deadlines and follow-ups.

| Agent | Implementation and responsibility |
|---|---|
| 01 · [Conversational intake](../01_Source_Code/Backend/agents/intake_agent.py) | Combines guided intake, optional Gemini conversation and [voice transcription](../01_Source_Code/Backend/agents/voice_agent.py). Transcription alone cannot create a ticket. |
| 02 · [Safety and policy](../01_Source_Code/Backend/agents/policy_agent.py) | Validates the proposed classification against the active category master, local rules, required fields and protections. The default confidence threshold is 0.85. |
| 03 · [Case memory](../01_Source_Code/Backend/agents/memory_agent.py) | Retrieves permitted historical records and can generate a source-cited evidence brief. |
| 04 · [Duplicate detection](../01_Source_Code/Backend/agents/duplicate_agent.py) | Scores recent reports using meaning, location and time. Additional checks control incident grouping. |
| 05 · [Predictive intelligence](../01_Source_Code/Backend/agents/predictive_agent.py) | Estimates total resolution time and the risk of missing the service-level agreement (SLA) at submission. |
| 06 · [Action execution](../01_Source_Code/Backend/agents/action_agent.py) | Coordinates eligible simulated orders, records outcomes and preserves the independent citizen verification step. |

## Extensions

The seven HackFusion requirements span the six agents and their supporting services. Each row links to implementation code and regression tests.

| Requirement | Observable behavior | Tests |
|---|---|---|
| 01 · [Live policy and schema updates](../01_Source_Code/Backend/services/live_policy.py) | Reassesses open cases under new rules, retains the original submission time and asks only for missing details. Invalid updates leave the active snapshot intact. | [Activation](../01_Source_Code/Other_Files/tests/test_live_policy.py) · [Switching](../01_Source_Code/Other_Files/tests/test_policy_switch.py) |
| 02 · [Adversarial inputs](../01_Source_Code/Backend/core/input_guard.py) | Retains the genuine issue in a report that requests elevated access. Screens retrieved text and logs the reason for restrictions. | [Input tests](../01_Source_Code/Other_Files/tests/test_adversarial_inputs.py) |
| 03 · [Department dependencies](../01_Source_Code/Backend/services/tasks.py) | Links tasks to an owner, status and deadline. Blocks dependent work and escalates repeated transfers without progress. | [Task tests](../01_Source_Code/Other_Files/tests/test_department_tasks.py) |
| 04 · [Field verification](../01_Source_Code/Backend/agents/evidence_agent.py) | Checks photo reuse, likely crops, quality and available time or location data. Missing metadata calls for corroboration. Human review remains necessary. | [Evidence tests](../01_Source_Code/Other_Files/tests/test_field_evidence.py) |
| 05 · [Offline continuity](../01_Source_Code/Backend/services/submissions.py) | Recovers one receipt after a retry. [Follow-up rules](../01_Source_Code/Backend/services/followups.py) remind citizens and flag overdue replies without closing cases. | [Continuity tests](../01_Source_Code/Other_Files/tests/test_citizen_continuity.py) |
| 06 · [Recurring hotspots](../01_Source_Code/Backend/services/hotspots.py) | Separates reports of one event from unresolved repeats and recurrence after a confirmed repair. Officers can inspect cited records before acting. | [Hotspot tests](../01_Source_Code/Other_Files/tests/test_hotspots.py) |
| 07 · [Reopening and escalation](../01_Source_Code/Backend/services/accountability.py) | Moves ownership from duty officer to supervisor to senior officer. Each trigger acts once. A final missed deadline flags human intervention. | [Accountability tests](../01_Source_Code/Other_Files/tests/test_accountability.py) |

## Policy versions

**Validate & activate** checks a new supplied snapshot in sequence. **Switch active policy** selects a previously validated version with administrator confirmation. A switch can invalidate stale mock orders and return pending confirmations to review. Closed cases, citizen accounts and prior protections remain intact.

For a **C001 pothole in Nanded** submitted on **1 January at 10 AM**, deadlines are calculated from that original timestamp.

| Snapshot | Categories | Department | Deadline | Required details and evidence |
|---|---:|---|---|---|
| [V1](../01_Source_Code/Database/raw/grievance_category_master.csv) | 30 | Public Works | 6 Jan, 10 AM | Original category rules |
| [V2](../01_Source_Code/Database/policy_updates/V2/grievance_category_master.csv) | 40 | Road Inspection Cell | 5 Jan, 10 AM | Nearest landmark |
| [V3](../01_Source_Code/Database/policy_updates/V3/grievance_category_master.csv) | 50 | Road Inspection Cell | 3 Jan, 10 AM | Landmark, blocked access and paired photos |
| [V4](../01_Source_Code/Database/policy_updates/V4/grievance_category_master.csv) | 60 | Road Inspection Cell | 4 Jan, 10 AM | V3 requirements plus days observed |

V4 also defines escalation windows. For C001 the supervisor has 12 hours and the senior officer has 6 hours. Local overrides can change routing and deadlines. For example, [V2 in Bhokar](../01_Source_Code/Database/policy_updates/V2/local_rules.csv) assigns Public Works a three-day deadline.

## Models

### Retrieval-augmented generation (RAG)

The [case memory service](../01_Source_Code/Backend/services/memory.py) combines local retrieval with optional Gemini generation.

1. The pretrained `intfloat/multilingual-e5-small` model encodes the complaint as a 384-dimensional vector.
2. FAISS (Facebook AI Similarity Search) or a NumPy fallback ranks permitted same-category history by cosine similarity. The baseline index includes 673 of the 800 synthetic records. Active policy can narrow the eligible set.
3. The officer can inspect up to five matches. Only screened, resolved or closed records with a recorded resolution qualify for the generated brief.
4. The brief request sends selected historical evidence to Gemini. It excludes the current complaint and locality. The service checks citation IDs against the retrieved sources. Officers still need to verify the summary against the records.

If generation fails, local retrieval can still work when the embedding weights and index are available. A prior resolution cannot authorize action on a new grievance.

<details>
<summary><strong>Cross-language incident matching and scoring example</strong></summary>

The same streetlight fault can be described in different languages.

- English — Streetlight pole 23 near the library gate in Chaitanya Nagar, Nanded, has been out for five days.
- Marathi — नांदेडच्या चैतन्य नगरमधील वाचनालयाच्या प्रवेशद्वाराजवळचा २३ क्रमांकाचा पथदिवा पाच दिवसांपासून बंद आहे.
- Hindi — नांदेड़ के चैतन्य नगर में पुस्तकालय के गेट के पास खंभा नंबर 23 की स्ट्रीट लाइट पाँच दिनों से बंद है।

[Locality aliases](../01_Source_Code/Backend/agents/locality_aliases.py) normalize known place names. The detector compares active reports in the same category within seven days. Locality overlap uses shared tokens divided by all distinct tokens. Conflicting known places or ward numbers can reject a match.

```text
Time proximity = max(0, 1 − hours apart / 168)
Combined score = 0.65 × semantic similarity
               + 0.25 × locality overlap
               + 0.10 × time proximity
```

With hypothetical values of 0.96 semantic similarity, 1.00 locality overlap and a 12-hour gap, the score is **0.9669**. This is a ranking score, not a probability.

| Check | Candidate for review | Opt-in automatic grouping |
|---|---:|---:|
| Semantic similarity | ≥ 0.80 | ≥ 0.93 |
| Locality overlap | ≥ 0.75 | 1.00 |
| Combined score | ≥ 0.80 | ≥ 0.95 |

[Automatic grouping](../01_Source_Code/Backend/services/duplicates.py) also requires an unambiguous candidate, compatible workflow states and matching site evidence. A different pole number can prevent grouping despite a high score. Officers review uncertain matches.

</details>

### SLA training and evaluation

Scikit-learn fits **Ridge regression** for total resolution days and **logistic regression** for breach risk. Inputs include category, department, priority and SLA days. The training set excludes protected, unresolved and policy-incompatible records. A chronological split keeps later cases for evaluation and removes training examples whose outcomes were unknown at the cutoff.

| Policy | Train | Held out | Ridge MAE in days | Median baseline MAE | Breach accuracy | Majority baseline |
|---|---:|---:|---:|---:|---:|---:|
| V1 | 346 | 87 | 3.42 | 3.30 | 67.8% | 63.2% |
| V2 | 120 | 31 | 3.39 | 3.29 | 77.4% | 71.0% |
| V3 | 126 | 35 | 3.17 | 3.17 | 71.4% | 74.3% |
| V4 | 113 | 29 | 3.34 | 3.24 | 65.5% | 62.1% |

These local results use synthetic history. Lower mean absolute error (MAE) is better. Classification accuracy uses a 0.50 cutoff. Operational review uses a separate 0.70 risk threshold.

**Interpretation.** On V4 the classifier got 19 of 29 cases right, one more than the majority baseline. V3 fell below its baseline. Duration estimates showed little improvement over the median. The forecasts support review only. Policy sets the actual deadline, which remains visible when scoring is unavailable.

## Security

- **Access control.** [Citizen authentication](../01_Source_Code/Backend/core/citizen_auth.py) uses salted scrypt password hashes and checks ticket ownership. [Officer sessions](../01_Source_Code/Backend/core/security.py) have separate access checks.
- **Protected reports.** A [C017 harassment concern](../03_Demo/Screenshots/Protected_review.webp) can require identity hiding and restricted human review. A high model score cannot override those safeguards.
- **Input handling.** Complaint text and retrieved records are untrusted. The backend independently checks authorization for privileged operations. Screening is heuristic.
- **Observability.** Optional [Langfuse export](../01_Source_Code/Backend/observability/langfuse.py) records selected workflow metadata. Keep credentials, real identities and private evidence out of the repository.
- **Notifications.** [Delivery](../01_Source_Code/Backend/services/notifications.py) defaults to simulation. SMTP and Twilio require provider credentials, consent and approved test recipients. Provider acceptance alone does not establish delivery.

## Database

The [SQLite schema](../01_Source_Code/Backend/core/database.py) initializes locally at startup. The supplied [organizer datasets](../01_Source_Code/Database/DATASET_SOURCE.md) contain 800 synthetic grievances, 20 departments and 30 baseline categories.

| Records | Tables | Purpose |
|---|---|---|
| Registration | `tickets`, `events`, `submission_receipts` | Preserve identity, case history and recovery after a retry. |
| Coordination | `incident_groups`, `incident_members`, `grievance_tasks`, `task_dependencies`, `task_transfers` | Link reports and work without discarding individual references. |
| Decisions | `workflow_runs`, `policy_runs`, `policy_snapshots`, `policy_update_log` | Record processing steps and policy changes. |
| Verification | `work_orders`, `evidence_submissions`, `evidence_reviews` | Separate simulated completion from evidence approval. |
| Accountability | `citizen_followups`, `notification_deliveries`, `case_escalation_events` | Retain reminders, delivery attempts and responsibility changes. |

## API

Run the server to inspect [interactive API documentation](http://127.0.0.1:8000/docs) and the [OpenAPI schema](http://127.0.0.1:8000/openapi.json). Protected routes require an authorized session or appropriate citizen verification.

| Method | Path | Purpose |
|---|---|---|
| GET | `/health` | Check application availability. |
| POST | `/api/intake/transcribe` | Return an editable transcript. |
| POST | `/api/tickets` | Register a complaint. Use an `Idempotency-Key` for retry safety. |
| GET | `/api/tickets/{ticket_id}/progress` | Retrieve citizen-facing progress. |
| GET | `/api/tickets/{ticket_id}/department-tasks` | Retrieve public task details. |
| POST | `/api/policy/activate` | Validate and activate a supplied update. |
| POST | `/api/policy/switch` | Switch to a validated snapshot. |
| POST | `/api/duplicates/tickets/{ticket_id}/scan` | Compare eligible reports. |
| GET | `/api/accountability/tickets/{ticket_id}` | Inspect the responsibility timeline. |

<details>
<summary><strong>Registration retry behavior</strong></summary>

Send the same key and unchanged payload when retrying a submission. The [registration route](../01_Source_Code/Backend/api/grievances.py) returns HTTP 201 for a new ticket, 200 for a previously completed registration and 202 while processing continues. Follow `Retry-After` when present. HTTP 409 indicates conflicting reuse of a key. A new key represents a separate registration attempt.

</details>

## Setup

Use Python 3.12 and Node.js 20 or later for the interface checks. Start PowerShell in the **Binary_Rebels** directory. Internet access is needed for dependencies and the first model download.

### First installation

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r .\06_Setup_Instructions\Requirements.txt
.\.venv\Scripts\python.exe .\01_Source_Code\Other_Files\prepare.py
```

The [preparation script](../01_Source_Code/Other_Files/prepare.py) copies the submission into a lowercase Python runtime under `run`. It refuses to overwrite an existing runtime. Reuse that folder for subsequent starts.

### Start the server

```powershell
Set-Location .\run
$env:JANSETU_OFFICER_PASSWORD = [System.Net.NetworkCredential]::new('', (Read-Host 'Officer password of 12 or more characters' -AsSecureString)).Password
..\.venv\Scripts\python.exe -m uvicorn backend.main:app --host 127.0.0.1 --port 8000
```

Open [JanSetu AI](http://127.0.0.1:8000). The default officer username is `admin`. Use separate browser profiles for the citizen and officer.

| Setting | Behavior |
|---|---|
| `GEMINI_API_KEY`, `GEMINI_MODEL` | Enable or configure consented cloud features. Without a configured key, local guided intake is available. |
| `JANSETU_AUTO_GROUP=1` | Enable eligible automatic incident grouping. Default off. |
| `JANSETU_AUTONOMOUS_MOCK=1` | Enable eligible autonomous mock work. Default off. |
| `JANSETU_NOTIFICATION_MODE` | Defaults to `demo`. Live delivery requires further configuration. |
| `JANSETU_DB` | Override the default `run/data/jansetu.db` path. |

Set options before startup through the process environment or a private `run/.env`. See the [installation guide](../06_Setup_Instructions/Installation_Guide.md), [dependency list](../06_Setup_Instructions/Requirements.txt) and [environment reference](../06_Setup_Instructions/Environment_Configuration.md) for model setup and optional integrations.

## Validation

The [recorded packaged build](../04_Test_Cases/Validation.md) passed **235 backend tests and 17 interface scripts**. Reproduce the checks from the prepared `run` directory with live integrations disabled.

```powershell
..\.venv\Scripts\python.exe -m unittest discover -s tests -v
Get-ChildItem .\tests\*.cjs | ForEach-Object {
    node $_.FullName
    if ($LASTEXITCODE -ne 0) { throw "Failed $($_.Name)" }
}
```

[Sample inputs](../04_Test_Cases/Sample_Test_Data/) include synthetic illustrations for repeatable evidence checks. Test results cover controlled scenarios. They do not establish real-world model accuracy, carrier delivery or physical repairs.

## Limitations

- The public shell and draft can survive connectivity loss. Registration still needs a server connection. Gemini quota exhaustion can interrupt cloud-assisted steps.
- The supplied vector index does not include the embedding model weights. Semantic queries require the model to be available locally.
- Textual locality matching can confuse nearby assets. Conflicting location evidence and uncertain repairs require human judgment.
- A production pilot would require separate departmental identities, approved integrations, privacy and retention controls, backup and restore testing, and evaluation on representative multilingual cases. PostgreSQL migration and cloud deployment remain future work.
