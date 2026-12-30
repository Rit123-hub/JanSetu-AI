"""Atomic mock action execution with fresh policy, group and status checks."""
from datetime import datetime,timezone,timedelta
import time
from uuid import uuid4

from backend.agents import action_agent as agent
from backend.agents.duplicate_agent import parse_time
from backend.core.database import transaction
from backend.schemas.action import ActionState,ActionResult,ActionRun,WorkOrder,Escalation,MockReceipt
from backend.schemas.duplicate import DuplicateRun
from backend.services import datasets,grievances,duplicates,predictive,evidence
from backend.services.memory import _eligible,_policy_snapshot

ACTIVE=("Awaiting review","Reopened")
BLOCK=agent.ActionBlocked


def now():return datetime.now(timezone.utc).isoformat()


def _dataset(path=None,db=None):
    try:return datasets.load_datasets(path=path,db=db)
    except datasets.DatasetError:return None


def _ticket(db,ticket_id):
    row=db.execute("SELECT id,status,(SELECT MIN(created) FROM events WHERE ticket=tickets.id AND note='Complaint submitted') AS submitted_at FROM tickets WHERE id=?",(ticket_id,)).fetchone()
    if not row:raise grievances.MissingTicket("Tracking ID not found")
    return dict(row)


def _last_order(db,ticket_id):
    r=db.execute("SELECT payload FROM work_orders WHERE ticket=? ORDER BY rowid DESC LIMIT 1",(ticket_id,)).fetchone()
    return WorkOrder.model_validate_json(r["payload"]) if r else None


def _get_escalation(db,ticket_id,p):
    r=db.execute("SELECT payload FROM action_escalations WHERE ticket=? AND policy_run_id=? ORDER BY rowid DESC LIMIT 1",(ticket_id,p.run_id)).fetchone()
    return Escalation.model_validate_json(r["payload"]) if r else None


def _policy(db,ticket_id,ds):
    p,hidden=_policy_snapshot(db,ticket_id)
    return p if ds and _eligible(p,hidden,ds) else None


def _scope(db,ticket_id,ds):
    gid=duplicates._membership(db,ticket_id)
    if gid:
        group=duplicates._group_view(db,gid,ds)
        if not group:raise BLOCK("Incident group requires human review before any mock action.")
        return gid,group.representative_id
    return None,ticket_id


def _matches(order,p,plan,gid):
    return bool(order and order.policy_run_id==p.run_id and order.plan_signature==agent.signature(plan) and order.incident_id==gid)


def _applied(db,ticket_id,order_id):
    return db.execute("SELECT 1 FROM action_applications WHERE ticket=? AND order_id=?",(ticket_id,order_id)).fetchone() is not None


def _shared(db,ticket_id,p,plan,gid,rep,ds):
    if not gid or rep==ticket_id:return None
    order=_last_order(db,rep)
    owner=_policy(db,rep,ds)
    if not owner or not order or not _matches(order,owner,plan,gid):return None
    return order


def _forecast(db,ticket_id,ds):
    allow=predictive._case(db,ticket_id,ds)
    if not allow:return None
    a,_=predictive._model(ds)
    return predictive._forecast(*allow,predictive._latest(db,ticket_id),a,predictive.now())


def _pending_duplicates(db,ticket_id,ds):
    rows=db.execute("""SELECT payload FROM duplicate_runs r WHERE rowid=(
        SELECT MAX(rowid) FROM duplicate_runs WHERE ticket=r.ticket)""").fetchall()
    for row in rows:
        run=DuplicateRun.model_validate_json(row["payload"])
        if run.status=="matches" and (run.ticket_id==ticket_id or any(c.ticket_id==ticket_id for c in run.candidates)):
            views=duplicates._valid_matches(db,run,ds)
            if views and (run.ticket_id==ticket_id or any(c.ticket_id==ticket_id for c in views)):
                return True
    return False


