from fastapi import APIRouter, HTTPException, Request
from backend.schemas.grievance import Complaint, Decision, QueueItem, Ticket
from backend.services import grievances

router = APIRouter(prefix="/api", tags=["Grievances"])

@router.post("/tickets", status_code=201, response_model=Ticket)
def create(data: Complaint, request: Request):
    return grievances.create(request.app.state.database, data)

@router.get("/queue", response_model=list[QueueItem])
def queue(request: Request):
    return grievances.queue(request.app.state.database)

@router.get("/tickets/{ticket_id}", response_model=Ticket)
def track(ticket_id: str, request: Request):
    try:
        return grievances.get(request.app.state.database, ticket_id)
    except grievances.MissingTicket as exc:
        raise HTTPException(404, str(exc)) from exc

@router.post("/tickets/{ticket_id}/decisions", response_model=Ticket)
def decide(ticket_id: str, data: Decision, request: Request):
    try:
        return grievances.decide(request.app.state.database, ticket_id, data)
    except grievances.MissingTicket as exc:
        raise HTTPException(404, str(exc)) from exc
    except grievances.InvalidTransition as exc:
        raise HTTPException(409, str(exc)) from exc
    except grievances.ResolutionNoteRequired as exc:
        raise HTTPException(422, str(exc)) from exc

@router.get("/overview")
def overview(request: Request):
    return grievances.overview(request.app.state.database)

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
