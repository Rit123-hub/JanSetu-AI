# Extension 08 — Citizen accounts and role-based access

This upgrade extends the existing role portals. It keeps Extension 07, all six
agents, grievance history, evidence, reminders, SLA tracking, Gemini and Langfuse.
The database migration is additive: it creates citizen_users, citizen_sessions,
citizen_ticket_owners and citizen_auth_attempts plus indexes. It never rewrites
or assigns existing ticket records automatically.

## Citizen experience

- Select Continue as Citizen, then Create an account or sign in. Register a
  fictional full name, case-insensitive unique username, unique email, optional
  phone and password (12+ characters). Email and phone are stored locally but
  not verified. Registration signs the citizen in.
- The homepage and tracking table list only that account's owned grievances.
  The account works from a different browser/device connected to the same server.
- A new report made from the signed-in citizen workspace is linked atomically
  to that citizen account. An idempotent retry must belong to the same account.
  A different citizen or guest cannot access account-owned ticket details,
  progress, department tasks, notification preferences or actions by supplying its
  tracking ID or old verification code. Officers can still review cases, but not
  impersonate an account owner to confirm or dispute.
- Account owners can confirm/dispute a repair and manage policy details/reminders
  via their authenticated session. All existing policy/evidence gates remain.
- To link an existing legacy case: sign in, open Track grievances, use Link an
  older grievance with its existing tracking ID and private verification code.
  The case retains its ID, history and deadlines. Linking is one-way; the old
  public tracking route becomes account restricted. No automatic ownership
  assignment is made based on name, browser or locality.
- Legacy / demo access intentionally retains the previous anonymous submission,
  public random-ID tracking and code-based workflow, including offline drafts and
  the fictional accountability test. It is not a bypass to account-owned cases.
  Do not claim a fictional accountability demo if you still need its guest link.
- Local browser drafts, outbox and saved codes are scoped by citizen account ID.
  Data from a previous anonymous workspace is left intact. Account sign-in
  requires a connection; offline drafts can still be edited in an established
  citizen workspace, and pending reports retry only in their original workspace.
  Do not use a shared browser profile for personal data.

## Officer experience

Officer username defaults to admin (optionally configured locally via
JANSETU_OFFICER_USERNAME); the existing JANSETU_OFFICER_PASSWORD remains valid.
Existing clients that omit username default to admin. No officer is created by
citizen registration; this is still the existing single shared demo officer
credential, not independent administrator accounts. Successful citizen/officer
sign-in revokes the other role's session in that browser. Sign out revokes the
server-side session. Both roles remain subject to existing backend checks.

## Security scope

Citizen passwords use salted memory-hard scrypt (N=32768, r=8, p=3, 32-byte
derived key), via Python's standard library: no extra dependency. Session
tokens are random; only their hashes are stored; cookies are HttpOnly,
SameSite=Strict and Secure on HTTPS. Sessions expire after eight hours.
Login/registration attempts are rate limited in SQLite. The existing same-origin
write protections apply. Account API routes do not send registration details,
passwords or session tokens to Gemini or Langfuse. Account contact details
are not notification consent; reminder opt-in remains a distinct workflow.
The local database contains contact information; back it up privately.
No email verification, password recovery, MFA, encrypted-at-rest storage or
production deployment hardening is claimed. Use fictional data on this local demo.

## Installation

First verify and commit the preceding role-portals upgrade on feature/role-portals.
Stop all JanSetu processes using the database. Extract this ZIP outside the
repository. Run the installer from the extracted folder:

    powershell -NoProfile -ExecutionPolicy Bypass -File "INSTALL_EXTENSION08.ps1" -ProjectRoot "D:\JanSetu-AI"

The private backup is placed outside the Git project. The installer verifies the
tested base and overlay hashes, creates feature/citizen-accounts and stages only
the named source/test/doc files. It never changes .env, data or .venv and does
not commit/push. The new tables are created on the next normal server startup.

## Test locally

    Get-ChildItem .\tests\*_ui.cjs | ForEach-Object { node $_.FullName; if ($LASTEXITCODE -ne 0) { throw "UI test failed" } }

In a separate test terminal (do not restart the live server from this terminal):

    $env:JANSETU_SKIP_DOTENV = "1"
    $env:JANSETU_NOTIFICATION_MODE = "off"
    $env:JANSETU_LANGFUSE_EXPORT = "0"
    $env:GEMINI_API_KEY = ""
    & ".\.venv\Scripts\python.exe" -m unittest discover -s tests -v

Tests use isolated temporary databases. Close the test terminal and start the
ordinary server from a new terminal with your existing .env untouched.

## Browser acceptance

1. Ctrl+F5 on http://127.0.0.1:8000/ (do not clear site data). Choose Citizen,
   create a fictional account A and sign in. Register a fictional grievance.
2. Sign out; create a distinct fictional account B. Confirm A's grievance is
   not listed; searching A's full ID gives not found. Register B's own case.
3. Sign out and sign in as A again, optionally in a private browser window.
   Verify A's original grievance appears with its unchanged ID/history.
4. Optional: link one eligible legacy test case with its existing private
   verification code. Verify it is now owned by A. Do not link real cases merely
   for testing. Wrong code / another citizen must not claim it.
5. Sign out and sign in as admin using the existing officer password. Confirm
   both test grievances appear to the officer and original records remain.
6. Continue the mock resolution workflow; an owner may independently confirm
   the outcome with the citizen session. No automatic closure.
7. Verify Langfuse worker status and Gemini configuration as before. Neither
   provider configuration is changed by the upgrade.

Automated Python and Node tests were run in a scratch copy. Perform the first
real Windows installer/browser verification locally.
