# JanSetu AI on Windows
Start in the Binary_Rebels folder. Use Python 3.12, pip and Node.js 20 or later for UI checks. Internet is needed for dependencies and the first multilingual model download. No deployment is required.

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r .\06_Setup_Instructions\Requirements.txt
.\.venv\Scripts\python.exe .\01_Source_Code\Other_Files\prepare.py
Set-Location .\run
..\.venv\Scripts\python.exe -m unittest discover -s tests -v
Get-ChildItem .\tests\*.cjs | ForEach-Object { node $_.FullName; if ($LASTEXITCODE -ne 0) { throw $_.Name } }
```

The preparation step creates run/ with lowercase package names, data/raw, data/policy_updates, frontend, tests and a synthetic search index and empty model folders. It refuses to overwrite an existing run. On a case-sensitive OS use python3.12 and .venv/bin/python with forward slashes. Keep source edits in 01_Source_Code and prepare a fresh copy when rebuilding.

From run/ optionally rebuild the supplied search index for case memory and duplicate matching. If the model download is unavailable, skip the rebuild to inspect the rest of the app. These semantic features may be unavailable.

```powershell
..\.venv\Scripts\python.exe -m backend.agents.memory_agent build
..\.venv\Scripts\python.exe -m backend.agents.memory_agent status
```

Choose a private password of at least 12 characters. Configure optional settings from Environment_Configuration.md before launching.

```powershell
$env:JANSETU_OFFICER_PASSWORD = [System.Net.NetworkCredential]::new('', (Read-Host 'Officer password' -AsSecureString)).Password
..\.venv\Scripts\python.exe -m uvicorn backend.main:app --host 127.0.0.1 --port 8000
```

Wait for startup to finish. The app initializes SQLite and prepares SLA models. Open http://127.0.0.1:8000/health then http://127.0.0.1:8000 and use the administrator portal with admin and your chosen password. Use a separate browser profile for the citizen. API reference is at /docs. Stop with Ctrl+C. For later starts reuse run/ and run only the launch block.

Use fictional inputs only. Without a provider key use local guidance and the provider-mocked tests for deterministic assessment scenarios. Allow microphone access only for a consented voice test. If a service worker shows stale UI, open a clean browser profile. Keep tests separate from live provider settings.
