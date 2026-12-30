"""Extension 07 — durable local responsibility and SLA escalation.

Case-level supervision is separate from task hand-offs and mock work orders.
No actual external owner is contacted. All triggers and in-app notifications
are recorded atomically under the same grievance ID.
"""
from datetime import datetime, timedelta, timezone
from uuid import uuid4

from backend.core.database import transaction
from backend.core import input_guard, security
from backend.services.memory import _policy_snapshot

ACTIVE = ("Awaiting review", "Reopened")
LEVELS = ("Duty officer", "Supervisor", "Senior officer")
DEFAULT_DEPT = "Grievance coordination cell"
HUMAN_QUEUE = "Human intervention queue (demo)"


class Conflict(Exception):
    pass


def now():
    return datetime.now(timezone.utc)


def _dt(value):
    if not value:
        return None
    try:
        stamp = datetime.fromisoformat(value.replace("Z", "+00:00"))
        return stamp.astimezone(timezone.utc) if stamp.tzinfo else stamp.replace(tzinfo=timezone.utc)
    except (TypeError, ValueError, AttributeError):
        return None


def _iso(value):
    return value.astimezone(timezone.utc).isoformat()


def _state(db, ticket):
    row = db.execute("SELECT * FROM case_escalation_state WHERE ticket=?", (ticket,)).fetchone()
    return dict(row) if row else None


def _owner(level, dept, duty):
    return duty if level == 0 else f"{dept} — {LEVELS[level]} (demo)"


def _clock(state, at=None):
    return _dt(state["demo_clock"]) or at or now()


def _submitted(db, ticket):
    row = db.execute("SELECT MIN(created) FROM events WHERE ticket=? AND note='Complaint submitted'", (ticket,)).fetchone()
    return _dt(row[0])


def _policy_fields(db, ticket, p):
    from backend.agents.policy_agent import threshold
    submitted = _submitted(db, ticket)
    if not submitted:
        return None
    # A recognized policy category can have missing detail or require human
    # resolution; it still has an SLA. An uncertain classification cannot
    # supply a service deadline. Protected cases are never routed here.
    rule = p.category if (p and p.category and not p.restricted
                         and p.confidence is not None and p.confidence >= threshold()) else None
    if rule and (rule.sensitive or rule.identity_hiding):
        rule = None
    dept = rule.responsible_department if rule else DEFAULT_DEPT
    duty = f"{dept} — {rule.default_assignee or 'Duty officer'} (demo)" if rule else f"{dept} — Duty officer (demo)"
    original = _dt(p.due_at) if rule else None
    due = original or (submitted + timedelta(days=rule.sla_days) if rule else None)
    windows = p.escalation_hours if p else (24, 12)
    return dict(submitted_at=_iso(submitted), policy_due_at=_iso(due) if due else None,
                policy_version=p.policy_version if p else "Unclassified",
                department=dept, duty_owner=duty,
                supervisor_hours=max(1, windows[0]), senior_hours=max(1, windows[1]))


def _event(db, ticket, key, kind, when, reason, old, new, *, notify=None):
    result = db.execute("""INSERT OR IGNORE INTO case_escalation_events
        (ticket,trigger_key,kind,created_at,reason,from_level,to_level,from_owner,to_owner,
         previous_due_at,next_due_at,policy_version,notify_owner)
        VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)""",
        (ticket,key,kind,_iso(when),input_guard.redact(reason),old["level"] if old else None,
         new["level"],old["owner"] if old else None,new["owner"],old["due_at"] if old else None,
         new["due_at"],new["policy_version"],notify))
    return bool(result.rowcount)


def _save(db, state):
    keys = tuple(k for k in state if k != "ticket")
    db.execute("UPDATE case_escalation_state SET "+",".join(f"{k}=?" for k in keys)+" WHERE ticket=?",
               (*[state[k] for k in keys],state["ticket"]))


def _insert(db, ticket, fields, *, at, demo_clock=None):
    state = {"ticket":ticket, **fields, "original_due_at":fields["policy_due_at"],
             "level":0,"owner":fields["duty_owner"],"due_at":fields["policy_due_at"],
             "deadline_revision":0,"human_attention":0,"demo_clock":demo_clock}
    db.execute("INSERT INTO case_escalation_state("+",".join(state)+") VALUES ("+
               ",".join("?" for _ in state)+")",tuple(state.values()))
    _event(db,ticket,"initial","assigned",at,
           "Original service deadline recorded from the original submission." if state["due_at"]
           else "No validated service deadline; human classification required.",None,state)
    return state


