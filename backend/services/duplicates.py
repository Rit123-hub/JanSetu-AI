"""Duplicate alerts and officer-confirmed incident associations.

Never merge, delete, route or close an individual grievance. The group is a
separate SQLite entity. Re-check policy and active status on every read/write.
"""
from datetime import datetime, timezone, timedelta
import time
from uuid import uuid4

from backend.agents import duplicate_agent as agent, memory_agent, intake_agent
from backend.core.database import transaction
from backend.core import input_guard
from backend.schemas.duplicate import DuplicateRun, ScanResult, CandidateView, IncidentGroup, GroupAction
from backend.services import datasets, grievances
from backend.services.memory import _policy_snapshot, _eligible

ACTIVE = ("Awaiting review", "Awaiting confirmation", "Reopened")


class Conflict(Exception):
    pass


def now():
    return datetime.now(timezone.utc)


def _case(db, ticket_id, ds, *, active=True):
    row = db.execute("""SELECT t.*,
        (SELECT MIN(created) FROM events WHERE ticket=t.id AND note='Complaint submitted') AS submitted_at
        FROM tickets t WHERE id=?""", (ticket_id,)).fetchone()
    if not row or not row["submitted_at"] or (active and row["status"] not in ACTIVE):
        return None
    p, hidden = _policy_snapshot(db,ticket_id)
    if not _eligible(p,hidden,ds):
        return None
    complaint=input_guard.screen(row["complaint"])
    locality=input_guard.screen(row["locality"])
    if complaint.reasons and not input_guard.usable(complaint.text):
        return None
    return {**dict(row), "complaint":complaint.text, "locality":locality.text, "policy_run_id":p.run_id, "category_id":p.category.category_id,
            "policy_confidence":p.confidence}


def _source_and_candidates(db, ticket_id, ds):
    source = _case(db,ticket_id,ds)
    if not source:
        return None,[]
    rows = db.execute("SELECT id FROM tickets WHERE id!=? AND status IN ('Awaiting review','Awaiting confirmation','Reopened')",(ticket_id,))
    candidates = []
    for row in rows:
        c = _case(db,row["id"],ds)
        if c and c["category_id"] == source["category_id"]:
            candidates.append(c)
    return source,candidates


def _candidate_view(ref,c):
    return CandidateView(**ref.model_dump(), complaint=intake_agent.redact(c["complaint"]),
        broad_locality=intake_agent.redact(c["locality"]), submitted_at=c["submitted_at"],status=c["status"])


def _fresh(run):
    try:
        age=now()-agent.parse_time(run.timestamp)
        return timedelta(0)<=age<=timedelta(minutes=agent.REVIEW_MINUTES)
    except (TypeError,ValueError):
        return False


def _valid_matches(db, run, ds, *, current=True):
    """Only return still-eligible source/candidate refs. No protected associations."""
    if run.status!="matches" or run.dataset_fingerprint!=memory_agent.fingerprint(ds):
        return []
    if current and not _fresh(run):
        return []
    source=_case(db,run.ticket_id,ds,active=current)
    if not source or (current and source["policy_run_id"]!=run.policy_run_id):
        return []
    views=[]
    for ref in run.candidates:
        c=_case(db,ref.ticket_id,ds,active=current)
        if not c or c["category_id"]!=source["category_id"]:
            continue
        if current and c["policy_run_id"]!=ref.policy_run_id:
            continue
        if _same_group(db,source["id"],c["id"]):
            if current:
                continue
        views.append(_candidate_view(ref,c))
    return views


def _membership(db,ticket_id):
    r=db.execute("SELECT group_id FROM incident_members WHERE ticket=?",(ticket_id,)).fetchone()
    return r["group_id"] if r else None


def _same_group(db,a,b):
    g=_membership(db,a)
    return bool(g and g==_membership(db,b))


