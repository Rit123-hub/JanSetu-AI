# JanSetu AI · Extension 05 notification delivery upgrade

## Scope
Add opt-in SMS and email delivery to the *existing* citizen follow-up monitor. This is an incremental patch for Extension 05, not Extension 06. Existing six agents, case records, policy versions, evidence approval and independent citizen verification remain unchanged. No actual department is contacted. All grievances remain fictional demo cases. The only real destinations allowed in live mode are the operator's approved, consenting test recipients. Ownership is established by the operator's approval out of band, not by OTP. This is not a production multi-citizen contact directory.

## Install on Windows
Stop the running server before installing. Extract this archive into a separate directory, **not** inside the repository. From the extracted directory (where INSTALL_NOTIFICATIONS.ps1 appears):

    powershell -NoProfile -ExecutionPolicy Bypass -File .\INSTALL_NOTIFICATIONS.ps1 -ProjectRoot D:\JanSetu-AI

The installer validates every changed file against the Extension 05 baseline or the already-upgraded copy before copying anything. If a conflict is reported, stop and merge using NOTIFICATIONS.patch; do not overwrite teammate changes. Source backups are written to a fresh folder under TEMP. The installer does not touch .env, .venv, or any SQLite database. The two new tables are created automatically on startup. No pip dependencies were added: httpx is existing; SMTP uses Python's standard library.

    cd D:\JanSetu-AI
    .\.venv\Scripts\python.exe -m unittest tests.test_notifications tests.test_citizen_continuity -v
    node tests/test_notifications_ui.cjs
    .\.venv\Scripts\python.exe -m uvicorn backend.main:app --host 127.0.0.1 --port 8000

Use Ctrl+F5 in the browser once online. The service worker version has changed; it still caches only the public shell.

## Demo test (default, no external network)
Set mode in PowerShell before starting the server:
    $env:JANSETU_NOTIFICATION_MODE = "demo"
    $env:JANSETU_REPLY_REMINDER_SECONDS = "20"
    $env:JANSETU_URGENT_REPLY_SECONDS = "10"
    $env:JANSETU_REPLY_ATTENTION_SECONDS = "40"

1. Submit a NEW fictional report using local guidance, then open Track grievances. Do not reuse a wait episode whose two reminders are already exhausted.
2. Under SMS & email reminders, click Manage reminders. Use the private verification code issued with this case (the saved browser code should be prefilled).
3. Select SMS and Email, check simulated delivery consent, and Save reminder preferences. No phone or email needed. Complete this before triggering an outstanding-reply episode, e.g. before the officer's Gemini classification or before sending a case for citizen verification.
4. Trigger a missing-details request or Awaiting confirmation, and leave the citizen silent. With the demonstration timers the first urgent reminder becomes due in 10 seconds, second after another 10 seconds; allow additional time for the workers. Routine reminders use 20-second intervals. The independent reply monitor checks every 1–5 seconds and the delivery worker checks every 3 seconds.
5. Officer > Citizen follow-up > SMS & email delivery. Check now refreshes in-app reminders and the dashboard; delivery is background-only, so wait a few seconds and Check now again. Two simulated deliveries per channel at most for the episode. The case remains open. Track > Manage reminders again to view the authenticated delivery ledger.
6. Disable SMS & email from the citizen panel. Future external deliveries stop; in-app reminders remain. No need to repeat this for previously saved in-app cases.

## Live email setup (recommended first)
In your existing D:\JanSetu-AI\.env append only the relevant settings from NOTIFICATIONS.env.example. Keep secrets off GitHub and out of screenshots/chat. Use your own approved recipient and an SMTP account/provider that permits authenticated SMTP submission with TLS.
* JANSETU_NOTIFICATION_MODE=live
* JANSETU_NOTIFICATION_SECRET: generate locally: `python -c "import secrets; print(secrets.token_hex(32))"` (do not share the result).
* JANSETU_NOTIFICATION_TEST_EMAIL: your own consenting test inbox.
* JANSETU_SMTP_HOST, JANSETU_SMTP_PORT (587 or 465), JANSETU_SMTP_USERNAME, JANSETU_SMTP_PASSWORD, JANSETU_SMTP_FROM: copy from your provider. Use an application credential where required. Never use an ordinary email account password if the provider expects an app password.
* If setting variables in .env, remove any same-name PowerShell overrides or restart from a new shell. python-dotenv does not override existing process variables.

