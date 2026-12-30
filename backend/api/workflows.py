from fastapi import APIRouter,Request,HTTPException
from pydantic import BaseModel,ConfigDict,StrictBool
from backend.workflows import orchestrator,monitor,autonomy
from backend.services import grievances
from backend.observability import langfuse

router=APIRouter(prefix="/api/workflows",tags=["Six-agent orchestration"])
class RunRequest(BaseModel):
    model_config=ConfigDict(extra="forbid")
    execute_mock:StrictBool=False
    confirm_mock:StrictBool=False
    autonomous:StrictBool=False

@router.get("/overview")
def overview(request:Request):
    return orchestrator.overview(request.app.state.database)

@router.get("/monitor")
def monitoring(request:Request):
    return {**monitor.overview(request.app.state.database),"worker_enabled":request.app.state.worker_enabled}

@router.get("/tickets/{ticket_id}")
def latest(ticket_id:str,request:Request):
    try:return orchestrator.latest(request.app.state.database,ticket_id)
    except grievances.MissingTicket:raise HTTPException(404,"Tracking ID not found") from None

@router.post("/tickets/{ticket_id}",status_code=202)
def enqueue(ticket_id:str,data:RunRequest,request:Request):
    from backend.core import security
    security.require_officer(request)
    if data.autonomous and (data.execute_mock or data.confirm_mock or not autonomy.enabled()):
        raise HTTPException(400,"Autonomous mode must be enabled by the server owner; select one execution mode.")
    if data.execute_mock and not data.confirm_mock:raise HTTPException(400,"Explicit mock execution confirmation required.")
    try:return orchestrator.enqueue(request.app.state.database,ticket_id,execute_mock=data.execute_mock,autonomous=data.autonomous)
    except grievances.MissingTicket:raise HTTPException(404,"Tracking ID not found") from None
    except orchestrator.Conflict as exc:raise HTTPException(409,str(exc)) from None

@router.post("/retry-export")
def retry_export(request:Request):
    return langfuse.retry_failed(request.app.state.database)
