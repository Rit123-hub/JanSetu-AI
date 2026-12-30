"""Validated versioned policy snapshots; transactional activation, local only."""
import csv
import hashlib
import json
import math
import sqlite3
import re
from datetime import datetime, timezone, timedelta
from pathlib import Path
from uuid import uuid4

from backend.core.database import transaction
from backend.core import input_guard
from backend.services import security_audit
from backend.schemas.policy import CategoryRule, PolicyDecision
from backend.services import datasets

ROOT = Path(__file__).resolve().parents[2] / "data" / "policy_updates"
VERSIONS = ("V1", "V2", "V3", "V4")
TALUKAS = ("Ardhapur","Bhokar","Biloli","Degloor","Dharmabad","Hadgaon","Himayatnagar","Kandhar","Kinwat","Loha","Mahur","Mudkhed","Mukhed","Naigaon","Nanded","Umri")
INVALID = ("duplicate_id","unknown_department","unknown_field","unsafe_closure")

class UpdateError(Exception):
    pass

class SwitchConflict(UpdateError):
    pass

def now():
    return datetime.now(timezone.utc).isoformat()

def _json(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)

def _rows(path, required):
    try:
        with path.open(encoding="utf-8-sig", newline="") as f:
            reader = csv.DictReader(f)
            if not reader.fieldnames or len(reader.fieldnames) != len(set(reader.fieldnames)) or not set(required).issubset(reader.fieldnames):
                raise UpdateError(f"{path.name}: missing or duplicate header")
            result = []
            for n, row in enumerate(reader, 2):
                if None in row or any(v is None for v in row.values()):
                    raise UpdateError(f"{path.name} row {n}: malformed columns")
                result.append((n, {k:v.strip() for k,v in row.items()}))
            if not result:
                raise UpdateError(f"{path.name}: no records")
            return result
    except (OSError, UnicodeError, csv.Error):
        raise UpdateError(f"{path.name}: unreadable CSV") from None

def _positive(value):
    if not re.fullmatch(r"[0-9]+", value) or not 0 < int(value) <= 36500:
        raise ValueError("expected a positive integer")
    return int(value)