Restart the server, then open a fresh fictional grievance in Track grievances. Manage reminders > Email, enter the **same approved test email**, accept live-mode consent, save. Trigger a future reminder event as in the demo. Check your inbox/spam and the dashboard. Provider accepted means SMTP accepted the message, not proof that it arrived. Previously recorded demo consent and reminder events do not authorize or trigger live delivery.

## Live SMS setup
Use a Twilio SMS-capable sender approved for your destination. Set JANSETU_NOTIFICATION_TEST_PHONE and JANSETU_TWILIO_FROM in E.164 international format, JANSETU_TWILIO_ACCOUNT_SID and JANSETU_TWILIO_AUTH_TOKEN in .env. Restart and enroll your own approved test phone. For trial accounts verify the test recipient in Twilio; country/sender restrictions, provider fees and delivery rules apply. Consult your account and provider before sending; no live delivery was attempted during development.
Reference: https://www.twilio.com/docs/messaging/api/message-resource

If only one channel has valid configuration, only that channel is available. Mode changes require fresh consent. Setting mode=off and restarting prevents new external attempts. Stop the server to immediately stop background checks (a send already in progress cannot be recalled). Remove the demo timer variables to restore production-like defaults.

## Delivery and privacy
- Notifications attach to the unique original follow-up event, not a second scheduler. Each reminder and channel has a unique SQLite outbox entry. A claim is saved before external I/O. No network calls while holding the write lock.
- Modes: demo (simulated), live (TLS SMTP and HTTPS Twilio), off. Unknown values fail closed. Consent is per ticket/channel and pinned to mode + HMAC of one operator-approved destination. Real contact addresses stay in local configuration, not complaint text, storage in the browser, case history, AI prompts, or notification tables. They are transmitted only to the selected delivery provider.
- Enrollment and opt-out require the citizen code even when an officer is logged in. No public contact directory. Protected cases are not eligible for outbound reminders. Changed consent, changed destination, mode changes, a closed case, or no longer outstanding reply cancel queued sends. Enabling after earlier reminders does not retroactively send them.
- Generic messages disclose neither complaint contents nor tracking ID nor private verification code. The citizen must return to their saved case.
- State labels: queued locally, sending, simulated, provider accepted, failed, outcome unknown, not sent. No delivery receipt callbacks or delivery-status polling; provider acceptance and actual receipt are distinguished. Automatic replay after an ambiguous failure is intentionally suppressed to avoid duplicate real messages. If a worker dies with a claimed row, the stale claim becomes uncertain after 3 minutes. A failed external attempt does not remove the in-app notification or prevent the next distinct scheduled reminder. Already in-flight sends cannot be recalled. No retry queue that could spam a recipient.
- Ten live attempts total per UTC day per local DB across both channels, in addition to the existing two reminders per episode. Use the UI delivery ledger to inspect failures. This is a demo safety cap, not a production quota/notification policy.
- Live mode requires actual provider credentials/connectivity and operator approval; adapters are tested with mocks, not with a real provider account. No secret is supplied in the package. Local server must remain running for real-time monitoring; no reminder is sent while the server is stopped. Offline report queuing and idempotent grievance creation are unchanged.

## Git
Review the exact files in NOTIFICATIONS_MANIFEST.json, stage only source changes you intend to publish. Do not stage the nested extraction directory, .env, credentials, local DB, or backups. The env example can be committed because it is blank. Keep local test configuration separate. Review any conflicts with your Extension 03 teammate before merging.