def scan(path,ticket_id):
    started=time.monotonic()
    grievances.get(path,ticket_id)  # 404 if it does not exist
    ds=None
    source=None
    refs=[]
    prefiltered, compared=0,0
    state,decision="blocked","A routine, active, policy-approved ticket is required."
    stamp=None
    try:
        ds=datasets.load_datasets(path=path)
        stamp=memory_agent.fingerprint(ds)
        with transaction(path) as db:
            source, candidates=_source_and_candidates(db,ticket_id,ds)
            if source:
                candidates=[c for c in candidates if not _same_group(db,ticket_id,c["id"])]
        if source:
            shortlist=agent.prefilter(source,candidates)
            prefiltered=len(shortlist)
            compared=min(prefiltered,agent.MAX_COMPARE)
            refs=agent.score(source,shortlist)
            state="matches" if refs else "no_match"
            decision=("Possible duplicate incidents found; officer confirmation required." if refs else
                      "No eligible active case met the category, locality, submission-window and similarity rules.")
            if prefiltered>agent.MAX_COMPARE:
                decision+=" Comparison capped at the closest 100 locality/time candidates."
    except (datasets.DatasetError,memory_agent.MemoryUnavailable) as exc:
        state,decision="error",str(exc)
    # Do not hold the database write lock during model inference.
    # Recheck both ends and the category master before persisting suggestions.
    with transaction(path,write=True) as db:
        if state in ("matches","no_match"):
            try:
                fresh=datasets.load_datasets(db=db)
                current=_case(db,ticket_id,fresh)
                if (not current or current["policy_run_id"]!=source["policy_run_id"]
                    or memory_agent.fingerprint(fresh)!=stamp):
                    state,decision,refs="blocked","Policy or dataset changed. Rescan after review.",[]
                else:
                    checked=[]
                    for ref in refs:
                        other=_case(db,ref["ticket_id"],fresh)
                        if (other and other["policy_run_id"]==ref["policy_run_id"] and
                            other["category_id"]==current["category_id"] and
                            not _same_group(db,ticket_id,other["id"])):
                            checked.append(ref)
                    if refs and not checked:
                        state,decision="blocked","Candidate eligibility changed; rescan."
                    refs=checked
            except datasets.DatasetError:
                state,decision,refs="blocked","Category master unavailable. Rescan after review.",[]
        run=DuplicateRun(run_id="DUP-"+uuid4().hex,ticket_id=ticket_id,timestamp=now().isoformat(),
            model=agent.MODEL,policy_run_id=source["policy_run_id"] if source else None,
            policy_confidence=source["policy_confidence"] if source else None,dataset_fingerprint=stamp,
            status=state,criteria={"same_policy_category":True,"window_days":agent.WINDOW_DAYS,
                "semantic_min":agent.SEMANTIC_MIN,"locality_min":agent.LOCALITY_MIN,
                "combined_min":agent.COMBINED_MIN,"weights":agent.WEIGHTS,"review_minutes":agent.REVIEW_MINUTES},
            compared=compared,prefiltered=prefiltered,candidates=refs,
            decision=decision,latency_ms=int((time.monotonic()-started)*1000))
        db.execute("INSERT INTO duplicate_runs(id,ticket,payload) VALUES (?,?,?)",(run.run_id,ticket_id,run.model_dump_json()))
        views=[]
        if state=="matches":
            views=_valid_matches(db,run,fresh)
    return ScanResult(run=run,candidates=views)


def _group_view(db,gid,ds):
    r=db.execute("SELECT * FROM incident_groups WHERE id=? AND state='active'",(gid,)).fetchone()
    if not r:
        return None
    rows=db.execute("SELECT ticket FROM incident_members WHERE group_id=? ORDER BY rowid",(gid,)).fetchall()
    cases=[_case(db,row["ticket"],ds,active=False) for row in rows]
    # Withhold the entire association if any member has become protected,
    # policy-ineligible or reclassified outside the group's category.
    if len(cases)<2 or any(not c or c["category_id"]!=r["category_id"] for c in cases):
        return None
    return IncidentGroup(group_id=gid,representative_id=r["representative"],category_id=r["category_id"],
        created_at=r["created"],review_required=any(c["status"] not in ACTIVE for c in cases),
        members=[{"ticket_id":c["id"],"status":c["status"],"locality":intake_agent.redact(c["locality"]),
                  "submitted_at":c["submitted_at"]} for c in cases])


def _audit_action(db,gid,action,ids,run_id=None):
    event=GroupAction(event_id="GRPEVT-"+uuid4().hex,group_id=gid,action=action,
                     timestamp=now().isoformat(),source_run_id=run_id,involved_ids=ids)
    db.execute("INSERT INTO incident_events(id,group_id,payload) VALUES (?,?,?)",(event.event_id,gid,event.model_dump_json()))
    return event


def confirm(path,ticket_id,data):
    if not data.confirm:
        raise Conflict("Explicit officer confirmation is required.")
    if data.candidate_id==ticket_id:
        raise Conflict("A ticket cannot be grouped with itself.")
    with transaction(path,write=True) as db:
        ds=datasets.load_datasets(db=db)
        record=db.execute("SELECT payload FROM duplicate_runs WHERE id=? AND ticket=?",(data.run_id,ticket_id)).fetchone()
        if not record:
            raise Conflict("Unknown scan for this ticket. Scan again.")
        run=DuplicateRun.model_validate_json(record["payload"])
        valid=_valid_matches(db,run,ds)
        if not any(c.ticket_id==data.candidate_id for c in valid):
            raise Conflict("Candidate is not in a current eligible scan. Rescan before grouping.")
        source=_case(db,ticket_id,ds)
        candidate=_case(db,data.candidate_id,ds)
        ga,gb=_membership(db,ticket_id),_membership(db,data.candidate_id)
        if ga and gb:
            raise Conflict("Both tickets are already grouped; groups are not automatically merged.")
        if ga or gb:
            gid=ga or gb
            group=_group_view(db,gid,ds)
            if not group or group.review_required:
                raise Conflict("This incident group requires review before adding a member.")
            if group.representative_id not in (ticket_id,data.candidate_id):
                raise Conflict("Compare the new ticket directly with the incident's representative to add it.")
            added=data.candidate_id if ga else ticket_id
            db.execute("INSERT INTO incident_members(group_id,ticket) VALUES (?,?)",(gid,added))
            _audit_action(db,gid,"member_added",[ticket_id,data.candidate_id],run.run_id)
        else:
            gid="INC-"+uuid4().hex
            representative=min((source,candidate),key=lambda c:(agent.parse_time(c["submitted_at"]),c["id"]))["id"]
            db.execute("INSERT INTO incident_groups(id,representative,category_id,created,state) VALUES (?,?,?,?,'active')",
                       (gid,representative,source["category_id"],now().isoformat()))
            db.executemany("INSERT INTO incident_members(group_id,ticket) VALUES (?,?)",
                           [(gid,representative),(gid,data.candidate_id if representative==ticket_id else ticket_id)])
            _audit_action(db,gid,"created",[ticket_id,data.candidate_id],run.run_id)
        result=_group_view(db,gid,ds)
        if not result:
            raise Conflict("Group became unavailable. Rescan.")
        return result