def validate(version, invalid=None):
    if version not in VERSIONS[1:] or invalid is not None and (version != "V3" or invalid not in INVALID):
        raise UpdateError("Unsupported policy update")
    folder = ROOT / version
    master_file = ROOT / "invalid_V3" / (invalid + ".csv") if invalid else folder / datasets.CATEGORIES
    department_cols = "department_id department_name service_scope jurisdiction_type jurisdiction_mapping contact_email_demo contact_channel mock_webhook_id is_real_contact notes".split()
    departments = {}
    for n, row in _rows(folder / datasets.DEPARTMENTS, department_cols):
        try:
            key = row["department_id"]
            if not key or key in departments: raise ValueError("duplicate or empty department ID")
            if not row["department_name"] or not row["mock_webhook_id"].startswith("MOCK-WEBHOOK-") or datasets.field_bool(row["is_real_contact"]):
                raise ValueError("department must have a name and mock-only channel")
            departments[key] = row
        except (ValueError, datasets.DatasetError) as exc:
            raise UpdateError(f"department_directory.csv row {n}: {exc}") from None

    fields = {}
    for n, row in _rows(folder / "fields.csv", ("field_id","prompt","type","constraint")):
        try:
            key, kind, constraint = row["field_id"], row["type"], row["constraint"]
            if not re.fullmatch(r"[a-z][a-z0-9_]{0,63}", key) or key in fields or key == "taluka":
                raise ValueError("duplicate or invalid field ID")
            if not row["prompt"] or kind not in ("text","integer","boolean","enum"):
                raise ValueError("invalid prompt or field type")
            if kind == "integer":
                if not re.fullmatch(r"-?[0-9]+\.\.-?[0-9]+", constraint):
                    raise ValueError("invalid integer range")
                low, high = map(int,constraint.split(".."))
                if low > high: raise ValueError("reversed integer range")
            elif kind == "enum":
                options = constraint.split("|")
                if any(not x for x in options) or len(options) != len(set(options)):
                    raise ValueError("invalid enum choices")
            elif constraint:
                raise ValueError("unexpected field constraint")
            fields[key] = row
        except ValueError as exc:
            raise UpdateError(f"fields.csv row {n}: {exc}") from None

    categories, extensions = {}, {}
    required = [*CategoryRule.model_fields, "required_fields"]
    if version in ("V3","V4"): required.append("evidence_mode")
    if version == "V4": required.append("escalation_hours")
    for n, row in _rows(master_file, required):
        try:
            key = row["category_id"]
            if not key or key in categories: raise ValueError("duplicate or empty category ID")
            if row["responsible_department_id"] not in departments: raise ValueError("unknown department ID")
            if departments[row["responsible_department_id"]]["department_name"] != row["responsible_department"]:
                raise ValueError("department name does not match directory")
            rule = CategoryRule.model_validate({**{k:row[k] for k in CategoryRule.model_fields},
                "sla_days":_positive(row["sla_days"]),
                **{k:datasets.field_bool(row[k]) for k in ("sensitive","identity_hiding","auto_resolution_allowed")}})
            if not all((rule.category,rule.subcategory,rule.default_assignee)): raise ValueError("incomplete category")
            if (rule.sensitive or rule.identity_hiding) and rule.auto_resolution_allowed:
                raise ValueError("protected category cannot allow automated closure")
            requested = row["required_fields"].split("|") if row["required_fields"] else []
            if len(requested) != len(set(requested)) or any(k not in fields for k in requested):
                raise ValueError("unknown or duplicate required field")
            evidence = row.get("evidence_mode","original")
            if evidence not in (("original",) if version == "V2" else ("before_after","officer_note")):
                raise ValueError("invalid evidence mode")
            windows = row.get("escalation_hours","24|12").split("|")
            if len(windows) != 2: raise ValueError("invalid escalation windows")
            categories[key] = rule.model_dump(mode="json")
            extensions[key] = {"required_fields":requested,"evidence_mode":evidence,"escalation_hours":[_positive(x) for x in windows]}
        except (ValueError, datasets.DatasetError) as exc:
            msg = str(exc).splitlines()[0] if not hasattr(exc,"errors") else "invalid category fields"
            raise UpdateError(f"{master_file.name} row {n}: {msg}") from None

    local, seen = [], set()
    for n, row in _rows(folder/"local_rules.csv",("category_id","taluka","department_id","sla_days","require_review")):
        try:
            key = (row["category_id"], row["taluka"])
            if key in seen: raise ValueError("duplicate category/taluka")
            if key[0] not in categories or key[1] not in TALUKAS or row["department_id"] not in departments:
                raise ValueError("unknown category, taluka or department")
            seen.add(key)
            local.append({**row,"sla_days":_positive(row["sla_days"]),"require_review":datasets.field_bool(row["require_review"])})
        except (ValueError, datasets.DatasetError) as exc:
            raise UpdateError(f"local_rules.csv row {n}: {exc}") from None
    base = datasets._load_base()
    if not set(base.categories).issubset(categories) or not set(base.departments).issubset(departments):
        raise UpdateError("Snapshot must retain original category and department IDs")
    snapshot = {"version":version,"categories":categories,"departments":departments,"fields":fields,"local_rules":local,"extensions":extensions}
    return snapshot

def dataset_from(snapshot, base):
    return datasets.Dataset(
        {k:CategoryRule.model_validate(v) for k,v in snapshot["categories"].items()},
        snapshot["departments"], base.history, snapshot["version"], snapshot["fields"],
        {(r["category_id"],r["taluka"]):r for r in snapshot["local_rules"]}, snapshot["extensions"]
    )

def active_version(db):
    row = db.execute("SELECT version FROM policy_active_state WHERE singleton=1").fetchone()
    if not row:
        raise datasets.DatasetError("Active policy state unavailable; initialize the database.")
    return row["version"]

def active_revision(db):
    row=db.execute("SELECT revision FROM policy_active_state WHERE singleton=1").fetchone()
    if not row:
        raise datasets.DatasetError("Active policy state unavailable; initialize the database.")
    return row["revision"]

