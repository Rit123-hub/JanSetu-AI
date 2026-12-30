import sqlite3
from contextlib import contextmanager, closing
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS tickets (
    id TEXT PRIMARY KEY,
    locality TEXT NOT NULL,
    complaint TEXT NOT NULL,
    status TEXT NOT NULL CHECK (
        status IN ('Awaiting review', 'Awaiting confirmation', 'Closed', 'Reopened')
    )
);
CREATE TABLE IF NOT EXISTS events (
    seq INTEGER PRIMARY KEY,
    ticket TEXT NOT NULL REFERENCES tickets(id),
    actor TEXT NOT NULL,
    note TEXT NOT NULL,
    created TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX IF NOT EXISTS events_ticket_idx ON events(ticket, seq);
CREATE TABLE IF NOT EXISTS intake_runs (
    id TEXT PRIMARY KEY,
    model TEXT NOT NULL,
    status TEXT NOT NULL CHECK(status IN ('success', 'error')),
    latency_ms INTEGER NOT NULL CHECK(latency_ms >= 0),
    created TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS policy_runs (
    id TEXT PRIMARY KEY,
    ticket TEXT NOT NULL REFERENCES tickets(id),
    restricted INTEGER NOT NULL CHECK(restricted IN (0,1)),
    payload TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS policy_ticket_idx ON policy_runs(ticket);
CREATE TABLE IF NOT EXISTS memory_runs (
    id TEXT PRIMARY KEY,
    ticket TEXT NOT NULL REFERENCES tickets(id),
    payload TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS memory_ticket_idx ON memory_runs(ticket);
CREATE TABLE IF NOT EXISTS duplicate_runs (
    id TEXT PRIMARY KEY,
    ticket TEXT NOT NULL REFERENCES tickets(id),
    payload TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS duplicate_ticket_idx ON duplicate_runs(ticket);
CREATE TABLE IF NOT EXISTS incident_groups (
    id TEXT PRIMARY KEY,
    representative TEXT NOT NULL REFERENCES tickets(id),
    category_id TEXT NOT NULL,
    created TEXT NOT NULL,
    state TEXT NOT NULL CHECK(state IN ('active','dissolved'))
);
CREATE TABLE IF NOT EXISTS incident_members (
    group_id TEXT NOT NULL REFERENCES incident_groups(id),
    ticket TEXT NOT NULL UNIQUE REFERENCES tickets(id),
    PRIMARY KEY(group_id,ticket)
);
CREATE TABLE IF NOT EXISTS predictive_runs (
    id TEXT PRIMARY KEY,
    ticket TEXT NOT NULL REFERENCES tickets(id),
    payload TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS predictive_ticket_idx ON predictive_runs(ticket);
CREATE TABLE IF NOT EXISTS action_runs (
    id TEXT PRIMARY KEY,
    ticket TEXT NOT NULL REFERENCES tickets(id),
    payload TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS action_ticket_idx ON action_runs(ticket);
CREATE TABLE IF NOT EXISTS work_orders (
    id TEXT PRIMARY KEY,
    ticket TEXT NOT NULL REFERENCES tickets(id),
    state TEXT NOT NULL CHECK(state IN ('assigned','completed','cancelled')),
    payload TEXT NOT NULL
);
CREATE UNIQUE INDEX IF NOT EXISTS active_work_order_idx ON work_orders(ticket) WHERE state='assigned';
CREATE TABLE IF NOT EXISTS action_applications (
    ticket TEXT NOT NULL REFERENCES tickets(id),
    order_id TEXT NOT NULL REFERENCES work_orders(id),
    created TEXT NOT NULL,
    PRIMARY KEY(ticket,order_id)
);
CREATE TABLE IF NOT EXISTS action_escalations (
    id TEXT PRIMARY KEY,
    ticket TEXT NOT NULL REFERENCES tickets(id),
    policy_run_id TEXT NOT NULL,
    band TEXT NOT NULL,
    payload TEXT NOT NULL,
    UNIQUE(ticket,policy_run_id,band)
);
CREATE TABLE IF NOT EXISTS incident_events (
    id TEXT PRIMARY KEY,
    group_id TEXT NOT NULL REFERENCES incident_groups(id),
    payload TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS citizen_users (
 id TEXT PRIMARY KEY, username TEXT NOT NULL UNIQUE COLLATE NOCASE,
 full_name TEXT NOT NULL, email TEXT NOT NULL UNIQUE COLLATE NOCASE,
 phone TEXT NOT NULL DEFAULT '', password_hash TEXT NOT NULL,
 role TEXT NOT NULL DEFAULT 'citizen' CHECK(role='citizen'),
 is_active INTEGER NOT NULL DEFAULT 1 CHECK(is_active IN (0,1)),
 created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS citizen_sessions (
 token_hash TEXT PRIMARY KEY, user_id TEXT NOT NULL REFERENCES citizen_users(id), expires REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS citizen_ticket_owners (
 ticket TEXT PRIMARY KEY REFERENCES tickets(id), user_id TEXT NOT NULL REFERENCES citizen_users(id)
);
CREATE INDEX IF NOT EXISTS citizen_owners_user ON citizen_ticket_owners(user_id);
CREATE TABLE IF NOT EXISTS citizen_auth_attempts (
 kind TEXT NOT NULL, subject_hash TEXT NOT NULL, attempted_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS citizen_attempts_kind ON citizen_auth_attempts(kind,attempted_at);
CREATE TABLE IF NOT EXISTS officer_sessions (
 token_hash TEXT PRIMARY KEY, expires REAL NOT NULL, password_tag TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS login_attempts (attempted_at REAL NOT NULL);
CREATE TABLE IF NOT EXISTS citizen_capabilities (
 ticket TEXT PRIMARY KEY REFERENCES tickets(id), token_hash TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS workflow_runs (
 id TEXT PRIMARY KEY, ticket TEXT NOT NULL REFERENCES tickets(id),
 state TEXT NOT NULL, queued_at REAL NOT NULL, updated_at REAL NOT NULL,
 payload TEXT NOT NULL, export_state TEXT NOT NULL DEFAULT 'not_sent'
);
CREATE UNIQUE INDEX IF NOT EXISTS active_workflow_idx ON workflow_runs(ticket) WHERE state IN ('queued','running');
CREATE TABLE IF NOT EXISTS policy_snapshots (
 version TEXT PRIMARY KEY, digest TEXT NOT NULL, snapshot TEXT NOT NULL, activated_at TEXT NOT NULL
);
-- Active version is independent of immutable snapshot import order.
CREATE TABLE IF NOT EXISTS policy_active_state (
 singleton INTEGER PRIMARY KEY CHECK(singleton=1),
 version TEXT NOT NULL CHECK(version IN ('V1','V2','V3','V4')),
 revision INTEGER NOT NULL CHECK(revision>=0)
);
CREATE TABLE IF NOT EXISTS policy_retained_protections (
 ticket TEXT PRIMARY KEY REFERENCES tickets(id),
 policy_version TEXT NOT NULL,
 retained_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE VIEW IF NOT EXISTS protected_policy_tickets AS
 SELECT ticket FROM policy_runs WHERE restricted=1
 UNION SELECT ticket FROM policy_retained_protections;
CREATE TABLE IF NOT EXISTS policy_update_log (
 seq INTEGER PRIMARY KEY, version TEXT NOT NULL, outcome TEXT NOT NULL, message TEXT NOT NULL, created TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS ticket_policy_context (
 ticket TEXT PRIMARY KEY REFERENCES tickets(id), taluka TEXT, answers_json TEXT NOT NULL DEFAULT '{}'
);
CREATE TABLE IF NOT EXISTS security_events (
 seq INTEGER PRIMARY KEY, ticket TEXT REFERENCES tickets(id), source TEXT NOT NULL,
 reason TEXT NOT NULL, occurrences INTEGER NOT NULL CHECK(occurrences > 0),
 created TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX IF NOT EXISTS security_ticket_idx ON security_events(ticket);
CREATE TABLE IF NOT EXISTS evidence_submissions (
 id TEXT PRIMARY KEY, ticket TEXT NOT NULL REFERENCES tickets(id),
 policy_run_id TEXT NOT NULL, cycle_seq INTEGER NOT NULL,
 review_state TEXT NOT NULL CHECK(review_state IN ('pending','approved','needs_more','rejected')),
 created_at TEXT NOT NULL, report TEXT NOT NULL,
 before_raw_sha TEXT NOT NULL, after_raw_sha TEXT NOT NULL,
 before_pixel_sha TEXT NOT NULL, after_pixel_sha TEXT NOT NULL,
 before_preview BLOB NOT NULL, after_preview BLOB NOT NULL
);
CREATE INDEX IF NOT EXISTS evidence_ticket_idx ON evidence_submissions(ticket,cycle_seq);
CREATE INDEX IF NOT EXISTS evidence_before_sha_idx ON evidence_submissions(before_raw_sha,before_pixel_sha);
CREATE INDEX IF NOT EXISTS evidence_after_sha_idx ON evidence_submissions(after_raw_sha,after_pixel_sha);
CREATE TABLE IF NOT EXISTS evidence_reviews (
 seq INTEGER PRIMARY KEY, evidence_id TEXT NOT NULL REFERENCES evidence_submissions(id),
 decision TEXT NOT NULL CHECK(decision IN ('approve','request_more','reject')),
 note TEXT NOT NULL, corroborated INTEGER NOT NULL CHECK(corroborated IN (0,1)),
 created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS submission_receipts (
 key_hash TEXT PRIMARY KEY, request_hash TEXT NOT NULL,
 ticket TEXT NOT NULL UNIQUE REFERENCES tickets(id),
 state TEXT NOT NULL CHECK(state IN ('pending','processing','done')),
 claim_token TEXT, claimed_at REAL NOT NULL DEFAULT 0,
 created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS citizen_followups (
 id TEXT PRIMARY KEY, ticket TEXT NOT NULL REFERENCES tickets(id),
 kind TEXT NOT NULL CHECK(kind IN ('missing_details','confirmation')),
 anchor TEXT NOT NULL, waiting_since TEXT NOT NULL,
 active INTEGER NOT NULL CHECK(active IN (0,1)),
 ended_at TEXT
);
CREATE UNIQUE INDEX IF NOT EXISTS active_followup_idx ON citizen_followups(ticket) WHERE active=1;
CREATE TABLE IF NOT EXISTS citizen_reminders (
 followup_id TEXT NOT NULL REFERENCES citizen_followups(id),
 event_type TEXT NOT NULL CHECK(event_type IN ('reminder_1','reminder_2','attention')),
 created_at TEXT NOT NULL, PRIMARY KEY(followup_id,event_type)
);
-- Separate contact consent and delivery ledger; never store recipient addresses here.
CREATE TABLE IF NOT EXISTS notification_preferences (
 ticket TEXT NOT NULL REFERENCES tickets(id),
 channel TEXT NOT NULL CHECK(channel IN ('sms','email')),
 mode TEXT NOT NULL CHECK(mode IN ('demo','live')),
 target_tag TEXT NOT NULL, consent_id TEXT NOT NULL, consent_at TEXT NOT NULL,
 PRIMARY KEY(ticket,channel)
);
CREATE TABLE IF NOT EXISTS notification_deliveries (
 id TEXT PRIMARY KEY,
 followup_id TEXT NOT NULL, event_type TEXT NOT NULL,
 channel TEXT NOT NULL CHECK(channel IN ('sms','email')),
 mode TEXT NOT NULL CHECK(mode IN ('demo','live')),
 consent_id TEXT NOT NULL, target_tag TEXT NOT NULL,
 state TEXT NOT NULL CHECK(state IN ('pending','sending','simulated','accepted','failed','uncertain','cancelled')),
 created_at TEXT NOT NULL, attempted_at TEXT, finished_at TEXT, reason TEXT,
 UNIQUE(followup_id,event_type,channel),
 FOREIGN KEY(followup_id,event_type) REFERENCES citizen_reminders(followup_id,event_type)
);
CREATE INDEX IF NOT EXISTS notification_pending_idx ON notification_deliveries(state,created_at);
CREATE TABLE IF NOT EXISTS grievance_tasks (
 id TEXT PRIMARY KEY, ticket TEXT NOT NULL REFERENCES tickets(id),
 title TEXT NOT NULL, department TEXT NOT NULL, owner TEXT NOT NULL, deadline TEXT NOT NULL,
 status TEXT NOT NULL DEFAULT 'open' CHECK(status IN ('open','in_progress','completed')),
 escalated INTEGER NOT NULL DEFAULT 0, progress INTEGER NOT NULL DEFAULT 0, last_note TEXT NOT NULL DEFAULT '', required INTEGER NOT NULL DEFAULT 1
);
CREATE TABLE IF NOT EXISTS task_dependencies (
 task TEXT NOT NULL REFERENCES grievance_tasks(id), depends_on TEXT NOT NULL REFERENCES grievance_tasks(id),
 PRIMARY KEY(task,depends_on)
);
CREATE TABLE IF NOT EXISTS task_transfers (
 seq INTEGER PRIMARY KEY, task TEXT NOT NULL REFERENCES grievance_tasks(id),
 from_dept TEXT NOT NULL, to_dept TEXT NOT NULL, from_owner TEXT NOT NULL, to_owner TEXT NOT NULL,
 reason TEXT NOT NULL, progress_mark INTEGER NOT NULL, outcome TEXT NOT NULL,
 created TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS hotspot_reviews (
 key TEXT NOT NULL, signature TEXT NOT NULL, decision TEXT NOT NULL, note TEXT NOT NULL, proposal TEXT NOT NULL,
 created TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP, PRIMARY KEY(key,signature)
);
-- Extension 07: additive ownership, deadlines, trigger ledger and in-app inbox.
CREATE TABLE IF NOT EXISTS case_escalation_state (
 ticket TEXT PRIMARY KEY REFERENCES tickets(id),
 submitted_at TEXT NOT NULL, original_due_at TEXT, policy_due_at TEXT,
 policy_version TEXT NOT NULL, department TEXT NOT NULL, duty_owner TEXT NOT NULL,
 level INTEGER NOT NULL CHECK(level BETWEEN 0 AND 2),
 owner TEXT NOT NULL, due_at TEXT, deadline_revision INTEGER NOT NULL DEFAULT 0,
 supervisor_hours INTEGER NOT NULL, senior_hours INTEGER NOT NULL,
 human_attention INTEGER NOT NULL DEFAULT 0 CHECK(human_attention IN (0,1)),
 demo_clock TEXT
);
CREATE TABLE IF NOT EXISTS case_escalation_events (
 seq INTEGER PRIMARY KEY, ticket TEXT NOT NULL REFERENCES tickets(id),
 trigger_key TEXT NOT NULL, kind TEXT NOT NULL,
 created_at TEXT NOT NULL, reason TEXT NOT NULL,
 from_level INTEGER, to_level INTEGER NOT NULL, from_owner TEXT, to_owner TEXT NOT NULL,
 previous_due_at TEXT, next_due_at TEXT, policy_version TEXT NOT NULL,
 notify_owner TEXT, acknowledged_at TEXT,
 UNIQUE(ticket,trigger_key)
);
CREATE INDEX IF NOT EXISTS case_escalation_events_ticket ON case_escalation_events(ticket,seq);
CREATE TABLE IF NOT EXISTS monitor_cycles (
 id TEXT PRIMARY KEY, created TEXT NOT NULL, payload TEXT NOT NULL
);
"""

def connect(path: Path):
    db = sqlite3.connect(path, timeout=10)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA foreign_keys=ON")
    return db

def initialize(path: Path):
    path.parent.mkdir(parents=True, exist_ok=True)
    with closing(connect(path)) as db, db:
        db.executescript(SCHEMA)
        # Existing databases keep their last imported policy; do not reset to V1.
        db.execute("""INSERT OR IGNORE INTO policy_active_state(singleton,version,revision)
            VALUES (1,COALESCE((SELECT version FROM policy_snapshots ORDER BY rowid DESC LIMIT 1),'V1'),0)""")
        # A database from the first task build lacks the required flag.
        if "required" not in {r["name"] for r in db.execute("PRAGMA table_info(grievance_tasks)")}:
            db.execute("ALTER TABLE grievance_tasks ADD COLUMN required INTEGER NOT NULL DEFAULT 1")

@contextmanager
def transaction(path: Path, *, write=False):
    with closing(connect(path)) as db, db:
        if write:
            db.execute("BEGIN IMMEDIATE")
        yield db
