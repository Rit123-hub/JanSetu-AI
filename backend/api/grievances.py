from fastapi import APIRouter, HTTPException, Request
from backend.schemas.grievance import Complaint, Decision, QueueItem, Ticket, TicketSubmission
from backend.services import grievances, policy

router = APIRouter(prefix="/api", tags=["Grievances"])

@router.post("/tickets", status_code=201, response_model=Ticket)
def create(data: TicketSubmission, request: Request):
    path=request.app.state.database
    ticket=grievances.create(path, data)
    policy.assess(path,ticket["id"],data.policy_consent)
    return policy.public_ticket(path,ticket)

@router.get("/queue", response_model=list[QueueItem])
def queue(request: Request):
    path=request.app.state.database
    return policy.public_queue(path,grievances.queue(path))

@router.get("/tickets/{ticket_id}", response_model=Ticket)
def track(ticket_id: str, request: Request):
    try:
        path=request.app.state.database
        return policy.public_ticket(path,grievances.get(path,ticket_id))
    except grievances.MissingTicket as exc:
        raise HTTPException(404, str(exc)) from exc

@router.post("/tickets/{ticket_id}/decisions", response_model=Ticket)
def decide(ticket_id: str, data: Decision, request: Request):
    try:
        path=request.app.state.database
        if policy.is_restricted(path,ticket_id):
            raise HTTPException(403,"Restricted case requires an authorized human review workflow; this local demo cannot process its resolution.")
        return policy.public_ticket(path,grievances.decide(path,ticket_id,data))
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
def preview(data: Complaint):
    from backend.agents.intake_preview import preview as make_preview
    return make_preview(data)
