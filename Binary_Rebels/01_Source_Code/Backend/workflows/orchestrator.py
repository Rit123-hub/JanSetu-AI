"""Persistent six-agent orchestration for the fictional JanSetu workspace.

Submission queues local-only analysis. A server-owner opt-in permits
routine simulated actions, or an officer can explicitly authorize mock
execution. No automatic closure, external action or duplicate merge.
"""
import json
import time
from datetime import datetime,timezone
from uuid import uuid4
from threading import Lock
from backend.core.database import transaction
from backend.core import input_guard
from backend.schemas.action import ActionRequest
from backend.workflows import autonomy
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

def _step(
    run, number, status, detail, *, started=None, refs=(),
    input_summary=None, output_summary=None, processing="attempted"
):
    end = ns()
    run["steps"].append({
        "agent": number,
        "name": LABELS[number - 1],
        "status": status,
        "detail": detail,
        "started_ns": str(started if started is not None else end),
        "ended_ns": str(end),
        "refs": list(refs),
        "input_summary": {"processing": processing, **(input_summary or {})},
        "output_summary": {"status": status, **(output_summary or {})},
    })


def _skip_remaining(run, numbers, detail, reason):
    for number in numbers:
        _step(
            run, number, "skipped", detail,
            processing="not_run",
            output_summary={
                "reason": reason,
                **({"simulation_only": True, "mock_execution_attempted": False} if number == 6 else {}),
            },
        )


def _record_unfinished(
    run, *, first_status, reason, active_agent=None, started=None,
    input_summary=None, output_summary=None
):
    done = {step["agent"] for step in run["steps"]}
    missing = [number for number in range(1, 7) if number not in done]
    if not missing:
        return

    number = missing[0]
    known = active_agent == number
    detail = "Workflow interrupted; inspect server setup or current case."
    _step(
        run, number, first_status, detail,
        started=started if known else None,
        processing="attempted" if known else "unknown",
        input_summary=input_summary if known else None,
        output_summary={**(output_summary or {}), "reason": reason}
        if known else {"reason": reason},
    )
    _skip_remaining(run, missing[1:], detail, reason)


def _finish(path,run,state,message):
    run["state"]=state;run["message"]=message;run["finished_at"]=now();run["ended_ns"]=str(ns())
    with transaction(path,write=True) as db:_save(db,run)
    return run

def _progress(path,run):
    with transaction(path,write=True) as db:_save(db,run)

def enqueue(path,ticket_id,*,execute_mock=False,source="officer",once=False,autonomous=False):
    grievances.get(path,ticket_id)
    with transaction(path,write=True) as db:
        if once:
            existing=db.execute("SELECT payload FROM workflow_runs WHERE ticket=? ORDER BY queued_at LIMIT 1",(ticket_id,)).fetchone()
            if existing:return json.loads(existing["payload"])
        row=db.execute("SELECT payload FROM workflow_runs WHERE ticket=? AND state IN ('queued','running')",(ticket_id,)).fetchone()
        if row:raise Conflict("A workflow is already queued or running for this ticket. Wait for its result.")
        if source=="citizen_submission" and autonomy.enabled():
            autonomous=True
        if autonomous and not autonomy.enabled():
            raise Conflict("Server-owner autonomous mock mode is disabled.")
        return _enqueue_db(db,ticket_id,execute_mock=execute_mock,source=source,autonomous=autonomous)


def _enqueue_db(db,ticket_id,*,execute_mock=False,source="officer",autonomous=False):
    start=ns()
    run={"run_id":"WF-"+uuid4().hex,"trace_id":uuid4().hex,"ticket_id":ticket_id,
         "source":source,"execute_mock":bool(execute_mock or autonomous),
         "autonomous":bool(autonomous),
         "state":"queued","message":"Waiting for local workflow worker.","queued_at":now(),
         "started_at":None,"finished_at":None,"started_ns":str(start),"ended_ns":None,"steps":[]}
    db.execute("INSERT INTO workflow_runs(id,ticket,state,queued_at,updated_at,payload) VALUES (?,?,?,?,?,?)",
               (run["run_id"],ticket_id,"queued",time.time(),time.time(),_dump(run)))
    return run


