from typing import Literal
from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field
from backend.core import security
from backend.services import followups, notifications

router=APIRouter(prefix="/api/followups",tags=["Citizen follow-up"])


@router.get("/overview")
def overview(request:Request):
    security.require_officer(request)
    return followups.overview(request.app.state.database)


@router.post("/check")
def check(request:Request):
    security.require_officer(request)
    result=followups.cycle(request.app.state.database)
    return {**result,**followups.overview(request.app.state.database)}


# A citizen may manage reminders only by proving possession of their private code.
citizen_router=APIRouter(prefix="/api",tags=["Citizen notification preferences"])


class NotificationPreferences(BaseModel):
    model_config=ConfigDict(extra="forbid")
    action:Literal["read","save","disable"]
    channels:list[Literal["sms","email"]]=Field(default_factory=list,max_length=2)
    consent:bool=False
    expected_mode:Literal["demo","live","off",""]=""
    email:str=Field(default="",max_length=254,repr=False)
    phone:str=Field(default="",max_length=20,repr=False)
    verification_code:str=Field(default="",max_length=128,repr=False)


@citizen_router.get("/notifications/config")
def notification_config():
    return notifications.config()


@citizen_router.post("/tickets/{ticket_id}/notification-preferences")
def notification_preferences(ticket_id:str,data:NotificationPreferences,request:Request):
    security.verify_citizen(request,ticket_id,data.verification_code)
    try:
        return notifications.preferences(request.app.state.database,ticket_id,action=data.action,
            channels=data.channels,consent=data.consent,expected_mode=data.expected_mode,
            email=data.email,phone=data.phone)
    except notifications.PreferenceError as exc:
        raise HTTPException(422,str(exc)) from None
