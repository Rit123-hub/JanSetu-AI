"""Read-only demo SLA monitoring + audited, explicit ML scoring.

No automatic dispatch, policy override, ticket status change, or citizen contact.
"""
from datetime import datetime, timezone, timedelta
import time
from uuid import uuid4
from backend.agents import predictive_agent as agent
from backend.agents.duplicate_agent import parse_time
from backend.core.database import transaction
from backend.schemas.predictive import PredictionRun, Forecast, PredictionResult
from backend.services import datasets, grievances
from backend.services.memory import _eligible,_policy_snapshot

# Awaiting confirmation means an officer has reported a resolution; the
# prediction target is resolution, not the time citizens take to verify it.
MONITORED=("Awaiting review","Reopened")
PRIORITY={"CRITICAL":0,"HIGH":1,"MEDIUM":2,"LOW":3}
BAND={"overdue":0,"due_soon":1,"high_risk":2,"monitor":3,"unscored":4}


def now():
    return datetime.now(timezone.utc)


def _case(db,ticket_id,ds):
    row=db.execute("""SELECT id,status,
        (SELECT MIN(created) FROM events WHERE ticket=tickets.id AND note='Complaint submitted') AS submitted_at
        FROM tickets WHERE id=?""",(ticket_id,)).fetchone()
    if not row or not row["submitted_at"] or row["status"] not in MONITORED:
        return None
    p,hidden=_policy_snapshot(db,ticket_id)
    if not _eligible(p,hidden,ds):
        return None
    try:
        if parse_time(row["submitted_at"])>now():
            return None
    except (ValueError,TypeError):
        return None
    return dict(row),p


def _model(ds):
    try:
        return agent.load(ds),"Trained local model ready."
    except agent.PredictionUnavailable as exc:
        return None,str(exc)


def _model_status(ds,a,message):
    return {"ready":bool(a),"model":agent.MODEL,"message":message,"risk_threshold":agent.RISK_THRESHOLD,
            "due_soon_hours":agent.DUE_SOON_HOURS,"evaluation":a["evaluation"] if a else None,
            "trained_at":a["trained_at"] if a else None,
            "total_history":len(ds.history) if ds else 0}


def _latest(db,ticket_id):
    row=db.execute("SELECT payload FROM predictive_runs WHERE ticket=? ORDER BY rowid DESC LIMIT 1",(ticket_id,)).fetchone()
    return PredictionRun.model_validate_json(row["payload"]) if row else None


def _valid_run(run,p,a):
    return bool(run and a and run.status=="predicted" and run.policy_run_id==p.run_id
                and run.model_fingerprint==a["fingerprint"] and run.model_trained_at==a["trained_at"]
                and run.predicted_total_days is not None and run.breach_score is not None)


def _forecast(case,p,run,a,at):
    rule=p.category
    submitted=parse_time(case["submitted_at"])
    deadline=submitted+timedelta(days=rule.sla_days)
    remaining=(deadline-at).total_seconds()/3600
    elapsed=max(0,(at-submitted).total_seconds()/86400)
    ml=_valid_run(run,p,a)
    risk=run.breach_score if ml else None
    total=run.predicted_total_days if ml else None
    # Actual deadline always overrides advisory model score. No automation here.
    if remaining<0:
        band,reason,recommendation="overdue","Configured demo SLA has been exceeded.","Escalation review: verify progress and proposed department action."
    elif remaining<=agent.DUE_SOON_HOURS:
        band,reason,recommendation="due_soon","Configured demo deadline is within 24 hours.","Prioritize officer review before the demo deadline."
    elif risk is not None and risk>=agent.RISK_THRESHOLD:
        band,reason,recommendation="high_risk","At-submission model score reached the configured review threshold.","Review workload and planned action; no automatic reassignment."
    elif risk is not None:
        band,reason,recommendation="monitor","No deadline or model-score alert threshold currently met.","Monitor progress; the model is advisory."
    else:
        band,reason,recommendation="unscored","Deadline monitoring only; no current model prediction.","Run prediction for an advisory risk score."
    return Forecast(ticket_id=case["id"],status=case["status"],category_id=rule.category_id,priority=rule.default_priority,
        department=rule.responsible_department,submitted_at=submitted.isoformat(),due_at=deadline.isoformat(),sla_days=rule.sla_days,
        elapsed_days=round(elapsed,3),remaining_hours=round(remaining,3),band=band,predicted_total_days=total,
        breach_score=risk,run_id=run.run_id if ml else None,evaluated_at=run.timestamp if ml else None,
        reason=reason,recommendation=recommendation)