def dissolve(path,gid,confirmed):
    if not confirmed:
        raise Conflict("Explicit officer confirmation is required.")
    with transaction(path,write=True) as db:
        ds=datasets.load_datasets(db=db)
        group=_group_view(db,gid,ds)
        if not group:
            raise Conflict("Incident does not exist or requires restricted review.")
        ids=[m.ticket_id for m in group.members]
        db.execute("UPDATE incident_groups SET state='dissolved' WHERE id=?",(gid,))
        db.execute("DELETE FROM incident_members WHERE group_id=?",(gid,))
        return _audit_action(db,gid,"dissolved",ids)


def list_groups(path):
    try:
        ds=datasets.load_datasets(path=path)
    except datasets.DatasetError:
        return {"groups":[],"withheld":None,"message":"Category master unavailable; associations withheld."}
    with transaction(path) as db:
        ids=[r[0] for r in db.execute("SELECT id FROM incident_groups WHERE state='active' ORDER BY rowid DESC")]
        visible=[g for gid in ids if (g:=_group_view(db,gid,ds))]
    return {"groups":visible,"withheld":len(ids)-len(visible),"message":"Confirmed incident associations. Individual tickets remain independent."}


def alerts(path):
    try:
        ds=datasets.load_datasets(path=path)
    except datasets.DatasetError:
        return []
    with transaction(path) as db:
        records=db.execute("""SELECT payload FROM duplicate_runs r WHERE rowid=(
            SELECT MAX(rowid) FROM duplicate_runs WHERE ticket=r.ticket) ORDER BY rowid DESC LIMIT 100""").fetchall()
        result=[]
        for row in records:
            run=DuplicateRun.model_validate_json(row["payload"])
            views=_valid_matches(db,run,ds)
            if views:
                safe=run.model_copy(update={"candidates":[c for c in run.candidates if any(v.ticket_id==c.ticket_id for v in views)]})
                result.append(ScanResult(run=safe,candidates=views))
        return result


def audit(path):
    try:
        ds=datasets.load_datasets(path=path)
    except datasets.DatasetError:
        ds=None
    with transaction(path) as db:
        records=db.execute("SELECT payload FROM duplicate_runs ORDER BY rowid DESC LIMIT 100").fetchall()
        runs=[]
        for row in records:
            run=DuplicateRun.model_validate_json(row["payload"])
            # Historical audit keeps metadata, but only visible and eligible
            # associations are returned. No raw complaint/locality in logs.
            ids={v.ticket_id for v in _valid_matches(db,run,ds,current=False)} if ds else set()
            runs.append(run.model_copy(update={"candidates":[r for r in run.candidates if r.ticket_id in ids]}))
        events=[]
        for row in db.execute("SELECT payload FROM incident_events ORDER BY rowid DESC LIMIT 100"):
            event=GroupAction.model_validate_json(row["payload"])
            safe=bool(ds and all(_case(db,i,ds,active=False) for i in event.involved_ids))
            # If any current group member is restricted, hide relationships from
            # older events too, not just from the active incident listing.
            state=db.execute("SELECT state FROM incident_groups WHERE id=?",(event.group_id,)).fetchone()
            if state and state["state"]=="active" and (not ds or not _group_view(db,event.group_id,ds)):
                safe=False
            events.append(event if safe else event.model_copy(update={"involved_ids":[],"source_run_id":None}))
    return {"runs":runs,"group_events":events}


def status(path):
    # Safe aggregate counts; detailed alerts/groups use their own policy gates.
    with transaction(path) as db:
        runs=db.execute("SELECT COUNT(*) FROM duplicate_runs").fetchone()[0]
    return {"runs":runs,"model":agent.MODEL,"window_days":agent.WINDOW_DAYS,
            "semantic_min":agent.SEMANTIC_MIN,"locality_min":agent.LOCALITY_MIN,
            "combined_min":agent.COMBINED_MIN,"weights":agent.WEIGHTS,
            "top_k":agent.TOP_K,"review_minutes":agent.REVIEW_MINUTES}
