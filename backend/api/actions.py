from fastapi import APIRouter,HTTPException,Request
from backend.schemas.action import ActionRequest,ActionState,ActionResult
from backend.services import actions,grievances

router=APIRouter(prefix="/api/actions",tags=["Mock action execution"])

@router.get("/overview")
def overview(request:Request):
    return actions.overview(request.app.state.database)

@router.get("/audit")
def audit(request:Request):
    return actions.audit(request.app.state.database)

@router.get("/tickets/{ticket_id}",response_model=ActionState)
def state(ticket_id:str,request:Request):
    try:return actions.state(request.app.state.database,ticket_id)
    except grievances.MissingTicket:raise HTTPException(404,"Tracking ID not found") from None

@router.post("/tickets/{ticket_id}/execute",response_model=ActionResult)
def execute(ticket_id:str,data:ActionRequest,request:Request):
    try:return actions.execute(request.app.state.database,ticket_id,data)
    except grievances.MissingTicket:raise HTTPException(404,"Tracking ID not found") from None
