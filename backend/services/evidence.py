"""Officer-only evidence review; the resolution gate is reusable by Extension 03."""
from datetime import datetime, timezone
import json
from uuid import uuid4

from backend.agents import evidence_agent as agent
from backend.core import input_guard
from backend.core.database import transaction
from backend.services import datasets, grievances
from backend.services.memory import _policy_snapshot

ACTIVE = ("Awaiting review","Reopened")
HARD_FLAGS = {
    "identical_photo","near_duplicate","possible_crop","previous_exact_reuse",
    "previous_visual_reuse","gps_mismatch","capture_order_conflict",
    "claimed_order_conflict","time_claim_conflict",
}
HISTORICAL_VISUAL_LIMIT = 12
HISTORICAL_CROP_LIMIT = 4

class Conflict(Exception):
    pass

class Forbidden(Exception):
    pass


def now():
    return datetime.now(timezone.utc).isoformat()


def _dump(report):
    return json.dumps(report,ensure_ascii=False,allow_nan=False,separators=(",",":"))


def _cycle(db,ticket_id):
    return db.execute(
        """SELECT COALESCE(MAX(seq),0) FROM events WHERE ticket=?
           AND (note='Complaint submitted' OR note='Reopened' OR note LIKE 'Reopened — %')""",
        (ticket_id,)).fetchone()[0]


def _context(db,ticket_id,*,open_required=False,ds=None):
    ticket=grievances._view(db,ticket_id)
    p,hidden=_policy_snapshot(db,ticket_id)
    if hidden or (p and p.restricted):
        raise Forbidden("Protected case requires a separate authorized human process.")
    if open_required and ticket["status"] not in ACTIVE:
        raise Conflict("Only open cases awaiting action can receive new field evidence.")
    try:
        ds=ds if ds is not None else datasets.load_datasets(db=db)
    except datasets.DatasetError:
        raise Conflict("Current policy is unavailable.") from None
    if not p or not p.category or p.policy_version!=ds.version:
        raise Conflict("A current category assessment is required before field evidence review.")
    current,_=ds.effective(p.category.category_id,p.taluka)
    if current and (current.sensitive or current.identity_hiding):
        raise Forbidden("Protected case requires a separate authorized human process.")
    if current!=p.category:
        raise Conflict("Policy changed. Reassess the case before reviewing evidence.")
    return ticket,p,_cycle(db,ticket_id)


def _latest(db,ticket_id,cycle):
    return db.execute(
        "SELECT id,ticket,policy_run_id,cycle_seq,review_state,created_at,report FROM evidence_submissions WHERE ticket=? AND cycle_seq=? ORDER BY rowid DESC LIMIT 1",
        (ticket_id,cycle)).fetchone()


def gate(db,ticket_id,p):
    """Must be called inside the same transaction as case/work-order completion."""
    cycle=_cycle(db,ticket_id)
    record=_latest(db,ticket_id,cycle)
    required=bool((p and p.evidence_mode=="before_after") or record)
    if not required:
        return {"required":False,"approved":False,"status":"not_required","message":"No paired evidence gate under the current policy."}
    if not record:
        return {"required":True,"approved":False,"status":"missing","message":"Submit paired before/after photos and obtain human evidence approval."}
    if not p or record["policy_run_id"]!=p.run_id:
        return {"required":True,"approved":False,"status":"stale","message":"Evidence approval is stale after a policy or category assessment change. Submit a fresh review."}
    approved=record["review_state"]=="approved" and not json.loads(record["report"])["blocking_flags"]
    message={"pending":"Human evidence review is required before resolution.",
             "needs_more":"Additional or replacement evidence is required.",
             "rejected":"Evidence was not accepted. Submit replacement evidence.",
             "approved":"Human evidence approval recorded. Separate resolution authorization and citizen confirmation remain required."}[record["review_state"]]
    return {"required":True,"approved":approved,"status":record["review_state"],"message":message}


