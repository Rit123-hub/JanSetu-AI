from fastapi import APIRouter, HTTPException, Request
from backend.schemas.memory import MemoryRequest, MemoryResult
from backend.services import memory, grievances

router = APIRouter(prefix="/api/memory", tags=["Case memory"])

@router.get("/status")
def status(request: Request):
    return memory.status(request.app.state.database)

@router.get("/runs")
def runs(request: Request):
    return memory.audit_runs(request.app.state.database)

@router.post("/tickets/{ticket_id}", response_model=MemoryResult)
def retrieve(ticket_id: str, data: MemoryRequest, request: Request):
    try:
        return memory.run(request.app.state.database, ticket_id, data.generate_brief)
    except grievances.MissingTicket:
        raise HTTPException(404, "Tracking ID not found") from None
