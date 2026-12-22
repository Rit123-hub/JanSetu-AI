"""Persistent six-agent orchestration for the fictional JanSetu workspace.

Submission queues local-only advisory analysis. A separate authenticated
request can explicitly authorize a mock resolution after fresh checks.
No automatic closure, external action or duplicate merge.
"""
import json
import time
from datetime import datetime,timezone
from uuid import uuid4
from threading import Lock
from backend.core.database import transaction
from backend.schemas.action import ActionRequest
from backend.services import grievances, datasets, memory, duplicates, predictive, actions

LABELS=["Intake","Policy","Case memory","Duplicate detection","SLA prediction","Mock action"]
TERMINAL=("completed","review","error","interrupted")
ACTIVE=("Awaiting review","Reopened")
LOCK=Lock()
class Conflict(Exception):pass

def now():return datetime.now(timezone.utc).isoformat()
def ns():return time.time_ns()
def _dump(v):return json.dumps(v,ensure_ascii=False,separators=(",",":"))

def _save(db,run):
    db.execute("UPDATE workflow_runs SET state=?,updated_at=?,payload=? WHERE id=?",
               (run["state"],time.time(),_dump(run),run["run_id"]))

def _step(run,number,status,detail,*,started=None,refs=()):
    end=ns()
    run["steps"].append({"agent":number,"name":LABELS[number-1],"status":status,"detail":detail,
        "started_ns":str(started or end),"ended_ns":str(end),"refs":list(refs)})

def _finish(path,run,state,message):
    run["state"]=state;run["message"]=message;run["finished_at"]=now();run["ended_ns"]=str(ns())
    with transaction(path,write=True) as db:_save(db,run)
    return run

def _progress(path,run):
    with transaction(path,write=True) as db:_save(db,run)

def enqueue(path,ticket_id,*,execute_mock=False,source="officer"):
    grievances.get(path,ticket_id)
    with transaction(path,write=True) as db:
        row=db.execute("SELECT payload FROM workflow_runs WHERE ticket=? AND state IN ('queued','running')",(ticket_id,)).fetchone()
        if row:raise Conflict("A workflow is already queued or running for this ticket. Wait for its result.")
        start=ns()
        run={"run_id":"WF-"+uuid4().hex,"trace_id":uuid4().hex,"ticket_id":ticket_id,
             "source":source,"execute_mock":execute_mock,
             "state":"queued","message":"Waiting for local workflow worker.","queued_at":now(),
             "started_at":None,"finished_at":None,"started_ns":str(start),"ended_ns":None,"steps":[]}
        db.execute("INSERT INTO workflow_runs(id,ticket,state,queued_at,updated_at,payload) VALUES (?,?,?,?,?,?)",
                   (run["run_id"],ticket_id,"queued",time.time(),time.time(),_dump(run)))
    return run

def _claim(path):
    with transaction(path,write=True) as db:
        # Never silently replay an interrupted confirmed mock action.
        for row in db.execute("SELECT payload FROM workflow_runs WHERE state='running' AND updated_at<?",(time.time()-1800,)).fetchall():
            run=json.loads(row["payload"]);run["state"]="interrupted";run["message"]="Worker interrupted. Inspect ticket and work orders before rerunning.";run["finished_at"]=now();run["ended_ns"]=str(ns());_save(db,run)
        row=db.execute("SELECT payload FROM workflow_runs WHERE state='queued' ORDER BY queued_at LIMIT 1").fetchone()
        if not row:return None
        run=json.loads(row["payload"]);run["state"]="running";run["started_at"]=now();run["message"]="Checking persisted intake and policy.";_save(db,run)
    return run

