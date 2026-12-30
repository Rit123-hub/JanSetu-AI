from backend.core.database import transaction
from backend.core import input_guard
from backend.agents import policy_agent
from backend.schemas.policy import PolicyDecision
from backend.services import grievances, datasets, live_policy

def latest(path, ticket_id):
    with transaction(path) as db:
        row=db.execute("SELECT payload FROM policy_runs WHERE ticket=? ORDER BY rowid DESC LIMIT 1",(ticket_id,)).fetchone()
    return PolicyDecision.model_validate_json(row["payload"]) if row else None

def protected_ids(db):
    hidden={r["ticket"] for r in db.execute("SELECT ticket FROM protected_policy_tickets")}
    if live_policy.active_version(db)!="V1":
        try:
            ds=datasets.load_datasets(db=db)
        except datasets.DatasetError:
            return hidden
        protected={k for k,v in ds.categories.items() if v.sensitive or v.identity_hiding}
        for row in db.execute("""SELECT ticket,payload FROM policy_runs p WHERE rowid=(SELECT MAX(rowid) FROM policy_runs WHERE ticket=p.ticket)"""):
            p=PolicyDecision.model_validate_json(row["payload"])
            if (p.category.category_id if p.category else p.retained_category_id) in protected:
                hidden.add(row["ticket"])
    return hidden

def is_restricted(path,ticket_id):
    with transaction(path) as db:
        return ticket_id in protected_ids(db)

def assess(path,ticket_id,consent=False):
    ticket=grievances.get(path,ticket_id)
    try: ds=datasets.load_datasets(path=path)
    except datasets.DatasetError: ds=None
    decision=policy_agent.evaluate(ticket,consent,is_restricted(path,ticket_id),dataset=ds,dataset_resolved=True)
    with transaction(path,write=True) as db:
        # Restriction persists even when another concurrent evaluation is slower.
        protected=db.execute("SELECT 1 FROM protected_policy_tickets WHERE ticket=? LIMIT 1",(ticket_id,)).fetchone()
        if protected and not decision.restricted:
            decision=decision.model_copy(update={
                "restricted":True,"eligible":False,"decision":"Restricted human review",
                "rule_codes":[*decision.rule_codes,"PREVIOUS_RESTRICTION_RETAINED"],
                "reasoning":"Previous protection cannot be removed by reclassification. Restricted human review required."
            })
        try:
            current=datasets.load_datasets(db=db)
        except datasets.DatasetError:
            current=None
        if current is None:
            decision=decision.model_copy(update={"eligible":False,"decision":"Restricted human review" if decision.restricted else "Human review required","reasoning":"Current category master unavailable; human review required."})
        else:
            decision=live_policy.assess_decision(db,ticket,decision,current,sticky=bool(protected))
        live_policy.persist_decision(db,decision)
    return decision

def public_ticket(path,ticket):
    decision=latest(path,ticket["id"])
    complaint = input_guard.screen(ticket["complaint"])
    locality = input_guard.screen(ticket["locality"])
    with transaction(path) as db:
        recorded = {r["reason"] for r in db.execute("SELECT DISTINCT reason FROM security_events WHERE ticket=? AND source='citizen_report'",(ticket["id"],))}
    view={**ticket,"policy":decision.model_dump() if decision else None,
          "complaint": complaint.redacted, "locality": locality.redacted,
          "security_notice": {"instructions_blocked": bool(complaint.reasons or locality.reasons or recorded.intersection(input_guard.PATTERNS)),
                              "private_details_masked": complaint.private or locality.private or "private_details_masked" in recorded},
          "events": [{**event, "note": input_guard.redact(event["note"])} for event in ticket["events"]]}
    protected=is_restricted(path,ticket["id"])
    from backend.services import followups, accountability
    with transaction(path) as db:
        view["followup"]=followups.public_status(db,ticket["id"],ticket["status"],decision,protected)
        view["responsibility"]=None if protected else accountability.public_status(db,ticket["id"],ticket["status"])
        view["resolution_anchor"]=None if protected else accountability.resolution_anchor(db,ticket["id"])
    if protected:
        if view["policy"]:
            view["policy"]["taluka"]=None
            view["policy"]["retained_category_id"]=None
            view["policy"]["missing_fields"]=[]
            view["policy"]["restricted"]=True
            view["policy"]["eligible"]=False
            view["policy"]["decision"]="Restricted human review"
            view["policy"]["reasoning"]="Current policy requires protected human review."
        view["locality"]="Restricted locality"
        view["complaint"]="Restricted case details — authorized human review required."
        view["events"]=[{**event,"note":event["note"].split(" — ",1)[0]} for event in view["events"]]
    return view

def public_queue(path,rows):
    # For the local no-authentication sandbox, suppress restricted locality.
    with transaction(path) as db:
        hidden=protected_ids(db)
    return [{**row,"locality":"Restricted locality" if row["id"] in hidden else input_guard.redact(row["locality"])} for row in rows]

def audit_runs(path):
    with transaction(path) as db:
        rows=db.execute("SELECT payload FROM policy_runs ORDER BY rowid DESC LIMIT 100").fetchall()
        hidden=protected_ids(db)
    result=[PolicyDecision.model_validate_json(row["payload"]).model_dump() for row in rows]
    for row in result:
        if row["ticket_id"] in hidden:
            row["taluka"]=None
            row["retained_category_id"]=None
            row["missing_fields"]=[]
    return result
