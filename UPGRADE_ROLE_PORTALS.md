# JanSetu AI — Citizen and officer portals

This incremental upgrade is based on the tested Extension 07 source. It changes
frontend navigation and the offline shell, not the backend or data model.

## Role selection

- Opening or refreshing the website shows a welcome screen with **Continue as
  Citizen** and **Officer sign in**.
- Citizen services contain Overview, Report a problem and Track grievances.
  No officer password is needed. Citizen verification codes are still required
  for sensitive citizen actions, and are not replaced by tracking IDs.
- Administrator / Officer opens the existing password sign-in if the session
  is not already authenticated. After successful authentication, the officer
  sidebar contains the existing administrative tools and protected endpoints.
- **Switch workspace / Sign out** lets the officer return to the chooser.
  Entering citizen services ends any existing officer session. Citizen API
  requests omit officer credentials even if a different tab signs in. Return
  to the officer role and sign in again for protected actions.
- **Open citizen tracking** in the accountability demo switches to the citizen
  role and loads the same grievance using public tracking access; the saved
  verification code remains available. Switch back and sign in to continue the
  officer demo.
- A pending or saved citizen draft can be resumed from the role chooser.
  Existing local storage, tracked cases, verification codes and pending
  submissions are deliberately retained. The old offline shell cache is
  replaced, not the browser's saved case information.

The role chooser is a navigation change, not a new authentication or real
multi-user account system. The existing shared demo officer password and
backend authorization continue to apply. Existing Gemini, Langfuse, evidence,
SLA, prediction, tasks, notification and accountability configurations are
unchanged. No real department is contacted.

## Installation

1. First finish the Extension 07 PR if it is still open, or use your committed
   Extension 07 branch as the base and merge that PR before opening this one.
   Do not reset or discard tracked changes to force the installation.
2. Stop the running Uvicorn server and any other processes using the local DB.
   Extract the ZIP outside the repository.
3. Run the provided PowerShell installer from the extracted directory:

       powershell -NoProfile -ExecutionPolicy Bypass -File "INSTALL_ROLE_PORTALS.ps1" -ProjectRoot "D:\JanSetu-AI"

   The installer refuses dirty tracked worktrees, unexpected source hashes,
   collisions or an existing feature branch. It creates a private backup of
   .env and data outside the Git project, creates feature/role-portals, and
   stages only six named source, test and documentation files. No automatic
   commit, push, database migration or changes to your original .env and data.

## Test

From your project directory (requires Node.js):

    Get-ChildItem .\tests\*_ui.cjs | ForEach-Object { node $_.FullName; if ($LASTEXITCODE -ne 0) { throw "UI test failed" } }

These are the original 13 frontend regression scripts plus the new role portal
test (14 total). In a separate test PowerShell terminal, to run backend tests
without saved provider configuration:

    $env:JANSETU_SKIP_DOTENV = "1"
    $env:JANSETU_NOTIFICATION_MODE = "off"
    $env:JANSETU_LANGFUSE_EXPORT = "0"
    $env:GEMINI_API_KEY = ""
    & ".\.venv\Scripts\python.exe" -m unittest discover -s tests -v

Close this test terminal before running the live local app, so the real server
loads the existing .env normally.

## Browser acceptance checks

Restart the usual local server from the original project using the same
database and provider configuration. Open http://127.0.0.1:8000/ and refresh
with Ctrl+F5 if the previous shell is visible. Do not clear site data: that
would remove saved tracking IDs and private verification codes.

1. Confirm the two role cards appear at the entry screen.
2. Select Citizen. Confirm only citizen navigation is visible and the
   previously tracked grievances can still be viewed.
3. Switch workspace. Select Officer. Try an incorrect password; confirm access
   is denied. Enter the existing officer password (do not share it).
4. Verify the officer dashboard, existing case list, case accountability,
   recurring hotspots and workflow center still work.
5. Sign out; confirm the chooser returns. Verify Citizen still opens without
   a password and tracking information is unchanged.
6. For a synthetic demo, the officer's Open citizen tracking link should
   switch to the citizen view with the same ID. Sign in again to return to
   the officer's accountability view.

The automated UI scripts passed in the build environment. Real browser and
Windows PowerShell installer checks are still required locally.