def process_next(path):
    if not LOCK.acquire(blocking=False):return None
    try:
        run=_claim(path)
        if not run:return None
        t=run["ticket_id"]
        try:
            started=ns();ticket=grievances.get(path,t)
            _step(run,1,"complete","Citizen-confirmed complaint exists in the database; no new LLM call.",started=started);_progress(path,run)
            started=ns()
            try:ds=datasets.load_datasets()
            except datasets.DatasetError:ds=None
            with transaction(path) as db:
                p,hidden=memory._policy_snapshot(db,t)
                eligible=bool(ds and memory._eligible(p,hidden,ds))
            _step(run,2,"complete" if eligible else "blocked","Current category-master policy permits routine workflow." if eligible else "Current policy does not permit automated processing.",started=started,refs=[p.run_id] if p else [])
            _progress(path,run)
            if not eligible:
                for n in range(3,7):_step(run,n,"skipped","Policy review required.")
                return _finish(path,run,"review","Protected, uncertain or unassessed grievance: human review required.")
            if ticket["status"] not in ACTIVE:
                for n in range(3,7):_step(run,n,"skipped","Ticket is not awaiting action.")
                return _finish(path,run,"review","Ticket is not awaiting action.")
            started=ns();r=memory.run(path,t,False)
            memory_ok=r.run.status in ("success","no_match")
            _step(run,3,"complete" if memory_ok else "error" if r.run.status=="error" else "blocked",
                  "Retrieved "+str(len(r.evidence))+" permitted historical records." if memory_ok else "Historical retrieval unavailable or blocked.",started=started,refs=[r.run.run_id]);_progress(path,run)
            started=ns();d=duplicates.scan(path,t)
            dup_ok=d.run.status in ("matches","no_match")
            _step(run,4,"review" if d.run.status=="matches" else "complete" if dup_ok else "error" if d.run.status=="error" else "blocked",
                  str(len(d.candidates))+" possible duplicate candidates." if dup_ok else "Duplicate scan unavailable or blocked.",started=started,refs=[d.run.run_id]);_progress(path,run)
            started=ns();f=predictive.predict_ticket(path,t)
            predict_ok=f.run.status in ("predicted","deadline_only")
            _step(run,5,"complete" if predict_ok else "blocked",
                  ("Deadline and advisory risk evaluated." if f.run.status=="predicted" else "Demo deadline evaluated without ML score.") if predict_ok else "Prediction not authorized.",
                  started=started,refs=[f.run.run_id]);_progress(path,run)
            if not run["execute_mock"]:
                _step(run,6,"waiting","Authenticated officer must explicitly authorize mock execution.")
                return _finish(path,run,"review" if d.run.status=="matches" or not all((memory_ok,dup_ok,predict_ok)) else "completed","Advisory analysis complete; no mock actions executed.")
            if not all((memory_ok,dup_ok,predict_ok)):
                _step(run,6,"blocked","Required analysis did not complete successfully.")
                return _finish(path,run,"review","Mock action blocked; inspect the failed or restricted stages.")
            if d.run.status=="matches":
                _step(run,6,"blocked","Review duplicate candidates before executing mock resolution.")
                return _finish(path,run,"review","Duplicate review required. Confirm the group or verify separate incidents.")
            if any(x.policy_run_id!=p.run_id for x in (r.run,d.run,f.run)):
                _step(run,6,"blocked","Policy changed during analysis. Rerun against current policy.")
                return _finish(path,run,"review","Policy changed during analysis.")
            started=ns();s=actions.state(path,t)
            if s.representative_id and s.representative_id!=t:
                action="apply_shared"
            else:action="automate"
            result=actions.execute(path,t,ActionRequest(action=action,confirm=True,duplicate_reviewed_as_separate=False),expected_policy_run_id=p.run_id)
            blocked=any(x.status=="blocked" for x in result.runs)
            _step(run,6,"blocked" if blocked else "complete","Current execution gate blocked the action." if blocked else "Mock completion recorded; independent citizen verification required.",started=started,refs=[x.run_id for x in result.runs])
            return _finish(path,run,"review" if blocked else "completed","Mock action blocked; review the case." if blocked else "Awaiting citizen verification. No live department contacted.")
        except Exception:
            # Never expose provider errors or complaint data in traces.
            done={s["agent"] for s in run["steps"]}
            for n in range(1,7):
                if n not in done:_step(run,n,"error" if n==min(set(range(1,7))-done) else "skipped","Workflow interrupted; inspect server setup or current case.")
            return _finish(path,run,"error","Workflow interrupted. Inspect individual agent records before retrying.")
    finally:LOCK.release()

def overview(path):
    with transaction(path) as db:
        rows=db.execute("SELECT payload,export_state FROM workflow_runs ORDER BY queued_at DESC LIMIT 100").fetchall()
        counts={r["state"]:r["n"] for r in db.execute("SELECT state,COUNT(*) n FROM workflow_runs GROUP BY state")}
    return {"counts":counts,"runs":[{**json.loads(r["payload"]),"export_state":r["export_state"]} for r in rows]}

def latest(path,ticket_id):
    grievances.get(path,ticket_id)
    with transaction(path) as db:
        r=db.execute("SELECT payload,export_state FROM workflow_runs WHERE ticket=? ORDER BY queued_at DESC LIMIT 1",(ticket_id,)).fetchone()
    return {**json.loads(r["payload"]),"export_state":r["export_state"]} if r else None
