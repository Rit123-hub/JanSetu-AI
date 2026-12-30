"""Persistent in-app reminders. Silence can never authorize a transition."""
from datetime import datetime, timezone, timedelta
import os
from uuid import uuid4

from backend.core.database import transaction
from backend.schemas.policy import PolicyDecision
from backend.services import live_policy, notifications as delivery


def _seconds(name,default):
    try:
        return max(1,min(30*86400,int(os.getenv(name,str(default)))))
    except ValueError:
        return default


def settings():
    reminder=_seconds("JANSETU_REPLY_REMINDER_SECONDS",86400)
    urgent=_seconds("JANSETU_URGENT_REPLY_SECONDS",3600)
    attention=_seconds("JANSETU_REPLY_ATTENTION_SECONDS",3*86400)
    return {"reminder_seconds":reminder,"urgent_seconds":min(urgent,reminder),
            "attention_seconds":max(attention,reminder),"max_reminders":2}


def _dt(value):
    try:
        stamp=datetime.fromisoformat(value.replace("Z","+00:00"))
        return stamp.astimezone(timezone.utc) if stamp.tzinfo else stamp.replace(tzinfo=timezone.utc)
    except (AttributeError,ValueError,TypeError):
        return None


def _latest_policy(db,ticket):
    row=db.execute("SELECT payload FROM policy_runs WHERE ticket=? ORDER BY rowid DESC LIMIT 1",(ticket,)).fetchone()
    return PolicyDecision.model_validate_json(row["payload"]) if row else None


def _waiting(db,ticket,status,p,now,protected):
    if protected or status=="Closed":
        return None
    if status=="Awaiting confirmation":
        row=db.execute("""SELECT seq,created FROM events WHERE ticket=?
            AND (note='Awaiting confirmation' OR note LIKE 'Awaiting confirmation — %')
            ORDER BY seq DESC LIMIT 1""",(ticket,)).fetchone()
        if not row:
            return None
        kind="confirmation";anchor=str(row["seq"]);since=_dt(row["created"])
    elif status in ("Awaiting review","Reopened") and p and p.missing_fields and p.policy_version==live_policy.active_version(db):
        row=db.execute("""SELECT seq,created FROM events WHERE ticket=? AND
            (note='Complaint submitted' OR note='Reopened' OR note LIKE 'Reopened — %')
            ORDER BY seq DESC LIMIT 1""",(ticket,)).fetchone()
        cycle_since=_dt(row["created"]) if row else None
        first=p
        for prior in db.execute("SELECT payload FROM policy_runs WHERE ticket=? ORDER BY rowid DESC",(ticket,)):
            previous=PolicyDecision.model_validate_json(prior["payload"])
            if not previous.missing_fields or previous.restricted:break
            stamp=_dt(previous.timestamp)
            if cycle_since and stamp and stamp<cycle_since:break
            first=previous
        kind="missing_details";anchor=f"{row['seq'] if row else 0}:{first.run_id}";since=_dt(first.timestamp)
    else:
        return None
    priority=p.category.default_priority if p and p.category else "UNASSESSED"
    deadline=_dt(p.due_at) if p else None
    urgent=priority in ("HIGH","CRITICAL") or bool(deadline and deadline<=now+timedelta(hours=24))
    since=min(since or now,now)
    return {"ticket_id":ticket,"ticket_status":status,"kind":kind,"anchor":anchor,
            "waiting_since":since.isoformat(),"priority":priority,"urgent":urgent}


def _record(db,episode,ticket,kind,event,now):
    inserted=db.execute("INSERT OR IGNORE INTO citizen_reminders(followup_id,event_type,created_at) VALUES (?,?,?)",
                        (episode,event,now.isoformat())).rowcount
    if not inserted:
        return False
    missing=kind=="missing_details"
    if event=="attention":
        note="Citizen reply overdue — Human attention required; case remains open."
    else:
        note=("Citizen reminder recorded — Please provide the missing required details." if missing else
              "Citizen reminder recorded — Please confirm the result only if resolved, or report that the issue persists.")
    db.execute("INSERT INTO events(ticket,actor,note,created) VALUES (?,'AI_SYSTEM',?,?)",
               (ticket,note,now.strftime("%Y-%m-%d %H:%M:%S")))
    delivery.queue_reminder(db,ticket,episode,event,now)
    return True


