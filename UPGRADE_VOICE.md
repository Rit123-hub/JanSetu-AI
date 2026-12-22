# JanSetu AI — Agent 01 voice intake

Apply this patch to the Agent 01 conversational / chat continuity version that
was committed to GitHub. It includes an updated frontend, the new transcription
endpoint, voice schema/agent and tests. It does not replace your system prompt,
main.py, database, virtual environment, requirements or Gemini API key. Back up
any local frontend/API customizations before replacing included files.

## Install

Stop Uvicorn (Ctrl+C). In your project terminal:

```powershell
git switch feature/ai-orchestration
```

Extract the ZIP directly into D:\JanSetu-AI, replacing included paths.
In the same terminal where your Gemini key is configured:

```powershell
.\.venv\Scripts\python.exe -m uvicorn backend.main:app --reload --host 127.0.0.1 --port 8000
```

Open http://127.0.0.1:8000 in Chrome or Edge, refresh Ctrl+F5. Select
Gemini conversational AI and approve fictional text processing.
Open Voice input below the chat. Approve audio consent, Record, allow microphone
permission, speak a fictional complaint, then Stop. Preview the clip, then
explicitly choose Transcribe. Review the editable transcription, Use transcript,
review the chat composer and press Send. The existing citizen confirmation
gate still controls actual ticket creation.

Fictional test examples:
- English: A fictional streetlight is broken in Demo Ward 04 for five days.
- Hindi: डेमो वार्ड चार में काल्पनिक स्ट्रीट लाइट पाँच दिनों से बंद है।
- Marathi: डेमो वॉर्ड चारमध्ये काल्पनिक पथदिवा पाच दिवसांपासून बंद आहे.

## How it works

MediaRecorder (WebM/Opus or Ogg/Opus) -> preview -> explicit consent and upload
-> POST /api/intake/transcribe -> Gemini audio input with structured
transcript -> citizen review -> existing text intake workflow.

Client limits the clip to 30 seconds. Server checks base64 length, a 2 MiB
decoded audio limit and basic file signatures. These are not full audio
validation or a server-side duration check. The API key remains server-side.
Gemini receives raw audio ONLY when Transcribe is clicked; do not record
personal identifiers or actual grievances. The local application does not save
audio, prompts or transcripts to execution logs. Metadata appears under
Voice transcription in Audit & agents. Provider data handling is governed by
its own terms; store=false is not a guarantee of zero retention. Whether the
configured model accepts audio and recognizes the selected language accurately
must be tested live. If microphone permission, transcription, network or model
support fails, typed intake remains available.

Google's audio / multimodal API docs:
https://ai.google.dev/gemini-api/docs/audio
https://ai.google.dev/gemini-api/docs/get-started

## Verification and commit

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
git status
git add backend/api/intake.py backend/agents/voice_agent.py backend/schemas/voice.py frontend/index.html tests/test_voice_agent.py UPGRADE_VOICE.md
git commit -m "Add multilingual voice intake with editable transcription"
git push -u origin feature/ai-orchestration
```

29 tests passed on the reconstructed Agent 01 baseline (8 new voice tests).
Gemini was mocked. JavaScript syntax and mocked voice UI controls passed.
Browser microphone hardware and real Gemini transcription still need local
verification. This patch is for the baseline before Case Memory was applied.
