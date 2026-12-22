# Agent 05 — Predictive Intelligence

Requires the Agent 04 upgrade. Stop Uvicorn and extract this overlay into the
existing JanSetu-AI root. Replace matching files. Keep the SQLite database,
raw datasets, existing virtual environment, Gemini configuration and E5 cache.
This upgrade adds a predictive_runs table without removing existing data.
It does not send grievances to Gemini or change any grievance status.

## 1. Install and train (PowerShell)

```powershell
cd D:\JanSetu-AI
.\.venv\Scripts\python.exe -m pip install -r requirements-predictive.txt
.\.venv\Scripts\python.exe -m backend.agents.predictive_agent train
.\.venv\Scripts\python.exe -m backend.agents.predictive_agent status
```

Training is CPU-only. Uses scikit-learn; it saves numeric model parameters
and evaluation metadata as ml/artifacts/sla_model.json (not pickle).
Do not commit the trained artifact. No model artifact is supplied in the ZIP.
Retrain when the dataset or category master changes. The historical FAISS vector
index does not need rebuilding unless its own underlying data changed.

## 2. Test and restart

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
.\.venv\Scripts\python.exe -m uvicorn backend.main:app --reload --host 127.0.0.1 --port 8000
```

Open http://127.0.0.1:8000 and Ctrl+F5. Go to **SLA intelligence**.
Select **Run predictions** (scores all eligible unresolved local tickets).
Alternatively, open an existing routine policy-approved pothole or drainage
ticket in Officer dashboard, scroll to Agent 05 and select **Predict SLA risk**.

The organiser data produces high advisory risk scores for C001 potholes and
C008 blocked drainage in the reference training run. The queue shows predicted
total resolution days, current demo SLA and calculated due date, risk at
submission, alert level and priority. Closed or awaiting-confirmation cases
are excluded. Sensitive, ambiguous, low-confidence and unassessed cases
require manual review and are not scored. The original ticket remains intact.

For the actual deadline test, the timestamp is the original saved complaint
submission, never the citizen's reported duration ("potholes for 3 months").
A new ticket is not already overdue just because the problem was old.
Tests use temporary databases with backdated fictional submissions to verify
overdue and due-soon alerts; no existing user case is modified by tests.

## 3. Model and evaluation

Ridge regression predicts total days to recorded resolution; logistic
regression estimates the chance that recorded resolution days exceed the
master's demo SLA. Both models use one-hot category, assigned department
from the category master, priority, and SLA days (scaled). No resolution text,
feedback, resolution actor, closure status, historical duration, personal
details or precise locality are used as predictive features. No Gemini calls.

Reference run on the organiser data, scikit-learn 1.8.0:
- 800 input records; 673 non-protected; 435 usable completed cases.
- Chronological holdout starts 2026-03-27; 346 train, 87 test, 2 purged
  because their resolution labels became available after the cutoff.
- Test MAE 3.4223 days; RMSE 4.0336 days; median-baseline MAE 3.2989 days.
- Accuracy at 0.5 threshold 0.6782; majority-baseline accuracy 0.6322.
- F1 at 0.5 0.7778; ROC-AUC 0.5778; Brier 0.2328 versus prevalence baseline 0.2325.

The regression model did not outperform the median baseline on this split;
classifier discrimination is modest and Brier score is slightly worse than
baseline. Metrics are displayed honestly, not presented as production accuracy.
This is synthetic, completed-case-only training (unresolved/censored examples
are excluded, causing possible selection bias). A score at submission is not
a dynamically calibrated probability conditional on still being unresolved.
No holdout tuning or refit on the held-out labels. Results may vary slightly
with local library versions.

## 4. Deadline monitoring and alerts

Demo due time = original UTC submission time + configured master SLA days.
A reopened ticket retains original submission time. Awaiting citizen
verification is excluded from the active resolution-risk queue because an
officer already reported a resolution. No reset/extension is authorized.

Independent of model availability, the current clock determines:
- **Overdue:** deadline exceeded (highest review rank).
- **Due soon:** deadline within 24 hours.
- **High predicted risk:** at-submission score >= 0.70 if not already due/overdue.
- **Monitor:** lower model risk with no current deadline alert.
- **Not scored:** deadline-only, no fresh model forecast.

The 0.70 threshold is an initial design choice (not tuned or calibrated).
Queue sorted by alert level, priority and remaining time. Forecasts are
invalidated after policy reassessment or a model retrain; score again.
Explicit per-case or batch predictions are audited with AI_SYSTEM, model,
policy reference/confidence, prediction, due date, alert level, decision,
latency and UTC timestamp. Actual review/dispatch remains pending. Deadlines
refresh on page load/refresh; no unattended scheduler or notification system
yet. The next agent must enforce policy independently before mock actions.

## Tests and limitations

70 tests pass in the build environment, including actual scikit-learn
training on the supplied synthetic dataset, chronological label cutoff,
JSON artifact checks, deadline overrides, policy rechecks, audit preservation,
and missing-model fallback. Gemini policy responses are mocked in tests.
UI tests are simulated DOM checks. Live local install, training and demo
must still be verified. Local fictional demonstration only; authentication,
production validation, automated orchestration and external trace integration
remain pending.

After successful live verification:
```powershell
git status
git add .
git --no-pager diff --cached --name-only
git commit -m "Implement Agent 05 predictive SLA intelligence and escalation alerts"
git push
```