def _state(db,ticket_id,ds):
    t=_ticket(db,ticket_id)
    p=_policy(db,ticket_id,ds)
    if not p:
        return ActionState(ticket_id=ticket_id,ticket_status=t["status"],eligible=False,
                           message="No mock actions authorized. Current routine policy approval is required.")
    try:
        plan=agent.route_plan(ds,p.category)
        gid,rep=_scope(db,ticket_id,ds)
    except BLOCK as e:
        return ActionState(ticket_id=ticket_id,ticket_status=t["status"],eligible=False,message=str(e))
    order=_last_order(db,ticket_id)
    shared=_shared(db,ticket_id,p,plan,gid,rep,ds)
    allowed=[]
    message="Mock actions only. No department is contacted."
    if t["status"] in ACTIVE:
        if order and order.state=="assigned":
            # A stale order may be cancelled, never completed under old policy.
            allowed.append("cancel")
            if rep==ticket_id and _matches(order,p,plan,gid):
                allowed.extend(["complete","automate"])
            else:message="Existing assigned order is stale or incident ownership changed; cancel before proceeding."
        elif rep==ticket_id:
            allowed.extend(["assign","automate"])
        elif shared and shared.state=="completed" and not _applied(db,ticket_id,shared.order_id):
            allowed.append("apply_shared")
            message="Apply the representative's simulated completion to this grievance separately."
        else:
            message="Coordinate through the confirmed incident representative. No second work order is created."
        f=_forecast(db,ticket_id,ds)
        if f and f.band in ("overdue","due_soon","high_risk"):
            allowed.append("escalate")
    else:
        message="No new actions while awaiting citizen verification or after closure."
    evidence_gate=evidence.gate(db,ticket_id,p)
    if p.evidence_mode=="officer_note":
        allowed=[a for a in allowed if a not in ("complete","automate","apply_shared")]
        message="Current policy requires an officer work note."
    if evidence_gate["required"] and not evidence_gate["approved"]:
        allowed=[a for a in allowed if a not in ("complete","automate","apply_shared")]
        message=evidence_gate["message"]
    pending=t["status"] in ACTIVE and _pending_duplicates(db,ticket_id,ds)
    return ActionState(ticket_id=ticket_id,ticket_status=t["status"],eligible=True,message=message,pending_duplicate_review=pending,
        allowed_actions=allowed,evidence_required=evidence_gate["required"],evidence_approved=evidence_gate["approved"],evidence_status=evidence_gate["status"],order=order.model_copy(update={"incident_id":None}) if order and order.incident_id!=gid else order,shared_order=shared,incident_id=gid,representative_id=rep,
        escalation=_get_escalation(db,ticket_id,p))


def state(path,ticket_id):
    with transaction(path) as db:return _state(db,ticket_id,_dataset(db=db))


def _log(db,ticket,action,status,reason,p,start,*,order=None,esc=None,receipt=None):
    run=ActionRun(run_id="ACT-"+uuid4().hex,ticket_id=ticket,model=agent.MODEL,timestamp=now(),
                  action=action,status=status,decision=reason,policy_run_id=p.run_id if p else None,
                  policy_confidence=p.confidence if p else None,order_id=order.order_id if order else None,
                  incident_id=order.incident_id if order else None,escalation_id=esc.escalation_id if esc else None,
                  receipt_id=receipt.receipt_id if receipt else None,tool=receipt.tool if receipt else "policy_and_state_gate",
                  rule_codes=["CURRENT_POLICY_ELIGIBLE","MOCK_ONLY"] if p else ["POLICY_NOT_ELIGIBLE"],
                  latency_ms=int((time.monotonic()-start)*1000))
    db.execute("INSERT INTO action_runs(id,ticket,payload) VALUES (?,?,?)",(run.run_id,ticket,run.model_dump_json()))
    return run


def _store_order(db,o):
    db.execute("UPDATE work_orders SET state=?,payload=? WHERE id=?",(o.state,o.model_dump_json(),o.order_id))