def _resume_changed(db):
    """Only enrolled, active cases whose external gate inputs changed.

    Never replay an interrupted/error run or a manually superseded run.
    No auto-retry on a clock tick, expired duplicate alert or new model log.
    """
    if not autonomy.enabled():
        return None
    rows=db.execute("""SELECT w.payload FROM workflow_runs w JOIN tickets t ON t.id=w.ticket
        WHERE t.status IN ('Awaiting review','Reopened')
        AND w.state IN ('review','completed')
        AND w.rowid=(SELECT MAX(rowid) FROM workflow_runs WHERE ticket=w.ticket)
        ORDER BY w.queued_at""").fetchall()
    for row in rows:
        previous=json.loads(row["payload"])
        if not previous.get("autonomous") or not previous.get("gate_signature"):
            continue
        ticket=previous["ticket_id"]
        # A previous unresolved duplicate decision is not an invitation to
        # wait out the alert's expiry. An officer must group matching reports
        # or take the explicit separate-incident action manually.
        duplicate_step=next((step for step in previous.get("steps",[])
                             if step["agent"]==4 and step["status"]=="review"),None)
        if duplicate_step:
            refs=duplicate_step.get("refs",[])
            scan=db.execute("SELECT payload FROM duplicate_runs WHERE id=? AND ticket=?",
                            (refs[0],ticket)).fetchone() if refs else None
            candidates=json.loads(scan["payload"]).get("candidates",[]) if scan else []
            group=db.execute("SELECT group_id FROM incident_members WHERE ticket=?",(ticket,)).fetchone()
            if not group or not candidates or any(not db.execute(
                    "SELECT 1 FROM incident_members WHERE ticket=? AND group_id=?",
                    (candidate["ticket_id"],group["group_id"])).fetchone() for candidate in candidates):
                continue
        if autonomy.signature(db,ticket)!=previous["gate_signature"]:
            return _enqueue_db(db,ticket,source="autonomous_resume",autonomous=True)
    return None


def _claim(path):
    with transaction(path, write=True) as db:
        for row in db.execute(
            "SELECT payload FROM workflow_runs WHERE state='running' AND updated_at<?",
            (time.time() - 1800,),
        ).fetchall():
            run = json.loads(row["payload"])
            _record_unfinished(
                run, first_status="interrupted", reason="worker_interrupted"
            )
            run["state"] = "interrupted"
            run["message"] = "Worker interrupted. Inspect ticket and work orders before rerunning."
            run["finished_at"] = now()
            run["ended_ns"] = str(ns())
            _save(db, run)

        row = db.execute(
            "SELECT payload FROM workflow_runs WHERE state='queued' ORDER BY queued_at LIMIT 1"
        ).fetchone()
        if not row:
            run = _resume_changed(db)
            if not run:
                return None
        else:
            run = json.loads(row["payload"])
        if run.get("autonomous"):
            run["gate_signature"]=autonomy.signature(db,run["ticket_id"])
        run["state"] = "running"
        run["started_at"] = now()
        run["message"] = "Checking persisted intake and policy."
        _save(db, run)
    return run


