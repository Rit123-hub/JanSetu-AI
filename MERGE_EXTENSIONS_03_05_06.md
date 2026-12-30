# Integration of Extensions 03, 05 and 06

Inputs: Git archive of main `bfe7ac9a96c376a298fd24f81f4e945d014daec4` and citizen-continuity `8c7b5e2aee5ffc21031fad2d2e37ce74a7cb3bc1`. Common Extension 04 baseline was obtained from our previous project workspace. Integration retains both teams' source; no new Extension 07 work.

- Extension 03 linked department tasks, dependencies, progress/transfer/loop escalation, citizen-safe task view, and the closure gate remain present.
- Extension 05 idempotent registration, drafts, offline retry, reply monitoring and notification preferences/delivery remain present. Both legacy and idempotent submissions now plan department tasks; a replay of a completed receipt never creates another task plan. The citizen task endpoint is read-only and returns only public task fields, not owners or transfer history. Protected cases remain hidden.
- Extension 06 recurring hotspots module, API and synthetic comparison remain present, now with three explicit classifications: likely duplicate reports, possible persistent/unverified repeat, and recurrence following a citizen-confirmed closure. Time gaps, officer completion claims, disputed repairs and synthetic historical dates cannot alone establish a recurrence. An earlier same-family closure must precede a new report; an old duplicate group cannot override that repair boundary. Case-level dates distinguish reported repair from citizen-confirmed closure; prior and later case IDs are cited. Reviews are bound to the full cited evidence (old review records remain in the database but require re-review under the new signature). No actual inspection is dispatched.
- Both sets of SQLite tables and the earlier task-table migration are present. No existing data is dropped or reset. The offline worker caches only the public page and its static hotspots script, never API responses. The older main-only follow-up API was not registered and referenced nonexistent service functions; the working Extension 05 API is retained.
- The merge adds the already imported python-dotenv dependency to the previously incomplete tracked requirements.txt. No credentials are included.
- The prior Gmail real-send demo was verified by the developer on their own laptop; no live email/SMS is sent by integration tests. Twilio provider credentials and live SMS test are still pending.
- Raw organiser synthetic V1 CSVs and generated local ML artifacts are ignored by Git. Use your existing data/raw files and optional local model artifacts when testing a clean checkout. Neither branch archive included them. This integration does not commit them or overwrite local databases, drafts, or .env.

Run `python -m unittest discover -s tests -v` and all `tests/*_ui.cjs` files with Node. The new integration tests verify both submission routes, replay and task coordination, closure gates followed by citizen-reminder waiting, hotspot approval and additive database initialization. The optional Playwright offline browser check needs an installed Chromium executable.


## Extension 06 revised demo

Officer workspace → Recurring hotspots → Load demo comparison.

- Demo Lake Road: four reports close in time, one likely incident.
- Demo Market Lane: two reports months apart without confirmed closure, possible persistent/unverified repeat, no automatic recurrence classification.
- Demo Temple Street: separate water/road reports months apart, an earlier citizen-confirmed water closure, and a later water leak; the recommendation cites the actual return pair. Expand Cited cases to examine repair evidence per report. Approve or dismiss the proposed inspection for officer review; repeating an approval does not create another record.
- Confidence is heuristic; textual locality may group different physical sites. Citizen confirmation is a workflow record, not independent proof of a physical repair. Historical resolved dates remain supporting context only.
