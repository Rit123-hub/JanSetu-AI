"""Officer-only follow-up queue (not in the public route allowlist)."""
from fastapi import APIRouter, HTTPException, Request
from backend.services import followups, grievances

router = APIRouter(prefix="/api/followups")

@router.get("")
def queue(request: Request):
    return followups.view(request.app.state.database)

@router.post("/demo")
def demo(request: Request):
    return followups.seed_demo(request.app.state.database)

@router.post("/{ticket_id}/advance")
def advance(ticket_id: str, request: Request):
    try:
        return followups.advance(request.app.state.database, ticket_id)
    except grievances.MissingTicket as exc:
        raise HTTPException(404, str(exc)) from None
