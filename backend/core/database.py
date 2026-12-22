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

@contextmanager
def transaction(path: Path, *, write=False):
    with closing(connect(path)) as db, db:
        if write:
            db.execute("BEGIN IMMEDIATE")
        yield db
