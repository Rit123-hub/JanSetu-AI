from fastapi import APIRouter, HTTPException, Request
from backend.schemas.duplicate import ConfirmGroup, ConfirmDissolve, ScanResult, IncidentGroup, GroupAction
from backend.services import duplicates, grievances, datasets

router=APIRouter(prefix="/api/duplicates",tags=["Duplicate incidents"])

def db(request):
    return request.app.state.database

@router.get("/status")
def status(request:Request):
    return duplicates.status(db(request))

@router.get("/alerts")
def alerts(request:Request):
    return duplicates.alerts(db(request))

@router.get("/groups")
def groups(request:Request):
    return duplicates.list_groups(db(request))

@router.get("/audit")
def audit(request:Request):
    return duplicates.audit(db(request))

@router.post("/tickets/{ticket_id}/scan",response_model=ScanResult)
def scan(ticket_id:str,request:Request):
    try:
        return duplicates.scan(db(request),ticket_id)
    except grievances.MissingTicket:
        raise HTTPException(404,"Tracking ID not found") from None

@router.post("/tickets/{ticket_id}/confirm",response_model=IncidentGroup)
def confirm(ticket_id:str,data:ConfirmGroup,request:Request):
    try:
        return duplicates.confirm(db(request),ticket_id,data)
    except duplicates.Conflict as exc:
        raise HTTPException(409,str(exc)) from None
    except datasets.DatasetError:
        raise HTTPException(503,"Category master unavailable; grouping blocked.") from None

@router.post("/groups/{group_id}/dissolve",response_model=GroupAction)
def dissolve(group_id:str,data:ConfirmDissolve,request:Request):
    try:
        return duplicates.dissolve(db(request),group_id,data.confirm)
    except duplicates.Conflict as exc:
        raise HTTPException(409,str(exc)) from None
    except datasets.DatasetError:
        raise HTTPException(503,"Category master unavailable; grouping blocked.") from None
