from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field
from backend.core import security
from backend.services import accountability, grievances

router=APIRouter(prefix="/api/accountability",tags=["Case accountability"])


class Advance(BaseModel):
    model_config=ConfigDict(extra="forbid")
    deadline_revision: int = Field(ge=0)


def _call(request,fn,*args):
    security.require_officer(request)
    try:
        return fn(request.app.state.database,*args)
    except accountability.Conflict as exc:
        raise HTTPException(409,str(exc)) from None
    except grievances.MissingTicket as exc:
        raise HTTPException(404,str(exc)) from None
    except grievances.RestrictedCase as exc:
        raise HTTPException(403,str(exc)) from None


@router.get("")
def overview(request:Request):
    return _call(request,accountability.overview)


@router.get("/tickets/{ticket_id}")
def detail(ticket_id:str,request:Request):
    return _call(request,accountability.detail,ticket_id)


@router.post("/check")
def check(request:Request):
    return _call(request,accountability.cycle)


@router.post("/demo",status_code=201)
def demo(request:Request):
    return _call(request,accountability.demo)


@router.post("/demo/{ticket_id}/advance")
def advance(ticket_id:str,data:Advance,request:Request):
    return _call(request,accountability.advance_demo,ticket_id,data.deadline_revision)


@router.post("/notifications/{seq}/ack")
def acknowledge(seq:int,request:Request):
    return _call(request,accountability.acknowledge,seq)
