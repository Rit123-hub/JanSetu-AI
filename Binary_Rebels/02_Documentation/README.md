# JanSetu AI
**Binary Rebels · HackFusion 4.0 · Grievance redressal**

A citizen can report a local problem in English, Hindi or Marathi, review the draft and track a case through repair and dispute. Officers coordinate linked tasks and review evidence. Sensitive complaints require protected human review.

## Run locally
Follow [Installation guide](../06_Setup_Instructions/Installation_Guide.md) from the team folder. [Environment configuration](../06_Setup_Instructions/Environment_Configuration.md) covers credentials and optional features. The build script reconstructs the Python package without changing the submission folders.

## Architecture
[System diagram](Architecture_Diagram.png) · [Project overview](Project_Overview.pdf) · [Test cases](../04_Test_Cases/Test_Cases.pdf) · [Presentation](../05_Presentation/Project_Presentation.pptx)

The HTML and JavaScript portal uses a service worker for the public shell. FastAPI routes enforce access. SQLite stores submissions, task history and audit events. Six agents support intake, policy, case memory, duplicate review, service deadline prediction and simulated execution. Multilingual E5 vectors use FAISS or NumPy. Ridge regression estimates duration and logistic regression estimates breach risk. Policy determines the actual deadline.

## Seven required extensions
Each row points to a service or guard under 01_Source_Code/Backend and a Python test under 01_Source_Code/Other_Files/tests.

| Extension | Implementation | Test |
|---|---|---|
| 01 Live policy and schema changes | [services/live_policy.py](../01_Source_Code/Backend/services/live_policy.py) | [test_live_policy.py](../01_Source_Code/Other_Files/tests/test_live_policy.py) |
| 02 Adversarial inputs and prompt injection | [core/input_guard.py](../01_Source_Code/Backend/core/input_guard.py) | [test_adversarial_inputs.py](../01_Source_Code/Other_Files/tests/test_adversarial_inputs.py) |
| 03 Department dependencies and hand-off loops | [services/tasks.py](../01_Source_Code/Backend/services/tasks.py) | [test_department_tasks.py](../01_Source_Code/Other_Files/tests/test_department_tasks.py) |
| 04 Field verification and anti-spoofing | [services/evidence.py](../01_Source_Code/Backend/services/evidence.py) | [test_field_evidence.py](../01_Source_Code/Other_Files/tests/test_field_evidence.py) |
| 05 Silent citizens and poor connectivity | [services/followups.py](../01_Source_Code/Backend/services/followups.py) | [test_citizen_continuity.py](../01_Source_Code/Other_Files/tests/test_citizen_continuity.py) |
| 06 Recurring hotspots and possible root causes | [services/hotspots.py](../01_Source_Code/Backend/services/hotspots.py) | [test_hotspots.py](../01_Source_Code/Other_Files/tests/test_hotspots.py) |
| 07 Reopening and escalating missed deadlines | [services/accountability.py](../01_Source_Code/Backend/services/accountability.py) | [test_accountability.py](../01_Source_Code/Other_Files/tests/test_accountability.py) |

## Evaluation boundaries
[Sample inputs](../04_Test_Cases/Sample_Test_Data/) and [screenshots](../03_Demo/Screenshots/) use demo records. The screenshots show earlier local sessions. Department actions are simulated. Gemini needs a key and consent. Semantic search requires downloaded weights. Email and SMS default to simulation. Grouping and autonomous work are opt-in. Each citizen keeps an individual tracking ID. A work order alone cannot close a complaint.

The [synthetic data source](../01_Source_Code/Database/DATASET_SOURCE.md) describes the three organizer CSVs included here. The database schema lives in Backend/core/database.py. An index of 673 permitted synthetic records is included for offline checks. No live database, model weights, credentials or private reports are distributed.