def sync_policy(db, ticket, p=None, *, at=None, allow_closed=False):
    """Persist the baseline and meaningful live policy changes; never reset tier SLA."""
    current = db.execute("SELECT status FROM tickets WHERE id=?", (ticket,)).fetchone()
    if not current:
        return None
    old = _state(db,ticket)
    if old and old["demo_clock"]:
        return old
    if current["status"] == "Closed" and not allow_closed:
        return old
    if p is None:
        p, hidden = _policy_snapshot(db,ticket)
    else:
        hidden = bool(db.execute("SELECT 1 FROM policy_runs WHERE ticket=? AND restricted=1 LIMIT 1",(ticket,)).fetchone())
    if hidden or (p and p.restricted):
        return None
    fields = _policy_fields(db,ticket,p)
    if fields is None:
        return old
    at = at or now()
    if old is None:
        return _insert(db,ticket,fields,at=at)
    if all(old[k]==v for k,v in fields.items()):
        return old
    new = {**old,**fields}
    if not old["original_due_at"]:
        new["original_due_at"] = fields["policy_due_at"]
    # At duty tier Extension 01 recalculates the deadline from submission.
    # At elevated tiers already-issued deadlines remain immutable.
    if old["level"] == 0:
        new["due_at"] = fields["policy_due_at"]
        new["owner"] = fields["duty_owner"]
        if new["due_at"] != old["due_at"]:
            new["deadline_revision"] += 1
    policy_seq = db.execute("SELECT MAX(rowid) FROM policy_runs WHERE ticket=?",(ticket,)).fetchone()[0]
    _event(db,ticket,f"policy:{policy_seq}","policy_updated",at,
           f"Live policy changed from {old['policy_version']} to {new['policy_version']}; "
           f"policy service deadline {old['policy_due_at']} → {new['policy_due_at']}; "
           "original submission and earlier deadline history retained.",old,new)
    _save(db,new)
    return new


def resolution_anchor(db, ticket):
    return db.execute("""SELECT MAX(seq) FROM events WHERE ticket=?
        AND (note='Awaiting confirmation' OR note LIKE 'Awaiting confirmation — %')""",(ticket,)).fetchone()[0]


def dispute_processed(db, ticket, anchor):
    return bool(anchor and db.execute("SELECT 1 FROM case_escalation_events WHERE ticket=? AND trigger_key=?",
                                      (ticket,f"dispute:{anchor}")).fetchone())


def _escalate(db, state, trigger, kind, reason, at):
    ticket=state["ticket"]
    if db.execute("SELECT 1 FROM case_escalation_events WHERE ticket=? AND trigger_key=?",(ticket,trigger)).fetchone():
        return False
    new=dict(state)
    if state["level"] < 2:
        new["level"] += 1
        new["owner"] = _owner(new["level"],state["department"],state["duty_owner"])
        hours=state["supervisor_hours"] if new["level"]==1 else state["senior_hours"]
        new["due_at"]=_iso(at+timedelta(hours=hours))
        new["deadline_revision"] += 1
        notify=new["owner"]
    else:
        new["human_attention"]=1
        notify=HUMAN_QUEUE
    if not _event(db,ticket,trigger,kind if state["level"]<2 else "human_intervention",
                  at,reason,state,new,notify=notify):
        return False
    _save(db,new)
    return True


def on_dispute(db, ticket, anchor, note):
    # Called inside the citizen status transition. The original resolution
    # event sequence is the stable idempotency key for that resolution.
    state=sync_policy(db,ticket,allow_closed=True)
    if state is None:
        return False
    at=_clock(state)
    return _escalate(db,state,f"dispute:{anchor}","citizen_dispute",
                     "Citizen disputed the reported resolution. "+(note or "Issue still unresolved."),
                     at)


def check_case(db, ticket, *, at=None, hidden=None):
    row=db.execute("SELECT status FROM tickets WHERE id=?",(ticket,)).fetchone()
    if not row or row["status"] not in ACTIVE:
        return False
    if hidden is None:
        from backend.services import policy
        hidden=policy.protected_ids(db)
    if ticket in hidden:
        return False
    state=sync_policy(db,ticket,at=at)
    if not state:
        return False
    clock=_clock(state,at)
    deadline=_dt(state["due_at"])
    if deadline is None or clock<=deadline:
        return False
    return _escalate(db,state,f"deadline:{state['deadline_revision']}","deadline_missed",
                     f"{LEVELS[state['level']]} missed the service deadline {state['due_at']}.",clock)


def cycle(path, *, at=None):
    from backend.services import policy
    with transaction(path,write=True) as db:
        hidden=policy.protected_ids(db)
        ids=[r["id"] for r in db.execute("SELECT id FROM tickets WHERE status IN ('Awaiting review','Reopened')")]
        count=sum(check_case(db,tid,at=at,hidden=hidden) for tid in ids)
        return {"processed":count}


def public_status(db,ticket,status):
    state=_state(db,ticket)
    if not state:
        return None
    return {k:state[k] for k in ("submitted_at","original_due_at","policy_due_at","owner","due_at")} | {
        "level":LEVELS[state["level"]],"human_attention":bool(state["human_attention"]),
        "clock":state["demo_clock"],"simulated_clock":bool(state["demo_clock"]),
        "paused":status not in ACTIVE}


