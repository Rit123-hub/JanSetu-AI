# JanSetu AI — Continue conversation after a draft is ready

Apply after the Conversational Upgrade. Stop the server with Ctrl+C, back up your
custom source changes, and extract this ZIP into D:\JanSetu-AI, replacing the
included files. No dependency, database or API key changes are required.

## Changes
* Gemini chat remains enabled (with consent) even after a grievance can be reviewed.
* You may continue with duration, public location corrections, or issue details.
* The draft regenerates after each successful response. If you have manually
  edited it, continuing chat prompts before replacing those direct edits.
* The prompt asks Gemini to keep reported duration in the complaint itself.
* Network errors explain the backend connection issue rather than merely saying
  "Failed to fetch." An unsuccessful request preserves the input and draft.
* If a ticket submission loses its response, its outcome is unknown. Check the
  officer dashboard for the case before retrying. There is no automatic retry.
* Local offline mode retains its existing review step. Registration still needs
  explicit confirmation. The demo is not authenticated; use fictional data only.

## Start and check
In the existing PowerShell terminal with the configured Gemini key:

```powershell
cd D:\JanSetu-AI
.\.venv\Scripts\python.exe -m uvicorn backend.main:app --host 127.0.0.1 --port 8000
```

Open http://127.0.0.1:8000/health in a new browser tab. Expected JSON includes
status "ok" and database "sqlite". If it fails, inspect the VS Code terminal.
Refresh http://127.0.0.1:8000 with Ctrl+F5. Select Gemini mode and consent.
Test this fictitious complaint, "A streetlight is broken in Demo Ward 04."
After the draft appears, send "It has been broken for five days." The Send
button should remain active; inspect the duration and the complaint text.
Review before submitting. If you previously attempted to submit and saw a
network error, check the officer dashboard before trying again.

If errors persist, inspect the terminal when the request fails, and share the
error traceback/status without any API key or personal information. A working
health endpoint does not by itself prove Gemini or submission is working.

## Verification
21 backend tests passed with mocked Gemini responses. JavaScript syntax and
mocked DOM handler checks passed for continuing chat, updating the draft, and
preserving the message/draft on network errors. Actual browser interaction and
live Gemini must be checked on your computer; a browser executable was unavailable
in the development environment. The underlying cause of your network error
cannot be established without your local logs.