def _stored_snapshot(db, version):
    row=db.execute("SELECT snapshot,digest FROM policy_snapshots WHERE version=?",(version,)).fetchone()
    if not row:
        raise UpdateError("Policy snapshot has not been imported and validated yet.")
    try:
        snapshot=json.loads(row["snapshot"])
        digest=hashlib.sha256(_json(snapshot).encode()).hexdigest()
        if snapshot["version"]!=version or digest!=row["digest"]:
            raise ValueError("snapshot digest mismatch")
        return snapshot
    except (ValueError,KeyError,TypeError):
        raise UpdateError("Stored policy snapshot failed integrity validation.") from None

def _dataset_for(db,version,base):
    if version=="V1":
        return base
    return dataset_from(_stored_snapshot(db,version),base)

def active_dataset(db, base):
    try:
        return _dataset_for(db,active_version(db),base)
    except (UpdateError,ValueError,KeyError,TypeError) as exc:
        raise datasets.DatasetError("Active policy snapshot unavailable or invalid.") from None

def available_versions(db):
    imported={r["version"] for r in db.execute("SELECT version FROM policy_snapshots")}
    return [v for v in VERSIONS if v=="V1" or v in imported]

def _set_active(db,version):
    db.execute("UPDATE policy_active_state SET version=?,revision=revision+1 WHERE singleton=1",(version,))

def _preserve_protections(db,*snapshots):
    """Retain both existing and newly effective protection without modifying closed cases."""
    protected={}
    for ds in snapshots:
        for key,rule in ds.categories.items():
            if rule.sensitive or rule.identity_hiding:
                protected[key]=ds.version
    if not protected:return
    rows=db.execute("""SELECT ticket,payload FROM policy_runs p
        WHERE rowid=(SELECT MAX(rowid) FROM policy_runs WHERE ticket=p.ticket)""").fetchall()
    for row in rows:
        p=PolicyDecision.model_validate_json(row["payload"])
        category=p.category.category_id if p.category else p.retained_category_id
        if category in protected:
            db.execute("INSERT OR IGNORE INTO policy_retained_protections(ticket,policy_version) VALUES (?,?)",
                       (row["ticket"],protected[category]))

def _validate_switch_dataset(ds,base):
    # V1 is the original validated master; V2+ must keep baseline IDs and protections.
    if not set(base.categories).issubset(ds.categories) or not set(base.departments).issubset(ds.departments):
        raise UpdateError("Snapshot must retain original category and department IDs.")
    for key,rule in ds.categories.items():
        if (key!=rule.category_id or rule.responsible_department_id not in ds.departments
            or ds.departments[rule.responsible_department_id]["department_name"]!=rule.responsible_department
            or ((rule.sensitive or rule.identity_hiding) and rule.auto_resolution_allowed)):
            raise UpdateError("Snapshot contains an invalid category or unsafe protection rule.")
    for row in ds.departments.values():
        if datasets.field_bool(row["is_real_contact"]) or not row["mock_webhook_id"].startswith("MOCK-WEBHOOK-"):
            raise UpdateError("Snapshot contains a non-demo department.")
    return ds

def context(db, ticket):
    row = db.execute("SELECT taluka,answers_json FROM ticket_policy_context WHERE ticket=?", (ticket["id"],)).fetchone()
    if row:
        return row["taluka"], json.loads(row["answers_json"])
    locality = ticket["locality"].strip().casefold()
    exact = next((t for t in TALUKAS if t.casefold()==locality), None)
    return exact, {}

def set_context(db, ticket, taluka, answers):
    prior, existing = context(db,ticket)
    if taluka is not None and taluka not in TALUKAS:
        raise UpdateError("Choose a taluka from the supplied demo list")
    if len(answers)>30 or any(not re.fullmatch(r"[a-z][a-z0-9_]{0,63}",k) for k in answers):
        raise UpdateError("Invalid answer field names")
    for value in answers.values():
        if type(value) not in (str,int,bool,float,type(None)) or (isinstance(value,str) and len(value)>500) or (type(value) is float and not math.isfinite(value)):
            raise UpdateError("Answers must be short scalar JSON values")
    screened_answers = {}
    for key, value in answers.items():
        if isinstance(value, str):
            screened = input_guard.screen(value)
            security_audit.record(db, "policy_details", screened.reasons, private=screened.private, ticket=ticket["id"])
            # A command or private-only value cannot satisfy an official required field.
            value = screened.text if not screened.reasons else None
            if isinstance(value, str) and not input_guard.PLACEHOLDER.sub("", value).strip():
                value = None
        screened_answers[key] = value
    existing.update(screened_answers)
    if len(existing)>30: raise UpdateError("Too many answers")
    db.execute("INSERT INTO ticket_policy_context(ticket,taluka,answers_json) VALUES (?,?,?) ON CONFLICT(ticket) DO UPDATE SET taluka=excluded.taluka,answers_json=excluded.answers_json",(ticket["id"],taluka or prior,_json(existing)))

