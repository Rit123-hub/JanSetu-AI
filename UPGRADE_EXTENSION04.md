# HackFusion Extension 04 — Field verification and anti-spoofing

This update is based on the Extensions 01 and 02 + Langfuse agent I/O source.
Extension 03 is intentionally not implemented. The six agents are unchanged;
field evidence is a new officer-only support service and Agent 06 completion gate.

## Install on Windows without nesting folders

Stop the running Uvicorn process (Ctrl+C). Back up your project/database first.
Use PowerShell and the existing virtual environment. The ZIP contains the full
reference project, but the installer copies only changed/new Extension 04 files.
It verifies the installed and incoming source hashes before modifying anything,
ignoring LF/CRLF differences. A different file means stop and integrate manually;
do not overwrite a teammate's work. Already matching files are skipped.

```powershell
$zip = "$env:USERPROFILE\Downloads\JanSetu-AI-Extension04.zip"
$temp = Join-Path $env:TEMP ("JanSetu_Ext04_" + (Get-Date -Format "yyyyMMdd_HHmmss"))
Expand-Archive -LiteralPath $zip -DestinationPath $temp
powershell -ExecutionPolicy Bypass -File "$temp\JanSetu-AI\INSTALL_EXTENSION04.ps1" -ProjectRoot "D:\JanSetu-AI"
cd D:\JanSetu-AI
.\.venv\Scripts\python.exe -m pip install -r requirements-evidence.txt
.\.venv\Scripts\python.exe -m unittest tests.test_field_evidence -v
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
node tests/test_field_evidence_ui.cjs
.\.venv\Scripts\python.exe -m uvicorn backend.main:app --reload --host 127.0.0.1 --port 8000
```

The existing SQLite database is upgraded additively during app initialization.
No new database or environment credentials are needed. Keep local policy
activation (including V4), citizen history, work orders and Langfuse settings.
No genuine citizen data or real photo evidence is included.

If Extension 03 has already been integrated, use a fresh branch and the provided
patch instead of file replacement. After extracting to the temporary directory:

```powershell
cd D:\JanSetu-AI
git status
git switch -c feature/field-evidence
git apply --check "$temp\JanSetu-AI\EXTENSION04.patch"
```

Only if the check succeeds:

```powershell
git apply "$temp\JanSetu-AI\EXTENSION04.patch"
git diff --stat
git status
```

If the check fails, coordinate merging overlapping files with your teammate;
particularly database initialization, action service, grievance decisions,
workflow and frontend. The patch includes the implementation and tests, not
the ZIP installer itself. For Extension 03 integration, call
`backend.services.evidence.gate(db, ticket_id, current_policy)` in the same write
transaction as any newly introduced resolution path; reject completion when
`required` and not `approved`. Retain explicit authorization, current policy,
duplicate checks, and citizen confirmation.

## Demonstration 1 — Plausible improvement

1. Keep V4 active (if you have V1, activate V2, V3, then V4 in order).
2. Submit a fictional pothole complaint: "A large pothole is obstructing travel
   near the public square in Nanded." Supply the required policy questions and
   confirm submission. Select the case under Officer dashboard. If Agent 02
   has requested missing fields, complete those first.
3. Open **Field verification & evidence** in the officer case, or open the case
   from **Field evidence** in the sidebar. Before approval, mock completion
   and manual resolution are blocked if policy requires before/after photos.
   Assignment alone is still possible.
4. Use two of your own fictional/demo photos, showing the same defect before
   and after a plausible improvement, without personal identifiers. Prefer
   original, clear photos with capture times and GPS. Do not alter EXIF to
   manufacture authenticity. Add public site labels or capture time claims
   only when known. Check fictional-data consent; optionally consent to
   Gemini image comparison. Click **Analyze paired evidence**.
5. The screen shows both photos, pair similarity, available capture-time order,
   GPS consistency, location labels, suspicious indicators and uncertainty.
   A consistent visible change is advisory, not proof. If EXIF is missing
   (common with messaging apps), the system asks for corroboration or more
   evidence. Do not check corroboration without actual independent support.
6. An officer personally reviews both photos and the complaint, records a
   meaningful note, confirms review, and clicks **Approve evidence** if justified.
   For uncertainty, independently supported corroboration must also be recorded.
   Approval does not close the grievance.
7. Separately authorize simulated department completion or mock resolution.
   For a routine eligible case after existing checks, status becomes
   **Awaiting confirmation**. Citizen confirmation using the private
   verification code remains required to close.

## Demonstration 2 — Reuse, crop or conflicting evidence

Use a fresh eligible case so history is visible. Upload the same image in both
before and after. The report displays an identical-photo flag and
**Replacement needed**. Approval is unavailable; request more evidence or reject.
Mock completion is blocked. Also try a crop of the before photo as the after
photo; crop screening can flag simple crops, but is heuristic. Use unrelated
photos with inconsistent available GPS or time metadata; conflicting indicators
block approval. If visual mismatch is reported by Gemini, treat it as an
uncertainty requiring corroboration or more evidence, not proof of deception.

## Design and safeguards

- Size/type validation: single-frame JPG/PNG/WebP, at most 4 MB each, at least
  128 pixels per side and at most 16 megapixels; server-side Pillow decoding.
- Exact byte and decoded-pixel hashes against all prior stored submissions.
  Near-duplicate scan across the latest 12 submissions, crop search across
  the latest 4 and the current pair. Legitimate same-side resubmission on the
  same case and cycle is exempt from historical checks.
- EXIF capture time and GPS are checked locally. A distance over 250 metres
  between embedded coordinates is a conflict (configurable in code).
  These coordinates are not independently verified against the complaint site;
  site labels are a text-overlap check. EXIF, timestamps and entered labels are
  not authenticated. Missing data or unclear images are uncertainty, not fraud.
- Metadata-stripped JPEG previews are stored locally in SQLite with hashes,
  dimensions, flags and review history. Raw uploads are not retained.
  The photos may themselves contain identifying pixels: use fictional photos
  without faces, plates or private addresses. No automatic blurring.
- Optional Gemini Interactions visual comparison sends metadata-stripped
  pictures and screened fictional complaint facts only with consent. Model
  output is advisory; no external request for locally flagged reuse/conflict.
- Hard local indicators require replacement; missing information calls for
  evidence or documented independent corroboration. The current single officer
  authentication permits explicit human review but is not a distinct reviewer
  identity or production-grade separation of duties.
- Latest approval is scoped to policy assessment and case cycle. A new
  submission, changed assessment or reopened case requires fresh evidence when
  the gate applies. Existing officer-note/manual-review requirements remain.
- Protected grievances cannot use this route. No photos, hashes, EXIF, labels,
  review notes, citizen identity or grievance text in Langfuse; only generic
  allowed evidence-required and evidence-approved booleans in Agent 06.
- Photo checks and AI cannot establish authenticity or prove a physical repair.
  Local heuristics can miss sophisticated edits/replays or falsely flag similar
  scenes. No live department contact or automatic closure.

## Tests

11 new backend tests cover positive review and completion, identical and
cropped images, prior reuse, time/GPS conflicts, missing metadata, protected
cases, invalid upload, stale evidence, model output and Langfuse privacy.
Synthetic procedural test fixtures and mocked Gemini responses are used;
no live API key needed for these tests. The original 122 tests and all eight
frontend scripts also passed. Live Gemini visual accuracy and actual field
photo capture must be tested separately with your own fictional demo photos.
