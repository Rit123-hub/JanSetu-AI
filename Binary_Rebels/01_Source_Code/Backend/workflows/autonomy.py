"""Server-owner opt-in for routine, local mock actions only."""
import hashlib
import json
import os


def enabled():
    return os.getenv("JANSETU_AUTONOMOUS_MOCK", "0") == "1"


def signature(db, ticket):
    """Fingerprint external gate inputs, not agent logs or timer ticks.

    A changed input permits one new analysis run for an enrolled case.
    No complaint text, private details or complete evidence is persisted.
    """
    def rows(sql, args=(ticket,)):
        return [list(r) for r in db.execute(sql, args)]

    group = rows("""SELECT g.id,g.representative FROM incident_members m
                     JOIN incident_groups g ON g.id=m.group_id
                     WHERE m.ticket=? AND g.state='active'""")
    peers = []
    shared = []
    if group:
        gid, rep = group[0]
        peers = rows("""SELECT m.ticket,t.status,
            (SELECT id FROM policy_runs WHERE ticket=m.ticket ORDER BY rowid DESC LIMIT 1)
            FROM incident_members m JOIN tickets t ON t.id=m.ticket
            WHERE m.group_id=? ORDER BY m.ticket""", (gid,))
        if rep != ticket:
            shared = rows("SELECT id,state FROM work_orders WHERE ticket=? ORDER BY rowid DESC LIMIT 1", (rep,))
    inputs = [
        rows("SELECT status FROM tickets WHERE id=?"),
        rows("SELECT id FROM policy_runs WHERE ticket=? ORDER BY rowid DESC LIMIT 1"),
        rows("SELECT version,revision FROM policy_active_state ORDER BY singleton", ()),
        rows("SELECT id,review_state FROM evidence_submissions WHERE ticket=? ORDER BY rowid"),
        rows("SELECT id,status,required,escalated FROM grievance_tasks WHERE ticket=? ORDER BY id"),
        group, peers, shared,
    ]
    return hashlib.sha256(json.dumps(inputs, separators=(",", ":"), ensure_ascii=False).encode()).hexdigest()