def valid_answer(field, value):
    kind, constraint = field["type"],field["constraint"]
    if kind == "text": return type(value) is str and not input_guard.screen(value).reasons and bool(input_guard.PLACEHOLDER.sub("", value).strip())
    if kind == "boolean": return type(value) is bool
    if kind == "integer":
        lo,hi = map(int,constraint.split(".."))
        return type(value) is int and lo<=value<=hi
    if kind == "enum": return type(value) is str and value in constraint.split("|")
    return False

def effective(ds, category_id, taluka, answers, submitted):
    rule, local_review = ds.effective(category_id,taluka)
    ext = ds.extensions.get(category_id, {})
    missing = []
    if ds.version != "V1" and taluka not in TALUKAS:
        missing.append({"field_id":"taluka","prompt":"Which taluka is affected?","type":"enum","constraint":"|".join(TALUKAS)})
    for key in ext.get("required_fields",[]):
        if not valid_answer(ds.fields[key],answers.get(key)):
            missing.append(dict(ds.fields[key]))
    due = None
    if rule and submitted:
        due = (datetime.fromisoformat(submitted.replace("Z","+00:00")).replace(tzinfo=timezone.utc) + timedelta(days=rule.sla_days)).isoformat()
    return {"rule":rule,"local_review":local_review,"missing_fields":missing,"due_at":due,
            "evidence_mode":ext.get("evidence_mode","original"),"escalation_hours":tuple(ext.get("escalation_hours",[24,12]))}

def assess_decision(db, ticket, previous, ds, *, refresh=False, sticky=False):
    from backend.agents.policy_agent import threshold
    taluka, answers = context(db,ticket)
    stamp = db.execute("SELECT MIN(created) FROM events WHERE ticket=? AND note='Complaint submitted'", (ticket["id"],)).fetchone()[0]
    cat = (previous.category.category_id if previous.category else previous.retained_category_id) if previous else None
    meta = effective(ds,cat,taluka,answers,stamp)
    rule = meta["rule"]
    restricted = bool(sticky or (previous and previous.restricted) or (rule and (rule.sensitive or rule.identity_hiding)))
    if ds.version == "V1" and previous and previous.policy_version == "V1" and not refresh:
        return previous.model_copy(update={"due_at":meta["due_at"],"taluka":taluka})
    confidence = previous.confidence if previous else None
    codes=[]
    if restricted: codes.append("PROTECTED_REVIEW_REQUIRED")
    if not rule:
        codes.append("UNKNOWN_CATEGORY")
        if cat: codes.append("CATEGORY_NOT_IN_ACTIVE_POLICY")
    if confidence is None or confidence < threshold(): codes.append("CLASSIFICATION_REVIEW_REQUIRED")
    if rule and not rule.auto_resolution_allowed: codes.append("MASTER_AUTOMATION_FORBIDDEN")
    if meta["local_review"]: codes.append("LOCAL_REVIEW_REQUIRED")
    if meta["missing_fields"]: codes.append("MISSING_OR_INVALID_FIELDS")
    eligible=bool(rule and not codes)
    if eligible: codes=["MASTER_ROUTINE_ELIGIBLE"]
    return PolicyDecision(
        run_id="POL-"+uuid4().hex, ticket_id=ticket["id"], model=previous.model if previous else "deterministic-policy-gate",
        confidence=confidence, timestamp=now(), decision="Restricted human review" if restricted else "Eligible for automated workflow" if eligible else "Human review required",
        category=rule, retained_category_id=cat if cat and not rule else None, restricted=restricted, eligible=eligible, rule_codes=codes,
        reasoning="Current policy requires human review or missing information; no automatic closure." if not eligible else "Current policy permits routine review; separate officer authorization is required.",
        latency_ms=previous.latency_ms if previous and not refresh else 0, policy_version=ds.version, taluka=taluka,
        due_at=meta["due_at"],missing_fields=meta["missing_fields"],evidence_mode=meta["evidence_mode"],escalation_hours=meta["escalation_hours"]
    )

