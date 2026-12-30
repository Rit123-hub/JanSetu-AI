from pathlib import Path
from uuid import uuid4

from backend.core.database import transaction
from backend.schemas.grievance import Complaint, Decision
from backend.core import input_guard
from backend.services import security_audit

class MissingTicket(Exception):
    pass

class InvalidTransition(Exception):
    pass

class ResolutionNoteRequired(Exception):
    pass

class RestrictedCase(Exception):
    pass

TRANSITIONS = {
    "resolve": ({"Awaiting review", "Reopened"}, "Awaiting confirmation", "Officer"),
    "confirm": ({"Awaiting confirmation"}, "Closed", "Citizen"),
    "reopen": ({"Awaiting confirmation", "Closed"}, "Reopened", "Citizen"),
}

def _view(db, ticket_id):
    row = db.execute("SELECT * FROM tickets WHERE id=?", (ticket_id,)).fetchone()
    if row is None:
        raise MissingTicket("Tracking ID not found")
    events = db.execute(
        "SELECT actor,note,created FROM events WHERE ticket=? ORDER BY seq",
        (ticket_id,),
    )
    from backend.services import tasks  # imported here: tasks imports this module
    return {**dict(row), "events": tasks.history(db, ticket_id, [dict(event) for event in events])}

def _insert(db, data: Complaint, *, issue_code=False, verification_code=None, user_id=None):
    ticket_id = "JS-" + uuid4().hex
    complaint = input_guard.screen(data.complaint)
    locality = input_guard.screen(data.locality)
    db.execute(
        "INSERT INTO tickets(id,locality,complaint,status) VALUES (?,?,?,'Awaiting review')",
        (ticket_id, locality.redacted, complaint.redacted),
    )
    db.execute(
        "INSERT INTO events(ticket,actor,note) VALUES (?,'Citizen','Complaint submitted')",
        (ticket_id,),
    )
    security_audit.record(db, "citizen_report", set(complaint.reasons) | set(locality.reasons),
                          private=complaint.private or locality.private, ticket=ticket_id)
    from backend.core import citizen_auth
    citizen_auth.attach(db,ticket_id,user_id)
    result=_view(db,ticket_id)
    from backend.services import live_policy
    live_policy.set_context(db,result,getattr(data,"taluka",None),getattr(data,"answers",{}))
    if issue_code:
        from backend.core.security import issue_citizen_token
        result["verification_code"]=issue_citizen_token(db,ticket_id,token=verification_code)
    return result

def create(path: Path, data: Complaint, *, issue_code=False, user_id=None):
    with transaction(path, write=True) as db:
        return _insert(db,data,issue_code=issue_code,user_id=user_id)

def get(path: Path, ticket_id: str):
    with transaction(path) as db:
        return _view(db, ticket_id)

def queue(path: Path):
    with transaction(path) as db:
        rows = db.execute(
            "SELECT id,locality,status FROM tickets "
            "WHERE status IN ('Awaiting review','Reopened') ORDER BY rowid"
        )
        return [dict(row) for row in rows]

def decide(path: Path, ticket_id: str, data: Decision):
    allowed, target, actor = TRANSITIONS[data.action]
    note = input_guard.redact(data.note).strip()
    if data.action == "resolve" and not note:
        raise ResolutionNoteRequired("Enter a resolution note")
    with transaction(path, write=True) as db:
        current = _view(db, ticket_id)
        if db.execute("SELECT 1 FROM protected_policy_tickets WHERE ticket=? LIMIT 1",(ticket_id,)).fetchone():
            raise RestrictedCase("Restricted case requires authorized human review.")
        from backend.services import accountability
        anchor=None
        if data.action=="reopen":
            anchor=accountability.resolution_anchor(db,ticket_id)
            if accountability.dispute_processed(db,ticket_id,data.resolution_anchor):
                return current  # authenticated retry of the same dispute
            if data.resolution_anchor is not None and data.resolution_anchor!=anchor:
                raise InvalidTransition("Resolution changed. Reload before disputing.")
            if not anchor:
                raise InvalidTransition("No reported resolution to dispute.")
        if data.action in ("resolve","confirm"):
            from backend.services.memory import _policy_snapshot
            current_policy,_ = _policy_snapshot(db,ticket_id)
            if current_policy and current_policy.policy_version!="V1":
                if current_policy.missing_fields:
                    raise InvalidTransition("Required policy details are missing or invalid.")
            from backend.services import evidence
            evidence_gate=evidence.gate(db,ticket_id,current_policy)
            if evidence_gate["required"] and not evidence_gate["approved"]:
                raise InvalidTransition(evidence_gate["message"])
        if data.action=="resolve" and db.execute("SELECT 1 FROM work_orders WHERE ticket=? AND state='assigned'",(ticket_id,)).fetchone():
            raise InvalidTransition("An assigned mock work order exists. Complete or cancel it before manual resolution.")
        if data.action=="confirm":
            last=db.execute("SELECT actor FROM events WHERE ticket=? AND note LIKE 'Awaiting confirmation%' ORDER BY seq DESC LIMIT 1",(ticket_id,)).fetchone()
            if last and last["actor"]=="AI_SYSTEM":
                from backend.services.memory import _policy_snapshot,_eligible
                from backend.services import datasets
                try:
                    ds=datasets.load_datasets(db=db)
                    p,hidden=_policy_snapshot(db,ticket_id)
                    if not _eligible(p,hidden,ds):
                        raise RestrictedCase("Current policy approval required to confirm a mock resolution.")
                except datasets.DatasetError:
                    raise RestrictedCase("Category master unavailable; cannot confirm mock resolution.") from None
        if data.action in ("resolve","confirm") and db.execute("SELECT 1 FROM grievance_tasks WHERE ticket=? AND required=1 AND status!='completed' LIMIT 1",(ticket_id,)).fetchone():
            raise InvalidTransition("Complete all department tasks before this grievance can be resolved or closed.")
        if current["status"] not in allowed:
            raise InvalidTransition("This action is unavailable for the current status")
        if data.action=="resolve":
            accountability.check_case(db,ticket_id)
        state=accountability._state(db,ticket_id)
        at=accountability._iso(accountability._clock(state)) if state and state["demo_clock"] else None
        db.execute("UPDATE tickets SET status=? WHERE id=?", (target, ticket_id))
        db.execute(
            "INSERT INTO events(ticket,actor,note,created) VALUES (?,?,?,COALESCE(?,CURRENT_TIMESTAMP))",
            (ticket_id, actor, f"{target} — {note}" if note else target, at),
        )
        if data.action=="reopen":
            from backend.services import live_policy,datasets
            from backend.services.memory import _policy_snapshot
            prior,_=_policy_snapshot(db,ticket_id)
            if prior and prior.policy_version!=live_policy.active_version(db):
                live_policy._recheck(db,{"id":ticket_id,"locality":current["locality"],"status":target},
                                     datasets.load_datasets(db=db),"Reopened case reassessed under active policy")
            accountability.on_dispute(db,ticket_id,anchor,note)
        return _view(db, ticket_id)

