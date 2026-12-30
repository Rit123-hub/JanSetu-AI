import logging
from backend.services import tasks
from fastapi import APIRouter, HTTPException, Request, Response
from fastapi.responses import JSONResponse
from backend.schemas.grievance import Complaint, Decision, QueueItem, Ticket, TicketSubmission
from backend.services import grievances, policy, live_policy, submissions
from pydantic import BaseModel, ConfigDict, Field, JsonValue
from backend.core import security, input_guard, citizen_auth
from backend.services import security_audit
from backend.workflows import orchestrator

router = APIRouter(prefix="/api", tags=["Grievances"])

@router.post("/tickets", status_code=201, response_model=Ticket)
def create(data: TicketSubmission, request: Request, response: Response):
    path=request.app.state.database
    account=citizen_auth.active(request)
    if request.cookies.get(citizen_auth.COOKIE) and not account:
        raise HTTPException(401,"Citizen session expired. Sign in again before submitting.")
    user_id=account["id"] if account else None
    key=request.headers.get("Idempotency-Key")
    if key is not None:
        try:
            ticket,fresh=submissions.register(path,data,key,issue_code=request.app.state.enforce_auth,worker_enabled=request.app.state.worker_enabled,user_id=user_id)
        except submissions.Conflict as exc:raise HTTPException(409,str(exc)) from None
        except submissions.RetryLater as exc:raise HTTPException(503,str(exc),headers={"Retry-After":"5"}) from None
        except (ValueError,live_policy.UpdateError) as exc:
            raise HTTPException(422,"Invalid submission key or required field. Check the report before retrying.") from None
        if ticket is None:
            return JSONResponse({"pending":True,"message":"Registration is in progress; retry the same submission."},status_code=202,headers={"Retry-After":"5"})
        response.status_code=201 if fresh else 200
        return {**policy.public_ticket(path,ticket),"account_owned":bool(user_id)}
    try: ticket=grievances.create(path, data,issue_code=request.app.state.enforce_auth,user_id=user_id)
    except live_policy.UpdateError as exc: raise HTTPException(422,str(exc)) from None
    policy.assess(path,ticket["id"],data.policy_consent)
    try:tasks.auto_plan(path,ticket["id"])
    except Exception as exc:logging.getLogger("jansetu.tasks").warning("Task planning failed: %s",type(exc).__name__)
    if request.app.state.worker_enabled:
        try:orchestrator.enqueue(path,ticket["id"],source="citizen_submission")
        except orchestrator.Conflict:pass
    return {**policy.public_ticket(path,ticket),"account_owned":bool(user_id)}

@router.get("/queue", response_model=list[QueueItem])
def queue(request: Request):
    path=request.app.state.database
    return policy.public_queue(path,grievances.queue(path))

@router.get("/tickets/{ticket_id}", response_model=Ticket)
def track(ticket_id: str, request: Request):
    try:
        path=request.app.state.database
        owned=security.require_tracking(request,ticket_id)
        return {**policy.public_ticket(path,grievances.get(path,ticket_id)),"account_owned":owned}
    except grievances.MissingTicket as exc:
        raise HTTPException(404, str(exc)) from exc

@router.post("/tickets/{ticket_id}/decisions", response_model=Ticket)
def decide(ticket_id: str, data: Decision, request: Request):
    try:
        path=request.app.state.database
        if data.action=="resolve":security.require_officer(request)
        else:security.verify_citizen(request,ticket_id,data.verification_code)
        if policy.is_restricted(path,ticket_id):
            raise HTTPException(403,"Restricted case requires an authorized human review workflow; this local demo cannot process its resolution.")
        if data.action=="reopen" and request.app.state.enforce_auth and data.resolution_anchor is None:
            raise HTTPException(409,"Reload the case before disputing the current resolution.")
        return {**policy.public_ticket(path,grievances.decide(path,ticket_id,data)),"account_owned":security.require_tracking(request,ticket_id)}
    except grievances.MissingTicket as exc:
        raise HTTPException(404, str(exc)) from exc
    except grievances.RestrictedCase as exc:
        raise HTTPException(403, str(exc)) from exc
    except grievances.InvalidTransition as exc:
        raise HTTPException(409, str(exc)) from exc
    except grievances.ResolutionNoteRequired as exc:
        raise HTTPException(422, str(exc)) from exc

@router.get("/overview")
def overview(request: Request):
    path=request.app.state.database
    result=grievances.overview(path)
    result["tickets"]=policy.public_queue(path,result["tickets"])
    return result

@router.get("/audit")
def audit(request: Request):
    return grievances.audit_feed(request.app.state.database)

@router.post("/demo/seed")
def seed(request: Request):
    return grievances.seed_demo(request.app.state.database)

@router.post("/intake/preview")
def preview(data: Complaint, request: Request):
    from backend.agents.intake_preview import preview as make_preview
    screens = [input_guard.screen(data.complaint), input_guard.screen(data.locality)]
    security_audit.add(request.app.state.database, "intake_preview",
                       {r for s in screens for r in s.reasons}, private=any(s.private for s in screens))
    return make_preview(data)

@router.get("/tickets/{ticket_id}/progress")
def progress(ticket_id:str,request:Request):
    security.require_tracking(request,ticket_id)
    try:
        path=request.app.state.database
        r=orchestrator.latest(path,ticket_id)
        if policy.is_restricted(path,ticket_id):
            return {"state":"review","message":"Protected case requires human review."}
        if not r:return {"state":"pending","message":"Waiting for officer review."}
        return {"state":r["state"],"message":{
            "queued":"Your case is queued for local analysis.",
            "running":"Local analysis in progress.",
            "completed":"Analysis recorded. Follow your case status for the next update.",
            "review":"Officer review required before further action.",
            "error":"Analysis requires officer attention.",
            "interrupted":"Analysis requires officer attention."
        }.get(r["state"],"Waiting for review.")}
    except grievances.MissingTicket:raise HTTPException(404,"Tracking ID not found") from None


@router.get("/tickets/{ticket_id}/department-tasks")
def department_tasks(ticket_id:str,request:Request):
    """Citizen-safe task list: no owners, notes or transfer history."""
    path=request.app.state.database
    security.require_tracking(request,ticket_id)
    try:
        if policy.is_restricted(path,ticket_id):return {"tasks":[]}
        found=tasks.view(path,ticket_id)["tasks"]
    except grievances.MissingTicket:raise HTTPException(404,"Tracking ID not found") from None
    return {"tasks":[{k:t[k] for k in ("title","department","state","deadline","waiting_on")} for t in found]}

class PolicyDetails(BaseModel):
    model_config=ConfigDict(extra="forbid")
    taluka:str|None=Field(default=None,max_length=80)
    answers:dict[str,JsonValue]=Field(default_factory=dict,max_length=30)
    verification_code:str=Field(default="",max_length=128,repr=False)

@router.post("/tickets/{ticket_id}/policy-details",response_model=Ticket)
def update_policy_details(ticket_id:str,data:PolicyDetails,request:Request):
    if not security.active_session(request):
        security.verify_citizen(request,ticket_id,data.verification_code)
    try:
        path=request.app.state.database
        live_policy.details(path,ticket_id,data.taluka,data.answers)
        return {**policy.public_ticket(path,grievances.get(path,ticket_id)),"account_owned":security.require_tracking(request,ticket_id)}
    except live_policy.UpdateError as exc:
        raise HTTPException(422,str(exc)) from None