def persist_decision(db, p):
    db.execute("INSERT INTO policy_runs(id,ticket,restricted,payload) VALUES (?,?,?,?)",(p.run_id,p.ticket_id,int(p.restricted),p.model_dump_json()))
    from backend.services import accountability
    accountability.sync_policy(db,p.ticket_id,p)

def _recheck(db, ticket, ds, reason, *, force_review=False):
    row=db.execute("SELECT payload FROM policy_runs WHERE ticket=? ORDER BY rowid DESC LIMIT 1",(ticket["id"],)).fetchone()
    old=PolicyDecision.model_validate_json(row["payload"]) if row else None
    sticky=bool(db.execute("SELECT 1 FROM protected_policy_tickets WHERE ticket=? LIMIT 1",(ticket["id"],)).fetchone())
    decision=assess_decision(db,ticket,old,ds,refresh=True,sticky=sticky)
    persist_decision(db,decision)
    # Never silently replay, dispatch or complete a stale mock action.
    assigned=db.execute("SELECT id,payload FROM work_orders WHERE ticket=? AND state='assigned'",(ticket["id"],)).fetchall()
    for order in assigned:
        payload=json.loads(order["payload"])
        payload.update(state="cancelled",updated_at=now())
        db.execute("UPDATE work_orders SET state='cancelled',payload=? WHERE id=?",(_json(payload),order["id"]))
    changed=not old or (old.category!=decision.category or old.evidence_mode!=decision.evidence_mode or old.missing_fields!=decision.missing_fields or old.eligible!=decision.eligible)
    if ticket["status"]=="Awaiting confirmation" and (changed or force_review):
        db.execute("UPDATE tickets SET status='Reopened' WHERE id=?",(ticket["id"],))
        db.execute("INSERT INTO events(ticket,actor,note) VALUES (?,'AI_SYSTEM','Reopened — Updated policy requires fresh review before confirmation')",(ticket["id"],))
    db.execute("INSERT INTO events(ticket,actor,note) VALUES (?,'AI_SYSTEM',?)",(ticket["id"],reason + " — " + ds.version + "; original submission retained"))
    return decision

def _log(db, version, outcome, message):
    db.execute("INSERT INTO policy_update_log(version,outcome,message,created) VALUES (?,?,?,?)",(version,outcome,message,now()))

def activate(path, version, invalid=None):
    try:
        snapshot=validate(version,invalid)
        digest=hashlib.sha256(_json(snapshot).encode()).hexdigest()
        base=datasets._load_base()
        ds=dataset_from(snapshot,base)
        with transaction(path,write=True) as db:
            current=active_version(db)
            existing=db.execute("SELECT digest FROM policy_snapshots WHERE version=?",(version,)).fetchone()
            if existing:
                if current==version and existing["digest"]==digest:
                    return {"outcome":"unchanged","active_version":current,"updated_cases":0}
                raise UpdateError("Policy version already activated or content differs")
            if VERSIONS.index(version)!=VERSIONS.index(current)+1:
                raise UpdateError(f"Apply updates in order; {current} remains active")
            _preserve_protections(db,_dataset_for(db,current,base),ds)
            db.execute("INSERT INTO policy_snapshots(version,digest,snapshot,activated_at) VALUES (?,?,?,?)",(version,digest,_json(snapshot),now()))
            _set_active(db,version)
            tickets=db.execute("SELECT id,locality,status FROM tickets WHERE status!='Closed' ORDER BY rowid").fetchall()
            for ticket in tickets: _recheck(db,dict(ticket),ds,"Policy updated")
            _log(db,version,"activated",f"{len(tickets)} open cases re-evaluated")
            return {"outcome":"activated","active_version":version,"updated_cases":len(tickets)}
    except (UpdateError,datasets.DatasetError,ValueError,KeyError,sqlite3.Error) as exc:
        message=str(exc) if isinstance(exc,(UpdateError,datasets.DatasetError)) else "Snapshot or open-case re-evaluation failed; previous version retained"
        with transaction(path,write=True) as db:
            _log(db,version,"rejected",message)
        raise UpdateError(message) from None