def process_next(path):
    if not LOCK.acquire(blocking=False):
        return None
    try:
        run = _claim(path)
        if not run:
            return None
        t = run["ticket_id"]
        active_agent = None
        started = None
        active_input = {}
        active_output = {}

        try:
            active_agent = 1
            started = ns()
            active_input = {"source_kind": "persisted_complaint"}
            active_output = {"new_llm_call": False}
            ticket = grievances.get(path, t)
            screens = [input_guard.screen(ticket.get(key,"")) for key in ("complaint","locality")]
            active_output["untrusted_instructions_ignored"] = any(s.reasons for s in screens)
            active_output["private_details_masked"] = any(s.private for s in screens)
            _step(
                run, 1, "complete",
                "Citizen-confirmed complaint exists in the database; no new LLM call.",
                started=started, input_summary=active_input,
                output_summary={**active_output, "persisted_complaint_found": True},
            )
            _progress(path, run)

            active_agent = 2
            started = ns()
            active_input = {"policy_validation_requested": True}
            active_output = {}
            try:
                ds = datasets.load_datasets(path=path)
            except datasets.DatasetError:
                ds = None
            active_output["policy_dataset_available"] = bool(ds)
            with transaction(path) as db:
                p, hidden = memory._policy_snapshot(db, t)
                active_output["policy_snapshot_available"] = bool(p)
                eligible = bool(ds and memory._eligible(p, hidden, ds))
            _step(
                run, 2, "complete" if eligible else "blocked",
                "Current category-master policy permits routine workflow."
                if eligible else "Current policy does not permit automated processing.",
                started=started, refs=[p.run_id] if p else [],
                input_summary=active_input,
                output_summary={
                    **active_output,
                    "routine_processing_permitted": eligible,
                    "human_review_required": not eligible,
                },
            )
            _progress(path, run)

            if not eligible:
                _skip_remaining(run, range(3, 7), "Policy review required.", "policy_review_required")
                return _finish(
                    path, run, "review",
                    "Protected, uncertain or unassessed grievance: human review required.",
                )
            if ticket["status"] not in ACTIVE:
                _skip_remaining(run, range(3, 7), "Ticket is not awaiting action.", "ticket_not_awaiting_action")
                return _finish(path, run, "review", "Ticket is not awaiting action.")

            active_agent = 3
            started = ns()
            active_input = {"policy_permitted": True, "retrieval_mode": "advisory", "generate_brief_requested": False}
            active_output = {}
            r = memory.run(path, t, False)
            memory_ok = r.run.status in ("success", "no_match")
            retrieval_result = r.run.status if memory_ok or r.run.status == "error" else "unavailable"
            active_output = {"retrieval_result": retrieval_result}
            if memory_ok:
                active_output["evidence_count"] = len(r.evidence)
                quarantined = getattr(r.run,"quarantined_records",0)
                if type(quarantined) is int:
                    active_output["quarantined_record_count"] = quarantined
                engine = getattr(r.run, "search_engine", None)
                if engine in ("FAISS IndexFlatIP", "NumPy exact cosine"):
                    active_output["search_engine"] = engine
            _step(
                run, 3, "complete" if memory_ok else "error" if r.run.status == "error" else "blocked",
                "Retrieved " + str(len(r.evidence)) + " permitted historical records."
                if memory_ok else "Historical retrieval unavailable or blocked.",
                started=started, refs=[r.run.run_id],
                input_summary=active_input, output_summary=active_output,
            )
            _progress(path, run)

            active_agent = 4
            started = ns()
            active_input = {"policy_permitted": True, "duplicate_scan_requested": True}
            active_output = {}
            d = duplicates.scan(path, t, workflow=True)
            dup_ok = d.run.status in ("matches", "no_match", "grouped")
            scan_result = d.run.status if dup_ok or d.run.status == "error" else "unavailable"
            active_output = {"scan_result": scan_result}
            if dup_ok:
                active_output["candidate_count"] = len(d.candidates)
                compared = getattr(d.run, "compared", None)
                if type(compared) is int and compared >= 0:
                    active_output["records_compared"] = compared
                active_output["duplicate_review_required"] = d.run.status == "matches"
            _step(
                run, 4, "review" if d.run.status == "matches" else "complete" if dup_ok
                else "error" if d.run.status == "error" else "blocked",
                d.run.decision if d.run.status=="grouped" else str(len(d.candidates)) + " possible duplicate candidates."
                if dup_ok else "Duplicate scan unavailable or blocked.",
                started=started, refs=[d.run.run_id],
                input_summary=active_input, output_summary=active_output,
            )
            _progress(path, run)

            active_agent = 5
            started = ns()
            active_input = {"policy_permitted": True, "sla_evaluation_requested": True}
            active_output = {}
            f = predictive.predict_ticket(path, t)
            predict_ok = f.run.status in ("predicted", "deadline_only")
            active_output = {
                "prediction_mode": f.run.status if predict_ok else "unavailable",
                "ml_prediction_available": f.run.status == "predicted",
            }
            if predict_ok:
                active_output["deadline_evaluated"] = True
                band = getattr(f.run, "alert_band", None)
                if band in ("overdue", "due_soon", "high_risk", "monitor", "unscored"):
                    active_output["sla_alert_band"] = band
            _step(
                run, 5, "complete" if predict_ok else "blocked",
                ("Deadline and advisory risk evaluated." if f.run.status == "predicted"
                 else "Demo deadline evaluated without ML score.")
                if predict_ok else "Prediction not authorized.",
                started=started, refs=[f.run.run_id],
                input_summary=active_input, output_summary=active_output,
            )
            _progress(path, run)

            active_agent = 6
            started = ns()
            active_input = {
                "mock_execution_requested": bool(run["execute_mock"]),
                "required_analysis_complete": all((memory_ok, dup_ok, predict_ok)),
                "duplicate_scan_available": dup_ok,
            }
            if dup_ok:
                active_input["duplicate_candidates_found"] = d.run.status == "matches"
            active_output = {
                "simulation_only": True,
                "mock_execution_attempted": False,
            }

            if not run["execute_mock"] or (run.get("autonomous") and not autonomy.enabled()):
                _step(
                    run, 6, "waiting",
                    "Authenticated officer must explicitly authorize mock execution.",
                    started=started, input_summary=active_input,
                    output_summary={**active_output, "reason": "officer_authorization_required"},
                )
                return _finish(
                    path, run,
                    "review" if d.run.status == "matches" or not all((memory_ok, dup_ok, predict_ok)) else "completed",
                    "Advisory analysis complete; no mock actions executed.",
                )

            if not all((memory_ok, dup_ok, predict_ok)):
                _step(
                    run, 6, "blocked", "Required analysis did not complete successfully.",
                    started=started, input_summary=active_input,
                    output_summary={**active_output, "reason": "required_analysis_incomplete"},
                )
                return _finish(path, run, "review", "Mock action blocked; inspect the failed or restricted stages.")

            if d.run.status == "matches":
                _step(
                    run, 6, "blocked", "Review duplicate candidates before executing mock resolution.",
                    started=started, input_summary=active_input,
                    output_summary={**active_output, "reason": "duplicate_review_required"},
                )
                return _finish(path, run, "review", "Duplicate review required. Confirm the group or verify separate incidents.")

            policy_consistent = not any(x.policy_run_id != p.run_id for x in (r.run, d.run, f.run))
            active_input["policy_snapshot_consistent"] = policy_consistent
            if not policy_consistent:
                _step(
                    run, 6, "blocked", "Policy changed during analysis. Rerun against current policy.",
                    started=started, input_summary=active_input,
                    output_summary={**active_output, "reason": "policy_changed"},
                )
                return _finish(path, run, "review", "Policy changed during analysis.")

            if run.get("autonomous"):
                active_input["mock_action_mode"]="autonomous"
                active_output["mock_execution_attempted"]=True
                result=actions.execute(
                    path,t,ActionRequest(action="assign"),
                    expected_policy_run_id=p.run_id,autonomous=True,
                )
                blocked=any(x.status=="blocked" for x in result.runs)
                order=result.state.shared_order if result.state.representative_id and result.state.representative_id!=t else result.state.order
                confirmed=result.state.ticket_status=="Awaiting confirmation"
                active_output.update(execution_gate_blocked=blocked,citizen_confirmation_required=confirmed)
                if order:
                    active_output["mock_work_order_state"]=order.state
                if confirmed and not blocked:
                    message="Simulated completion recorded automatically; independent citizen verification required."
                elif blocked:
                    message="Autonomous action paused. "+result.runs[-1].decision
                    active_output["reason"]="execution_gate_blocked"
                else:
                    message="Mock work order assigned automatically. "+result.state.message
                    if not confirmed:
                        message+=" Required evidence, department tasks or review must be satisfied before completion."
                    active_output["reason"]="completion_gate_pending"
                _step(run,6,"blocked" if blocked else "complete" if confirmed else "waiting",message,
                      started=started,refs=[x.run_id for x in result.runs],
                      input_summary=active_input,output_summary=active_output)
                return _finish(path,run,"completed" if confirmed and not blocked else "review",message)

            s = actions.state(path, t)
            for field in ("evidence_required","evidence_approved"):
                value=getattr(s,field,None)
                if type(value) is bool:
                    active_input[field]=value
            if s.representative_id and s.representative_id != t:
                action = "apply_shared"
            else:
                action = "automate"
            active_input["mock_action_mode"] = action
            request = ActionRequest(action=action, confirm=True, duplicate_reviewed_as_separate=False)
            active_output["mock_execution_attempted"] = True

            result = actions.execute(
                path, t, request,
                expected_policy_run_id=p.run_id,
            )
            blocked = any(x.status == "blocked" for x in result.runs)
            active_output["execution_gate_blocked"] = blocked
            if blocked:
                active_output["reason"] = "execution_gate_blocked"
            else:
                final_state = getattr(result, "state", None)
                if final_state is not None:
                    active_output["citizen_confirmation_required"] = (
                        final_state.ticket_status == "Awaiting confirmation"
                    )
                    order = final_state.shared_order if action == "apply_shared" else final_state.order
                    if order is not None and order.state in ("assigned", "completed", "cancelled"):
                        active_output["mock_work_order_state"] = order.state
            _step(
                run, 6, "blocked" if blocked else "complete",
                "Current execution gate blocked the action."
                if blocked else "Mock completion recorded; independent citizen verification required.",
                started=started, refs=[x.run_id for x in result.runs],
                input_summary=active_input, output_summary=active_output,
            )
            return _finish(
                path, run, "review" if blocked else "completed",
                "Mock action blocked; review the case." if blocked
                else "Awaiting citizen verification. No live department contacted.",
            )
        except Exception:
            _record_unfinished(
                run, first_status="error", reason="workflow_error",
                active_agent=active_agent, started=started,
                input_summary=active_input, output_summary=active_output,
            )
            return _finish(path, run, "error", "Workflow interrupted. Inspect individual agent records before retrying.")
    finally:
        LOCK.release()


def overview(path):
    with transaction(path) as db:
        rows=db.execute("SELECT payload,export_state FROM workflow_runs ORDER BY queued_at DESC LIMIT 100").fetchall()
        counts={r["state"]:r["n"] for r in db.execute("SELECT state,COUNT(*) n FROM workflow_runs GROUP BY state")}
    return {"autonomous_mock_enabled":autonomy.enabled(),"counts":counts,"runs":[{**json.loads(r["payload"]),"export_state":r["export_state"]} for r in rows]}

def latest(path,ticket_id):
    grievances.get(path,ticket_id)
    with transaction(path) as db:
        r=db.execute("SELECT payload,export_state FROM workflow_runs WHERE ticket=? ORDER BY queued_at DESC LIMIT 1",(ticket_id,)).fetchone()
    return {**json.loads(r["payload"]),"export_state":r["export_state"]} if r else None