def overview(path: Path):
    """Local officer view: aggregate persisted case statuses, not AI metrics."""
    with transaction(path) as db:
        counts = {s: 0 for s in ("Awaiting review", "Awaiting confirmation", "Closed", "Reopened")}
        for row in db.execute("SELECT status, COUNT(*) AS n FROM tickets GROUP BY status"):
            counts[row["status"]] = row["n"]
        events = db.execute("SELECT COUNT(*) AS n FROM events").fetchone()["n"]
        tickets = [dict(row) for row in db.execute(
            "SELECT id, locality, status FROM tickets ORDER BY rowid DESC"
        )]
        return {"total": sum(counts.values()), "counts": counts, "events": events, "tickets": tickets}

def audit_feed(path: Path):
    """Minimal case-event metadata; raw resolution notes and complaint text omitted."""
    allowed = {"Complaint submitted", "Awaiting confirmation", "Closed", "Reopened", "Mock work order assigned", "Mock escalation recorded", "Field evidence submitted", "Field evidence review recorded", "Citizen reminder recorded", "Citizen reply overdue"}
    with transaction(path) as db:
        result = []
        for row in db.execute(
            "SELECT ticket, actor, note, created FROM events ORDER BY seq DESC LIMIT 100"
        ):
            action = row["note"].split(" — ", 1)[0]
            result.append({"ticket": row["ticket"], "actor": row["actor"],
                           "action": action if action in allowed else "Status event",
                           "created": row["created"]})
        return result

def seed_demo(path: Path):
    """Insert a fixed set of fictional scenarios once; never overwrite user cases."""
    samples = [
        ("JS-DEMO-001", "Demo Ward 04", "Fictional water pipe leaking near the bus stop.", []),
        ("JS-DEMO-002", "Demo Ward 07", "Fictional rubbish collection missed for two days.", []),
        ("JS-DEMO-003", "Demo Ward 02", "Fictional streetlight not working.", [
            ("Officer", "Awaiting confirmation — Demo streetlight repaired")]),
        ("JS-DEMO-004", "Demo Ward 09", "Fictional pothole in the main road.", [
            ("Officer", "Awaiting confirmation — Demo road repaired"), ("Citizen", "Closed")]),
        ("JS-DEMO-005", "Demo Ward 04", "Fictional drainage complaint.", [
            ("Officer", "Awaiting confirmation — Demo inspection completed"),
            ("Citizen", "Reopened — Demo citizen requested follow-up")]),
    ]
    inserted = 0
    with transaction(path, write=True) as db:
        for ticket_id, locality, complaint, history in samples:
            status = history[-1][1].split(" — ", 1)[0] if history else "Awaiting review"
            cursor = db.execute(
                "INSERT OR IGNORE INTO tickets(id,locality,complaint,status) VALUES (?,?,?,?)",
                (ticket_id, locality, complaint, status),
            )
            if cursor.rowcount == 0:
                continue
            inserted += 1
            db.execute("INSERT INTO events(ticket,actor,note) VALUES (?,'Citizen','Complaint submitted')", (ticket_id,))
            db.executemany("INSERT INTO events(ticket,actor,note) VALUES (?,?,?)",
                           [(ticket_id, actor, note) for actor, note in history])
    return {"inserted": inserted}