def switch(path, version, expected_version, expected_revision, confirm):
    """Re-select a previously imported immutable snapshot, atomically."""
    if not confirm:
        raise UpdateError("Explicit administrator confirmation required.")
    if version not in VERSIONS:
        raise UpdateError("Unsupported policy version.")
    try:
        base=datasets._load_base()
        with transaction(path,write=True) as db:
            current=active_version(db)
            revision=active_revision(db)
            # Revision prevents stale approval even after V4 -> V1 -> V4 (ABA).
            if current!=expected_version or revision!=expected_revision:
                raise SwitchConflict("Active policy changed. Refresh Policy rules and confirm again.")
            if current==version:
                return {"outcome":"unchanged","active_version":current,"updated_cases":0,"revision":revision}
            source=_validate_switch_dataset(_dataset_for(db,current,base),base)
            target=_validate_switch_dataset(_dataset_for(db,version,base),base)
            _preserve_protections(db,source,target)
            _set_active(db,version)
            tickets=db.execute("SELECT id,locality,status FROM tickets WHERE status!='Closed' ORDER BY rowid").fetchall()
            for ticket in tickets:
                _recheck(db,dict(ticket),target,"Policy switched from "+current,force_review=True)
            _log(db,version,"switched",f"{current} to {version}; {len(tickets)} open cases re-evaluated")
            return {"outcome":"switched","active_version":version,"updated_cases":len(tickets),"revision":active_revision(db)}
    except (UpdateError,datasets.DatasetError,ValueError,KeyError,TypeError,sqlite3.Error) as exc:
        message=str(exc) if isinstance(exc,(UpdateError,datasets.DatasetError)) else "Snapshot or open-case re-evaluation failed; previous version retained"
        with transaction(path,write=True) as db:
            _log(db,version,"switch_rejected",message)
        if isinstance(exc,SwitchConflict):
            raise SwitchConflict(message) from None
        raise UpdateError(message) from None


def details(path, ticket_id, taluka, answers):
    with transaction(path,write=True) as db:
        ticket=db.execute("SELECT id,locality,status FROM tickets WHERE id=?",(ticket_id,)).fetchone()
        if not ticket: raise UpdateError("Unknown case")
        if ticket["status"]=="Closed": raise UpdateError("Closed case history is unchanged")
        ds=datasets.load_datasets(db=db)
        if set(answers)-set(ds.fields): raise UpdateError("Only active policy fields can be answered")
        # A protected case is handled through human review, not this public form.
        if db.execute("SELECT 1 FROM protected_policy_tickets WHERE ticket=? LIMIT 1",(ticket_id,)).fetchone():
            raise UpdateError("Protected case requires human review")
        before=context(db,dict(ticket))
        set_context(db,dict(ticket),taluka,answers)
        after=context(db,dict(ticket))
        if before==after:
            row=db.execute("SELECT payload FROM policy_runs WHERE ticket=? ORDER BY rowid DESC LIMIT 1",(ticket_id,)).fetchone()
            if row: return PolicyDecision.model_validate_json(row["payload"])
        return _recheck(db,dict(ticket),ds,"Required details updated")

def status(path):
    with transaction(path) as db:
        counts={"missing_details":0,"human_review":0,"overdue":0}
        for row in db.execute("""SELECT p.payload FROM policy_runs p JOIN tickets t ON t.id=p.ticket
            WHERE t.status!='Closed' AND p.rowid=(SELECT MAX(rowid) FROM policy_runs WHERE ticket=t.id)"""):
            p=PolicyDecision.model_validate_json(row["payload"])
            counts["missing_details"]+=bool(p.missing_fields)
            counts["human_review"]+=not p.eligible
            counts["overdue"]+=bool(p.due_at and datetime.fromisoformat(p.due_at)<datetime.now(timezone.utc))
        return {"active_version":active_version(db),"revision":active_revision(db),"available_versions":available_versions(db),"talukas":list(TALUKAS),"open_cases":counts,
                "log":[dict(r) for r in db.execute("SELECT version,outcome,message,created FROM policy_update_log ORDER BY seq DESC LIMIT 30")]}