def _matching_episode(db,wait):
    return db.execute("""SELECT * FROM citizen_followups WHERE ticket=? AND active=1
        AND kind=? AND anchor=?""",(wait["ticket_id"],wait["kind"],wait["anchor"])).fetchone()


def _notifications(db,episode):
    return {r["event_type"]:r["created_at"] for r in db.execute(
        "SELECT event_type,created_at FROM citizen_reminders WHERE followup_id=?",(episode,))}


def _view(db,wait):
    row=_matching_episode(db,wait)
    notifications=_notifications(db,row["id"]) if row else {}
    return {**wait,"waiting_since":row["waiting_since"] if row else wait["waiting_since"],
            "reminders":sum(k.startswith("reminder_") for k in notifications),
            "last_reminder":max((v for k,v in notifications.items() if k.startswith("reminder_")),default=None),
            "attention_required":"attention" in notifications}


def _current(db,now):
    from backend.services.policy import protected_ids
    protected=protected_ids(db)
    for row in db.execute("SELECT id,status FROM tickets WHERE status!='Closed'").fetchall():
        wait=_waiting(db,row["id"],row["status"],_latest_policy(db,row["id"]),now,row["id"] in protected)
        if wait:
            yield wait


def cycle(path,*,now=None):
    now=now or datetime.now(timezone.utc)
    if now.tzinfo is None:raise ValueError("Timezone required.")
    now=now.astimezone(timezone.utc)
    cfg=settings()
    result={"waiting":0,"reminders_sent":0,"attention_flags":0}
    with transaction(path,write=True) as db:
        current={w["ticket_id"]:w for w in _current(db,now)}
        for row in db.execute("SELECT * FROM citizen_followups WHERE active=1").fetchall():
            wait=current.get(row["ticket"])
            if not wait or (wait["kind"],wait["anchor"])!=(row["kind"],row["anchor"]):
                db.execute("UPDATE citizen_followups SET active=0,ended_at=? WHERE id=?",(now.isoformat(),row["id"]))
        for wait in current.values():
            result["waiting"]+=1
            row=_matching_episode(db,wait)
            if row:
                identifier=row["id"];since=_dt(row["waiting_since"]) or now
            else:
                identifier="FUP-"+uuid4().hex;since=_dt(wait["waiting_since"]) or now
                db.execute("INSERT INTO citizen_followups(id,ticket,kind,anchor,waiting_since,active) VALUES (?,?,?,?,?,1)",
                           (identifier,wait["ticket_id"],wait["kind"],wait["anchor"],since.isoformat()))
            elapsed=(now-since).total_seconds()
            sent=_notifications(db,identifier)
            first_delay=cfg["urgent_seconds"] if wait["urgent"] else cfg["reminder_seconds"]
            next_delay=first_delay
            if "reminder_1" not in sent and elapsed>=first_delay:
                result["reminders_sent"]+=_record(db,identifier,wait["ticket_id"],wait["kind"],"reminder_1",now)
            elif "reminder_1" in sent and "reminder_2" not in sent:
                last=_dt(sent["reminder_1"])
                if last and (now-last).total_seconds()>=next_delay:
                    result["reminders_sent"]+=_record(db,identifier,wait["ticket_id"],wait["kind"],"reminder_2",now)
            attention_delay=cfg["urgent_seconds"] if wait["urgent"] else cfg["attention_seconds"]
            if elapsed>=attention_delay and "attention" not in sent:
                result["attention_flags"]+=_record(db,identifier,wait["ticket_id"],wait["kind"],"attention",now)
    return result


def public_status(db,ticket,status,p,protected):
    wait=_waiting(db,ticket,status,p,datetime.now(timezone.utc),protected)
    if not wait:
        return None
    view=_view(db,wait)
    return {k:view[k] for k in ("kind","waiting_since","reminders","last_reminder","attention_required")}


def overview(path):
    now=datetime.now(timezone.utc)
    with transaction(path) as db:
        rows=[_view(db,wait) for wait in _current(db,now)]
        deliveries=delivery.overview(db)
    rows.sort(key=lambda r:(not r["attention_required"],not r["urgent"],r["waiting_since"]))
    return {"settings":settings(),"notifications":deliveries,"counts":{"waiting":len(rows),"reminded":sum(bool(r["reminders"]) for r in rows),
            "attention":sum(r["attention_required"] for r in rows)},"items":rows}