def _assign(db,ticket,p,plan,gid,start):
    prior=_last_order(db,ticket["id"])
    if prior and prior.state=="assigned":
        if not _matches(prior,p,plan,gid):raise BLOCK("The current order is stale. Cancel it first.")
        return prior,_log(db,ticket["id"],"assign","reused","Existing mock work order retained; no duplicate dispatch.",p,start,order=prior,receipt=prior.assignment_receipt)
    try:
        submitted=parse_time(ticket["submitted_at"])
        if submitted>datetime.now(timezone.utc):raise ValueError
        due=(submitted+timedelta(days=p.category.sla_days)).isoformat()
    except (ValueError,TypeError):
        raise BLOCK("A valid recorded submission timestamp is required.") from None
    stamp=now()
    o=WorkOrder(order_id="WO-"+uuid4().hex,ticket_id=ticket["id"],incident_id=gid,
        **plan,due_at=due,policy_run_id=p.run_id,plan_signature=agent.signature(plan),
        state="assigned",created_at=stamp,updated_at=stamp,
        assignment_receipt=agent.receipt("mock_create_work_order",plan["mock_channel"]))
    db.execute("INSERT INTO work_orders(id,ticket,state,payload) VALUES (?,?,?,?)",(o.order_id,o.ticket_id,o.state,o.model_dump_json()))
    db.execute("INSERT INTO events(ticket,actor,note) VALUES (?,'AI_SYSTEM',?)",
               (o.ticket_id,"Mock work order assigned — "+o.order_id+" (simulation only)"))
    return o,_log(db,o.ticket_id,"assign","success","Mock department work order created and local receipt generated.",p,start,order=o,receipt=o.assignment_receipt)


def _apply(db,ticket_id,order):
    if _applied(db,ticket_id,order.order_id):
        raise BLOCK("This simulated completion was already applied to the grievance.")
    if db.execute("SELECT 1 FROM grievance_tasks WHERE ticket=? AND required=1 AND status!='completed' LIMIT 1",(ticket_id,)).fetchone():raise BLOCK("Department tasks are still incomplete; the grievance stays open.")
    from backend.services import accountability
    accountability.check_case(db,ticket_id)
    cur=db.execute("UPDATE tickets SET status='Awaiting confirmation' WHERE id=? AND status IN ('Awaiting review','Reopened')",(ticket_id,))
    if cur.rowcount!=1:raise BLOCK("Case is no longer awaiting action.")
    db.execute("INSERT INTO action_applications(ticket,order_id,created) VALUES (?,?,?)",(ticket_id,order.order_id,now()))
    db.execute("INSERT INTO events(ticket,actor,note) VALUES (?,'AI_SYSTEM',?)",
               (ticket_id,"Awaiting confirmation — Mock department completion "+order.order_id+" recorded. No real-world repair performed; citizen verification required."))


def _complete(db,ticket,p,order,plan,gid,start):
    if not order or order.state!="assigned" or not _matches(order,p,plan,gid):
        raise BLOCK("A current assigned mock work order is required.")
    check=evidence.gate(db,ticket["id"],p)
    if check["required"] and not check["approved"]:
        raise BLOCK(check["message"])
    o=order.model_copy(update={"state":"completed","updated_at":now(),
        "completion_receipt":MockReceipt.model_validate(agent.receipt("mock_department_completion",plan["mock_channel"]))})
    _store_order(db,o)
    _apply(db,ticket["id"],o)
    return _log(db,ticket["id"],"complete","success","Local mock completion recorded; grievance moved to citizen verification, not closed.",p,start,order=o,receipt=o.completion_receipt)


