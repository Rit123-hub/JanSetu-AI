# Local settings
Use process variables or an untracked run/.env file. Restart after changing settings. No credentials are bundled.

| Variable | Use |
|---|---|
| JANSETU_OFFICER_PASSWORD | Required for officer access. Choose at least 12 characters. |
| JANSETU_OFFICER_USERNAME | Defaults to admin. |
| GEMINI_API_KEY, GEMINI_MODEL | Optional Google key and optional model override for consented conversation, voice, classification, evidence review and briefs. Quota or provider failure can leave assessments pending. |
| JANSETU_DB, JANSETU_DATA_DIR | Optional SQLite path and source CSV directory. Defaults are data/jansetu.db and data/raw inside run. |
| JANSETU_MEMORY_INDEX, JANSETU_SLA_MODEL | Optional local artifact paths. Keep defaults for the demo. |
| JANSETU_AUTO_GROUP, JANSETU_AUTONOMOUS_MOCK | Each defaults off. Set individually to 1 for high-confidence grouping or eligible simulated work on new submissions. |
| JANSETU_MONITOR_SECONDS | Monitor interval, default 60 seconds. |
| JANSETU_REPLY_REMINDER_SECONDS, JANSETU_URGENT_REPLY_SECONDS, JANSETU_REPLY_ATTENTION_SECONDS | Optional reminder and attention delays in seconds. |
| JANSETU_SENIOR_OFFICER, JANSETU_POLICY_THRESHOLD | Optional escalation owner label and policy confidence threshold. Leave defaults during evaluation. |
| JANSETU_NOTIFICATION_MODE | Keep demo for simulation. Live mode requires consent, a private notification secret, approved test recipients and SMTP or Twilio settings in NOTIFICATIONS.env.example. Provider acceptance does not guarantee delivery. |
| JANSETU_LANGFUSE_EXPORT | Optional tracing. Enable with 1 only with LANGFUSE_PROJECT_ID, LANGFUSE_SECRET_KEY and appropriate LANGFUSE_REGION. |
| JANSETU_SKIP_DOTENV | Use 1 to skip loading the local file. |

To opt into both automation features for a demo in PowerShell, set these before starting the server.

```powershell
$env:JANSETU_AUTO_GROUP = "1"
$env:JANSETU_AUTONOMOUS_MOCK = "1"
```

Never commit the local environment, private keys, session information, working database or real citizen records.