def _record(db,ticket_id,ds,a):
    start=time.monotonic()
    allow=_case(db,ticket_id,ds) if ds else None
    day_est,risk=None,None
    p=allow[1] if allow else None
    status="blocked";decision="A current routine, unresolved, policy-approved case is required for SLA modelling."
    if not ds:
        decision="Category master unavailable; forecast blocked."
    elif ds and allow:
        status,decision="deadline_only","Current model unavailable; demo deadline can still be monitored."
        if a:
            try:
                day_est,risk=agent.predict(a,p.category)
                status,decision="predicted","Predicted total resolution duration and at-submission SLA risk; review only."
            except agent.PredictionUnavailable:
                decision="Model could not score this policy metadata; deadline monitoring only."
    run=PredictionRun(run_id="SLA-"+uuid4().hex,ticket_id=ticket_id,timestamp=now().isoformat(),
        model=agent.MODEL if status=="predicted" else "deterministic-sla-gate",status=status,
        policy_run_id=p.run_id if p else None,policy_confidence=p.confidence if p else None,
        model_fingerprint=a["fingerprint"] if status=="predicted" else None,model_trained_at=a["trained_at"] if status=="predicted" else None,
        predicted_total_days=day_est,breach_score=risk,decision=decision,latency_ms=int((time.monotonic()-start)*1000))
    forecast=_forecast(*allow,run,a,now()) if allow else None
    if forecast:
        run=run.model_copy(update={"alert_band":forecast.band,"demo_due_at":forecast.due_at,
                                   "remaining_hours_at_run":forecast.remaining_hours,
                                   "decision":run.decision+" "+forecast.reason})
    db.execute("INSERT INTO predictive_runs(id,ticket,payload) VALUES (?,?,?)",(run.run_id,ticket_id,run.model_dump_json()))
    return PredictionResult(run=run,forecast=forecast)


def predict_ticket(path,ticket_id):
    grievances.get(path,ticket_id)
    with transaction(path,write=True) as db:
        try:
            ds=datasets.load_datasets(db=db)
        except datasets.DatasetError:
            ds=None
        a,_=_model(ds) if ds else (None,"Category master unavailable.")
        return _record(db,ticket_id,ds,a)


def refresh(path):
    with transaction(path,write=True) as db:
        try:ds=datasets.load_datasets(db=db)
        except datasets.DatasetError:ds=None
        a,message=_model(ds) if ds else (None,"Category master unavailable.")
        ids=[r[0] for r in db.execute("SELECT id FROM tickets WHERE status IN ('Awaiting review','Reopened') ORDER BY rowid")]
        valid=[i for i in ids if ds and _case(db,i,ds)]
        results=[_record(db,i,ds,a) for i in valid]
        return {"scored":sum(r.run.status=="predicted" for r in results),
                "deadline_only":sum(r.run.status=="deadline_only" for r in results),
                "review_excluded":len(ids)-len(valid),"model_ready":bool(a),"message":message}


def overview(path):
    at=now()
    with transaction(path) as db:
        try:ds=datasets.load_datasets(db=db)
        except datasets.DatasetError:ds=None
        a,message=_model(ds) if ds else (None,"Category master unavailable; alerts withheld.")
        ids=[r[0] for r in db.execute("SELECT id FROM tickets WHERE status IN ('Awaiting review','Reopened')")]
        verification=db.execute("SELECT COUNT(*) FROM tickets WHERE status='Awaiting confirmation'").fetchone()[0]
        forecasts=[]
        for i in ids:
            allow=_case(db,i,ds) if ds else None
            if allow:
                forecasts.append(_forecast(*allow,_latest(db,i),a,at))
        count=db.execute("SELECT COUNT(*) FROM predictive_runs").fetchone()[0]
    forecasts.sort(key=lambda f:(BAND[f.band],PRIORITY[f.priority],f.remaining_hours,f.ticket_id))
    return {"model":_model_status(ds,a,message),"runs":count,"as_of":at.isoformat(),"monitored":len(forecasts),
            "review_excluded":len(ids)-len(forecasts),"verification_pending":verification,
            "counts":{band:sum(f.band==band for f in forecasts) for band in BAND},"forecasts":forecasts}


def audit(path):
    try:ds=datasets.load_datasets(path=path)
    except datasets.DatasetError:ds=None
    with transaction(path) as db:
        records=db.execute("SELECT payload FROM predictive_runs ORDER BY rowid DESC LIMIT 100").fetchall()
        runs=[]
        for row in records:
            run=PredictionRun.model_validate_json(row["payload"])
            p,hidden=_policy_snapshot(db,run.ticket_id)
            if run.status in ("predicted","deadline_only") and (not ds or not _eligible(p,hidden,ds)):
                run=run.model_copy(update={"status":"withheld","predicted_total_days":None,"breach_score":None,
                                           "alert_band":None,"demo_due_at":None,"remaining_hours_at_run":None,
                                           "decision":"Prediction withheld under current policy."})
            runs.append(run)
    return runs