def execute(path,ticket_id,data,*,expected_policy_run_id=None,autonomous=False):
    start=time.monotonic()
    with transaction(path,write=True) as db:
        t=_ticket(db,ticket_id);ds=_dataset(db=db);p=_policy(db,ticket_id,ds)
        runs=[]
        # Savepoint allows a complete automation attempt to roll back partial
        # writes while retaining the blocked-attempt audit.
        db.execute("SAVEPOINT action_attempt")
        try:
            if autonomous:
                from backend.workflows import autonomy
                if not autonomy.enabled() or not expected_policy_run_id or data.action!="assign" or data.confirm or data.duplicate_reviewed_as_separate:
                    raise BLOCK("Server-owner authorization for autonomous mock execution is required.")
                if t["status"]=="Reopened":
                    raise BLOCK("Reopened or disputed case requires officer review before mock resolution.")
                if db.execute("SELECT 1 FROM security_events WHERE ticket=? AND source='citizen_report' AND reason!='private_details_masked' LIMIT 1",(ticket_id,)).fetchone():
                    raise BLOCK("Input safety screening requires officer review before autonomous execution.")
            elif not data.confirm:raise BLOCK("Explicit confirmation of fictional mock execution is required.")
            if not p:raise BLOCK("Current policy approval required. Restricted or uncertain cases cannot execute mock tools.")
            if expected_policy_run_id and p.run_id!=expected_policy_run_id:raise BLOCK("Policy changed during the workflow; rerun analysis.")
            if t["status"] not in ACTIVE:raise BLOCK("Case is not awaiting action.")
            plan=agent.route_plan(ds,p.category)
            gid,rep=_scope(db,ticket_id,ds)
            current=_state(db,ticket_id,ds)
            action=data.action
            if autonomous:
                # Derive the action inside this fresh transaction, never from an
                # LLM or citizen flag. Pause on cancellation; do not replay a
                # stale/cancelled work order after policy switching.
                if current.order and current.order.state=="cancelled":
                    raise BLOCK("Cancelled work order requires officer review before re-assignment.")
                if current.pending_duplicate_review:
                    raise BLOCK("Duplicate candidates require independent officer review.")
                required_tasks=db.execute("SELECT 1 FROM grievance_tasks WHERE ticket=? AND required=1 AND status!='completed' LIMIT 1",(ticket_id,)).fetchone()
                if "apply_shared" in current.allowed_actions and not required_tasks:
                    action="apply_shared"
                elif "automate" in current.allowed_actions and not required_tasks:
                    action="automate"
                elif "assign" in current.allowed_actions or "complete" in current.allowed_actions:
                    action="assign"
                elif current.order and current.order.state=="assigned" and current.representative_id==ticket_id:
                    if not _matches(current.order,p,plan,gid):
                        raise BLOCK("Assigned order is stale; officer review required.")
                    action="retain_assignment"
                else:
                    raise BLOCK(current.message)
            if action in ("assign","complete","automate","apply_shared") and current.pending_duplicate_review and not data.duplicate_reviewed_as_separate:
                raise BLOCK("Unreviewed duplicate alert. Confirm the group or explicitly verify the remaining candidates are separate incidents.")
            if action=="retain_assignment":
                runs.append(_assign(db,t,p,plan,gid,start)[1])
            elif action=="assign" and "complete" in current.allowed_actions:
                runs.append(_assign(db,t,p,plan,gid,start)[1])
            elif action not in current.allowed_actions:
                raise BLOCK(current.message+" Requested action unavailable.")
            elif action in ("assign","automate"):
                order,run=_assign(db,t,p,plan,gid,start);runs.append(run)
                if action=="automate":runs.append(_complete(db,t,p,order,plan,gid,start))
            elif action=="complete":
                runs.append(_complete(db,t,p,current.order,plan,gid,start))
            elif action=="apply_shared":
                order=current.shared_order
                _apply(db,ticket_id,order)
                runs.append(_log(db,ticket_id,action,"success","Confirmed incident's mock completion applied to this ticket only; citizen verification required.",p,start,order=order,receipt=order.completion_receipt))
            elif action=="cancel":
                order=current.order.model_copy(update={"state":"cancelled","updated_at":now()})
                _store_order(db,order)
                runs.append(_log(db,ticket_id,action,"success","Local mock order cancelled; grievance remains open.",p,start,order=order))
            elif action=="escalate":
                f=_forecast(db,ticket_id,ds)
                if not f or f.band not in ("overdue","due_soon","high_risk"):raise BLOCK("No current SLA review alert.")
                prior=db.execute("SELECT payload FROM action_escalations WHERE ticket=? AND policy_run_id=? AND band=?",(ticket_id,p.run_id,f.band)).fetchone()
                if prior:
                    e=Escalation.model_validate_json(prior["payload"])
                    runs.append(_log(db,ticket_id,action,"reused","Existing mock escalation retained.",p,start,esc=e,receipt=e.receipt))
                else:
                    e=Escalation(escalation_id="ESC-"+uuid4().hex,ticket_id=ticket_id,policy_run_id=p.run_id,band=f.band,
                                 priority=p.category.default_priority,created_at=now(),receipt=agent.receipt("mock_escalation_review",plan["mock_channel"]))
                    db.execute("INSERT INTO action_escalations(id,ticket,policy_run_id,band,payload) VALUES (?,?,?,?,?)",
                               (e.escalation_id,ticket_id,p.run_id,f.band,e.model_dump_json()))
                    db.execute("INSERT INTO events(ticket,actor,note) VALUES (?,'AI_SYSTEM',?)",(ticket_id,"Mock escalation recorded — "+e.escalation_id+" (simulation only)"))
                    runs.append(_log(db,ticket_id,action,"success","Mock review escalation recorded; no external notification or status change.",p,start,esc=e,receipt=e.receipt))
            if current.pending_duplicate_review and data.duplicate_reviewed_as_separate and action in ("assign","complete","automate","apply_shared"):
                for i,r in enumerate(runs):
                    r=r.model_copy(update={"rule_codes":[*r.rule_codes,"SIMULATED_OFFICER_SEPARATE_INCIDENT_REVIEW"],
                                            "decision":r.decision+" Simulated officer confirmed pending candidates are separate incidents."})
                    db.execute("UPDATE action_runs SET payload=? WHERE id=?",(r.model_dump_json(),r.run_id))
                    runs[i]=r
            db.execute("RELEASE action_attempt")
        except BLOCK as e:
            db.execute("ROLLBACK TO action_attempt");db.execute("RELEASE action_attempt")
            runs=[_log(db,ticket_id,data.action,"blocked",str(e),p,start)]
        if autonomous:
            for i,r in enumerate(runs):
                r=r.model_copy(update={"rule_codes":[*r.rule_codes,"SERVER_AUTONOMOUS_MOCK"],
                    "decision":r.decision+" Server-owner autonomous mock mode; simulation only."})
                db.execute("UPDATE action_runs SET payload=? WHERE id=?",(r.model_dump_json(),r.run_id))
                runs[i]=r
        return ActionResult(runs=runs,state=_state(db,ticket_id,ds))