def _is_same_role(row,ticket_id,cycle,new_side,old_side):
    return row["ticket"]==ticket_id and row["cycle_seq"]==cycle and new_side==old_side


def _historical_snapshot(db,ticket_id,cycle,before,after):
    flags=set()
    photos={"before":before,"after":after}
    for side,photo in photos.items():
        rows=db.execute(
            """SELECT ticket,cycle_seq,before_raw_sha,after_raw_sha,before_pixel_sha,after_pixel_sha
               FROM evidence_submissions
               WHERE before_raw_sha=? OR after_raw_sha=? OR before_pixel_sha=? OR after_pixel_sha=?""",
            (photo.raw_sha,photo.raw_sha,photo.pixel_sha,photo.pixel_sha)).fetchall()
        for row in rows:
            for old_side in ("before","after"):
                if _is_same_role(row,ticket_id,cycle,side,old_side):
                    continue
                if row[old_side+"_raw_sha"]==photo.raw_sha or row[old_side+"_pixel_sha"]==photo.pixel_sha:
                    flags.add("previous_exact_reuse")
    revision=db.execute("SELECT COALESCE(MAX(rowid),0) FROM evidence_submissions").fetchone()[0]
    if flags:
        return revision,flags,[]
    # Exact hashes cover all prior records. Visual checks are intentionally bounded.
    rows=db.execute(
        """SELECT ticket,cycle_seq,report,before_preview,after_preview FROM evidence_submissions
           ORDER BY rowid DESC LIMIT ?""",(HISTORICAL_VISUAL_LIMIT,)).fetchall()
    return revision,flags,rows


def _historical_visual_flags(rows,ticket_id,cycle,before,after):
    photos={"before":before,"after":after}
    flags=set()
    for index,row in enumerate(rows):
        dims=json.loads(row["report"])["dimensions"]
        for side,photo in photos.items():
            for old_side in ("before","after"):
                if _is_same_role(row,ticket_id,cycle,side,old_side):
                    continue
                similarity=agent.visual_similarity(photo.preview,row[old_side+"_preview"],
                    (photo.width,photo.height),tuple(dims[old_side]),check_crop=index<HISTORICAL_CROP_LIMIT)
                if similarity in ("near_duplicate","possible_crop"):
                    flags.add("previous_visual_reuse")
                    return flags
    return flags


def _view(db,ticket_id,p,cycle,ticket_status):
    record=_latest(db,ticket_id,cycle)
    status=gate(db,ticket_id,p)
    result={**status,"can_upload":ticket_status in ACTIVE,"latest":None}
    if record:
        report=json.loads(record["report"])
        reviews=[dict(row) for row in db.execute(
            "SELECT decision,note,corroborated,created_at FROM evidence_reviews WHERE evidence_id=? ORDER BY seq",
            (record["id"],))]
        result["latest"]={"evidence_id":record["id"],"created_at":record["created_at"],
                           "review_state":record["review_state"],"stale":record["policy_run_id"]!=p.run_id,
                           "report":report,"reviews":reviews}
    return result


def status(path,ticket_id):
    with transaction(path) as db:
        ticket,p,cycle=_context(db,ticket_id)
        return _view(db,ticket_id,p,cycle,ticket["status"])


