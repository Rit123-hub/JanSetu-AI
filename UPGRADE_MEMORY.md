# Agent 03 — Case Memory & RAG upgrade

Apply this small overlay only after the voice and Agent 02 policy upgrades
(commit 1ac0dfe or equivalent). Stop Uvicorn and extract this ZIP into your
existing JanSetu-AI root, replacing the matching files. Keep your .venv, raw
CSV data, SQLite database, and existing intake_agent.py. No data or credentials
are included. New table memory_runs is created automatically at startup.

## 1. Install and build (PowerShell)

```powershell
cd D:\JanSetu-AI
.\.venv\Scripts\python.exe -m pip install -r requirements-memory.txt
.\.venv\Scripts\python.exe -m backend.agents.memory_agent build
.\.venv\Scripts\python.exe -m backend.agents.memory_agent status
```

The first run downloads PyTorch-dependent sentence-transformer components and
the E5 model, requiring internet, disk space, and time. CPU operation is
supported; a GPU is unnecessary for 673 records. The printed count should be
673 indexed, 127 excluded, 384 dimensions if the organiser pack is unchanged.
Do not manually create an empty .npz. The build saves data/processed/case_memory.npz;
the dataset and policy fingerprint are validated at every search. Rebuild
whenever the organiser data or master is updated. A model cache is maintained
by the model dependency outside your project. If FAISS cannot import, the
app explicitly displays NumPy exact cosine rather than claiming FAISS ran.

## 2. Test and restart

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
.\.venv\Scripts\python.exe -m uvicorn backend.main:app --reload --host 127.0.0.1 --port 8000
```

Set your existing GEMINI_API_KEY and GEMINI_MODEL in the launching PowerShell
terminal if not already set. Check the key without printing it:
```powershell
[bool]($env:GEMINI_API_KEY)
```

Open http://127.0.0.1:8000 and refresh (Ctrl+F5).
Case memory in the sidebar should show ready, 673 indexed and the engine.
Submit a new fictional grievance with policy consent, or open an existing
eligible streetlight/drainage ticket. Select Find similar cases. Check optional
Gemini evidence generation only if desired. Expand the match cards and review
recorded status, resolution, duration, feedback and case ID.
If the ticket wasn't assessed, open it in Officer dashboard and use Assess policy
with consent first. Low-confidence and protected cases will not retrieve.
Audit & agents now records every attempted memory execution.

## 3. What is implemented

- Model: intfloat/multilingual-e5-small, 384-dimensional normalized embeddings.
  Uses query: / passage: prefixes and CPU inference, not TF-IDF.
- Corpus: 800 synthetic records validated, 673 permitted history records embedded.
  Both row and current master sensitivity / identity-hiding flags are enforced.
- Persistent vector matrix and source IDs in a numeric NPZ (no pickle). FAISS
  IndexFlatIP is constructed in RAM at search time; its inner product equals
  cosine for unit-length vectors. NumPy fallback uses the same math.
- Search: exact ranking over the corpus, then restrict to the category
  determined by Agent 02; up to 5 matches with cosine >= 0.75. This cutoff is a
  design choice, not a measured accuracy threshold, so no-match is valid.
- Evidence: unchanged source case IDs, original recorded resolution/status,
  feedback and elapsed calendar days where a resolution date is present.
  Unresolved precedents aren't presented as completed repairs.
- Optional RAG generation: Gemini receives only selected permitted historical
  resolution records, not current complaint/locality. The structured brief
  must reference retrieved resolved IDs; content still requires human checking.
  Retrieval remains usable if Gemini is unavailable.
- Audits: AI_SYSTEM, timestamp, run and policy reference, model, search engine,
  policy confidence estimate, cosine values, top-k, threshold, results,
  latency, brief status. No prompt or complaint text stored in memory_runs.
- Retrieval is on demand, not yet part of autonomous orchestration.
  The app is a fictional local demo and provides no authenticated access.

## Verification

The regression suite contains 49 tests with the supplied data, including
controlled dense-vector test doubles and mocked Gemini replies. The real
E5/FAISS installations, multilingual retrieval quality, and live Gemini brief
must be verified on the target computer. No real embedding model or generated
index is bundled. The NumPy backend exercises actual cosine math in tests.

References:
- https://huggingface.co/intfloat/multilingual-e5-small
- https://github.com/facebookresearch/faiss/blob/main/INSTALL.md
- https://sbert.net/docs/installation.html
- docs/DATASET_SOURCE.md

## Git checkpoint

After local verification, commit on feature/ai-orchestration. Keep the
generated index, dataset, .venv, database and API key out of Git.

```powershell
git status
git add .
git --no-pager diff --cached --name-only
git commit -m "Implement Agent 03 semantic case memory and evidence RAG"
git push
```