def overview(path):
    ds=_dataset(path=path)
    with transaction(path) as db:
        orders=[];withheld=0
        for row in db.execute("SELECT payload FROM work_orders ORDER BY rowid DESC"):
            o=WorkOrder.model_validate_json(row["payload"])
            if not _policy(db,o.ticket_id,ds):
                withheld+=1;continue
            try:gid,_=_scope(db,o.ticket_id,ds)
            except BLOCK:
                withheld+=1;continue
            orders.append(o.model_copy(update={"incident_id":None}) if o.incident_id!=gid else o)
        escalations=[]
        for row in db.execute("SELECT payload FROM action_escalations ORDER BY rowid DESC"):
            e=Escalation.model_validate_json(row["payload"])
            if _policy(db,e.ticket_id,ds):escalations.append(e)
        count=db.execute("SELECT COUNT(*) FROM action_runs").fetchone()[0]
    return {"orders":orders,"escalations":escalations,"withheld_orders":withheld,"runs":count,
            "assigned":sum(o.state=="assigned" for o in orders),"completed":sum(o.state=="completed" for o in orders),
            "cancelled":sum(o.state=="cancelled" for o in orders),"mock_only":True}


def audit(path):
    ds=_dataset(path=path)
    with transaction(path) as db:
        result=[]
        for row in db.execute("SELECT payload FROM action_runs ORDER BY rowid DESC LIMIT 100"):
            r=ActionRun.model_validate_json(row["payload"])
            allowed=bool(_policy(db,r.ticket_id,ds))
            if allowed:
                try:
                    gid,_=_scope(db,r.ticket_id,ds)
                    if r.incident_id!=gid:r=r.model_copy(update={"incident_id":None})
                except BLOCK:allowed=False
            if not allowed and r.status!="blocked":
                r=r.model_copy(update={"status":"withheld","order_id":None,"incident_id":None,
                    "escalation_id":None,"receipt_id":None,"decision":"Action details withheld under current policy."})
            result.append(r)
    return result
