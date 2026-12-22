from backend.core.database import transaction
from backend.agents import policy_agent
from backend.schemas.policy import PolicyDecision
from backend.services import grievances

def latest(path, ticket_id):
    with transaction(path) as db:
        row=db.execute("SELECT payload FROM policy_runs WHERE ticket=? ORDER BY rowid DESC LIMIT 1",(ticket_id,)).fetchone()
    return PolicyDecision.model_validate_json(row["payload"]) if row else None

def is_restricted(path,ticket_id):
    with transaction(path) as db:
        return db.execute("SELECT 1 FROM policy_runs WHERE ticket=? AND restricted=1 LIMIT 1",(ticket_id,)).fetchone() is not None

def assess(path,ticket_id,consent=False):
    ticket=grievances.get(path,ticket_id)
    decision=policy_agent.evaluate(ticket,consent,is_restricted(path,ticket_id))
    with transaction(path,write=True) as db:
        # Restriction persists even when another concurrent evaluation is slower.
        protected=db.execute("SELECT 1 FROM policy_runs WHERE ticket=? AND restricted=1 LIMIT 1",(ticket_id,)).fetchone()
        if protected and not decision.restricted:
            decision=decision.model_copy(update={
                "restricted":True,"eligible":False,"decision":"Restricted human review",
                "rule_codes":[*decision.rule_codes,"PREVIOUS_RESTRICTION_RETAINED"],
                "reasoning":"Previous protection cannot be removed by reclassification. Restricted human review required."
            })
        db.execute("INSERT INTO policy_runs(id,ticket,restricted,payload) VALUES (?,?,?,?)",
                   (decision.run_id,ticket_id,int(decision.restricted),decision.model_dump_json()))
    return decision

def public_ticket(path,ticket):
    decision=latest(path,ticket["id"])
    view={**ticket,"policy":decision.model_dump() if decision else None}
    if is_restricted(path,ticket["id"]):
        view["locality"]="Restricted locality"
        view["complaint"]="Restricted case details — authorized human review required."
        view["events"]=[{**event,"note":event["note"].split(" — ",1)[0]} for event in ticket["events"]]
    return view

def public_queue(path,rows):
    # For the local no-authentication sandbox, suppress restricted locality.
    with transaction(path) as db:
        hidden={row["ticket"] for row in db.execute("SELECT DISTINCT ticket FROM policy_runs WHERE restricted=1")}
    return [{**row,"locality":"Restricted locality"} if row["id"] in hidden else row for row in rows]

def audit_runs(path):
    with transaction(path) as db:
        rows=db.execute("SELECT payload FROM policy_runs ORDER BY rowid DESC LIMIT 100").fetchall()
    return [PolicyDecision.model_validate_json(row["payload"]).model_dump() for row in rows]
