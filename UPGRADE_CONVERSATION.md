# JanSetu AI — Conversational Agent 01 upgrade

Apply after the Agent 01 Gemini integration. Back up custom source changes,
stop the running server with Ctrl+C, and extract this archive directly into
D:\JanSetu-AI, replacing the included files. No database, credentials, virtual
environment or dependencies are included.

The previous version discarded the provider's natural-language reply and
selected a fixed missing-field question. This upgrade returns Gemini's generated
assistant_reply while independently validating the structured grievance draft.
Greetings and capability questions do not need to be turned into complaints.
Gemini sees the most recent conversation turns, with the existing request limits.
The selected language remains English, Hindi or Marathi. Local mode is unchanged.
A complete draft still pauses for review and explicit confirmation.

In the same PowerShell terminal where the API key was configured, restart:

```powershell
.\.venv\Scripts\python.exe -m uvicorn backend.main:app --reload
```

Refresh http://127.0.0.1:8000 with Ctrl+F5. Open Report a problem, select
Gemini — conversational AI, and check consent. Use fictional examples only.
Start a new chat and try these messages in order:
1. What is your name?
2. What can you help me with?
3. A fictional water pipeline has been leaking for three days.
4. Demo Ward 04 near the fictional bus stop.
The exact answers are generated and can vary. Verify that greetings leave the
draft empty, the third message leads to a relevant question, and the fourth
populates the editable draft. Check the draft before confirming it.
If the draft is complete, the current UI pauses the chat to review it.

This remains a scoped grievance assistant, not a general assistant or autonomous
municipal operator. The prompt and limited redaction/response heuristics are not
a comprehensive privacy or safety guarantee. Do not enter personal identifiers
or actual grievance data. The chat endpoint has no authority to create or resolve
tickets. Audit still records metadata only. No new dependencies or DB changes.

Run tests:
```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
```

The 21 automated tests passed with mocked Gemini responses. The actual provider
and browser interaction must be verified locally with your configured API key.