def submit(path,ticket_id,data):
    if not data.fictional_only:
        raise agent.EvidenceError("Confirm that the fictional photos contain no private identifiers before upload.")
    with transaction(path) as db:
        ticket,p,cycle=_context(db,ticket_id,open_required=True)
    before=agent.decode_photo(data.before_base64)
    after=agent.decode_photo(data.after_base64)
    claimed_before=agent.manual_time(data.before_captured_at)
    claimed_after=agent.manual_time(data.after_captured_at)
    submitted=None
    stamp=next((event["created"] for event in ticket["events"] if event["note"]=="Complaint submitted"),None)
    if stamp:
        try:
            submitted=datetime.fromisoformat(stamp.replace("Z","+00:00"))
            if submitted.tzinfo is None:
                submitted=submitted.replace(tzinfo=timezone.utc)
        except ValueError:
            pass
    time_status,time_flags=agent.compare_times(before,after,claimed_before,claimed_after,submitted)
    gps_status,label_status,location_flags=agent.compare_locations(before,after,ticket["locality"],data.before_location,data.after_location)
    flags=set(time_flags+location_flags)
    if before.unclear or after.unclear:
        flags.add("unclear_photo")
    if before.raw_sha==after.raw_sha or before.pixel_sha==after.pixel_sha:
        pair_similarity="identical"
        flags.add("identical_photo")
    else:
        pair_similarity=agent.visual_similarity(before.preview,after.preview,(before.width,before.height),(after.width,after.height))
        if pair_similarity in ("near_duplicate","possible_crop"):
            flags.add(pair_similarity)
    with transaction(path) as db:
        db.execute("BEGIN")
        revision,exact_flags,prior_rows=_historical_snapshot(db,ticket_id,cycle,before,after)
    flags.update(exact_flags)
    if not flags & {"identical_photo","near_duplicate","possible_crop","previous_exact_reuse"}:
        flags.update(_historical_visual_flags(prior_rows,ticket_id,cycle,before,after))
    # Do not send a known reused pair/metadata conflict to the external model.
    if flags&HARD_FLAGS:
        vision,vision_status=None,"skipped_suspicious"
    else:
        vision,vision_status=agent.vision_compare(ticket["complaint"],ticket["locality"],before,after,data.vision_consent)
        if not vision:
            flags.add("vision_not_available")
        elif vision["scene_match"]!="consistent" or vision["complaint_match"]!="consistent":
            flags.add("vision_scene_uncertain")
        if vision and vision["visible_change"]!="plausible_improvement":
            flags.add("vision_change_uncertain")
    with transaction(path,write=True) as db:
        fresh,fresh_policy,fresh_cycle=_context(db,ticket_id,open_required=True)
        if fresh_policy.run_id!=p.run_id or fresh_cycle!=cycle:
            raise Conflict("Case or policy changed during evidence analysis. Submit again.")
        if db.execute("SELECT COALESCE(MAX(rowid),0) FROM evidence_submissions").fetchone()[0]!=revision:
            raise Conflict("New evidence was recorded during screening. Retry so photo reuse is checked against the latest records.")
        blocking=sorted(flags&HARD_FLAGS)
        uncertain=sorted(flags-HARD_FLAGS)
        report={
            "recommendation":"replacement_required" if blocking else "needs_corroboration" if uncertain else "plausible",
            "pair_similarity":pair_similarity,
            "dimensions":{"before":[before.width,before.height],"after":[after.width,after.height]},
            "time_status":time_status,"gps_status":gps_status,"location_label_status":label_status,
            "claimed_time_provided":{"before":bool(claimed_before),"after":bool(claimed_after)},
            "vision_status":vision_status,"vision":vision,
            "blocking_flags":blocking,"uncertainty_flags":uncertain,
            "history_exact_scope":"all stored evidence","history_visual_limit":HISTORICAL_VISUAL_LIMIT,
            "history_crop_limit":HISTORICAL_CROP_LIMIT,
        }
        identifier="EVD-"+uuid4().hex
        db.execute(
            """INSERT INTO evidence_submissions(id,ticket,policy_run_id,cycle_seq,review_state,created_at,report,
               before_raw_sha,after_raw_sha,before_pixel_sha,after_pixel_sha,before_preview,after_preview)
               VALUES (?,?,?,?,'pending',?,?,?,?,?,?,?,?)""",
            (identifier,ticket_id,p.run_id,cycle,now(),_dump(report),before.raw_sha,after.raw_sha,
             before.pixel_sha,after.pixel_sha,before.preview,after.preview))
        db.execute("INSERT INTO events(ticket,actor,note) VALUES (?,'Officer','Field evidence submitted — Human review required')",(ticket_id,))
        return _view(db,ticket_id,fresh_policy,cycle,fresh["status"])