def _detail(db,ticket):
    from backend.services import grievances, policy
    if ticket in policy.protected_ids(db):
        raise grievances.RestrictedCase("Protected case requires authorized human review.")
    case=grievances._view(db,ticket)
    summary=public_status(db,ticket,case["status"])
    rows=[dict(r) for r in db.execute("SELECT * FROM case_escalation_events WHERE ticket=? ORDER BY seq",(ticket,))]
    photos=[dict(r) for r in db.execute("""SELECT id,created_at,review_state,cycle_seq
             FROM evidence_submissions WHERE ticket=? ORDER BY rowid""",(ticket,))]
    return {"ticket_id":ticket,"status":case["status"],"responsibility":summary,
            "deadline_revision":(_state(db,ticket) or {}).get("deadline_revision"),
            "timeline":rows,"case_history":[{**e,"note":input_guard.redact(e["note"])} for e in case["events"]],
            "evidence":photos}


def detail(path,ticket):
    with transaction(path) as db:
        return _detail(db,ticket)


def overview(path):
    from backend.services import policy
    with transaction(path) as db:
        hidden=policy.protected_ids(db)
        items=[]
        for row in db.execute("""SELECT t.id,t.status,s.* FROM tickets t LEFT JOIN case_escalation_state s
                                  ON t.id=s.ticket ORDER BY t.rowid DESC"""):
            if row["id"] in hidden:
                continue
            summary=public_status(db,row["id"],row["status"])
            if summary:
                items.append({"ticket_id":row["id"],"status":row["status"],**summary})
        notices=[dict(r) for r in db.execute("""SELECT e.seq,e.ticket,e.notify_owner,e.kind,e.created_at,
                 e.next_due_at,e.acknowledged_at FROM case_escalation_events e
                 WHERE e.notify_owner IS NOT NULL ORDER BY e.seq DESC""") if r["ticket"] not in hidden]
        return {"items":items,"notifications":notices,"unread":sum(n["acknowledged_at"] is None for n in notices)}


def acknowledge(path,seq):
    from backend.services import policy
    with transaction(path,write=True) as db:
        row=db.execute("SELECT ticket FROM case_escalation_events WHERE seq=? AND notify_owner IS NOT NULL",(seq,)).fetchone()
        if not row or row["ticket"] in policy.protected_ids(db):
            raise Conflict("Notification unavailable.")
        db.execute("UPDATE case_escalation_events SET acknowledged_at=COALESCE(acknowledged_at,?) WHERE seq=?",
                   (_iso(now()),seq))
    return overview(path)


def demo(path):
    """One NEW fictional case, with a private citizen capability and isolated clock."""
    clock=now().replace(microsecond=0)
    submitted=clock-timedelta(hours=2)
    tid="JS-"+uuid4().hex
    with transaction(path,write=True) as db:
        db.execute("INSERT INTO tickets(id,locality,complaint,status) VALUES (?,?,?,'Awaiting confirmation')",
                   (tid,"Demo Escalation Ward","Fictional streetlight repair was reported complete."))
        db.executemany("INSERT INTO events(ticket,actor,note,created) VALUES (?,?,?,?)",
                       [(tid,"Citizen","Complaint submitted",_iso(submitted)),
                        (tid,"Officer","Awaiting confirmation — Fictional repair reported; citizen verification required",_iso(clock))])
        fields=dict(submitted_at=_iso(submitted),policy_due_at=_iso(submitted+timedelta(days=1)),
                    policy_version="Demo schedule",department="Electricity Distribution Department",
                    duty_owner="Electricity Distribution Department — Duty officer (demo)",supervisor_hours=24,senior_hours=12)
        _insert(db,tid,fields,at=submitted,demo_clock=_iso(clock))
        token=security.issue_citizen_token(db,tid)
        return {"ticket_id":tid,"verification_code":token,**_detail(db,tid)}


def advance_demo(path,ticket,expected_revision):
    """Advance just this explicitly fictional case beyond its current deadline.
    A stale click/retry cannot advance the next tier.
    """
    from backend.services import policy
    with transaction(path,write=True) as db:
        state=_state(db,ticket)
        row=db.execute("SELECT status FROM tickets WHERE id=?",(ticket,)).fetchone()
        if not state or not state["demo_clock"] or ticket in policy.protected_ids(db):
            raise Conflict("Simulated clock is only available for the dedicated fictional demo case.")
        if not row or row["status"] not in ACTIVE:
            raise Conflict("Dispute the resolution first. The SLA monitor pauses while awaiting citizen confirmation.")
        if state["deadline_revision"] != expected_revision:
            raise Conflict("The deadline changed. Refresh before another simulated clock advance.")
        if db.execute("SELECT 1 FROM case_escalation_events WHERE ticket=? AND trigger_key=?",
                      (ticket,f"deadline:{expected_revision}")).fetchone():
            return _detail(db,ticket)
        clock=max(_clock(state),_dt(state["due_at"])+timedelta(seconds=1))
        state["demo_clock"]=_iso(clock)
        _save(db,state)
        check_case(db,ticket,at=clock)
        return _detail(db,ticket)