def review(path,ticket_id,evidence_id,data):
    if not data.confirm:
        raise Conflict("Explicit human review confirmation is required.")
    screened=input_guard.screen(data.note)
    note=screened.text
    if screened.reasons or len(input_guard.PLACEHOLDER.sub("",note).strip())<10:
        raise Conflict("Provide a substantive review note without instructions or private information.")
    with transaction(path,write=True) as db:
        ticket,p,cycle=_context(db,ticket_id,open_required=True)
        record=_latest(db,ticket_id,cycle)
        if not record or record["id"]!=evidence_id or record["policy_run_id"]!=p.run_id:
            raise Conflict("Only the latest evidence under the current policy can be reviewed.")
        if record["review_state"]!="pending":
            raise Conflict("Evidence already reviewed. Submit new evidence if necessary.")
        report=json.loads(record["report"])
        if data.decision=="approve":
            if report["blocking_flags"]:
                raise Conflict("Possible reuse, crop or conflicting metadata requires replacement evidence before approval. This is not a fraud finding.")
            if report["uncertainty_flags"] and not data.corroborated:
                raise Conflict("Record additional independent corroboration for uncertain evidence before approval, or request more evidence.")
        state={"approve":"approved","request_more":"needs_more","reject":"rejected"}[data.decision]
        db.execute("UPDATE evidence_submissions SET review_state=? WHERE id=?",(state,evidence_id))
        db.execute("INSERT INTO evidence_reviews(evidence_id,decision,note,corroborated,created_at) VALUES (?,?,?,?,?)",
                   (evidence_id,data.decision,note,int(data.corroborated),now()))
        db.execute("INSERT INTO events(ticket,actor,note) VALUES (?,'Officer',?)",
                   (ticket_id,"Field evidence review recorded — "+state.replace("_"," ")))
        return _view(db,ticket_id,p,cycle,ticket["status"])


def image(path,ticket_id,evidence_id,side):
    if side not in ("before","after"):
        raise grievances.MissingTicket("Evidence image not found")
    with transaction(path) as db:
        _,p,cycle=_context(db,ticket_id)
        # The ticket and current policy's protection are checked on every image read.
        record=db.execute("SELECT before_preview,after_preview FROM evidence_submissions WHERE id=? AND ticket=?",
                          (evidence_id,ticket_id)).fetchone()
        if not record:
            raise grievances.MissingTicket("Evidence image not found")
        return record[side+"_preview"]


def overview(path):
    with transaction(path) as db:
        rows=[]
        try:
            ds=datasets.load_datasets(db=db)
        except datasets.DatasetError:
            return {"items":[],"counts":{},"message":"Current policy is unavailable."}
        # Review queue contains only open, currently nonprotected cases; no images/text.
        for row in db.execute("SELECT id FROM tickets WHERE status IN ('Awaiting review','Reopened') ORDER BY rowid DESC").fetchall():
            try:
                ticket,p,cycle=_context(db,row["id"],ds=ds)
            except (Conflict,Forbidden):
                continue
            status=gate(db,row["id"],p)
            if not status["required"] and not _latest(db,row["id"],cycle):
                continue
            record=_latest(db,row["id"],cycle)
            rows.append({"ticket_id":row["id"],"category_id":p.category.category_id,
                         "status":status["status"],"approved":status["approved"],
                         "recommendation":json.loads(record["report"])["recommendation"] if record else None,
                         "created_at":record["created_at"] if record else None})
        return {"items":rows,"counts":{key:sum(r["status"]==key for r in rows)
                for key in ("missing","pending","approved","needs_more","rejected","stale")}}
