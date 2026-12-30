from typing import Literal

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field

from backend.core import security
from backend.services import hotspots

router = APIRouter(prefix="/api/hotspots", tags=["Recurring hotspots"])


class Review(BaseModel):
    model_config = ConfigDict(extra="forbid")
    key: str = Field(max_length=200)
    signature: str = Field(max_length=32)
    decision: Literal["approved", "dismissed"]
    note: str = Field(default="", max_length=500)


@router.get("")
def overview(request: Request):
    security.require_officer(request)
    return hotspots.overview(request.app.state.database)


@router.post("/demo")
def demo(request: Request):
    security.require_officer(request)
    return hotspots.seed_demo(request.app.state.database)


@router.post("/review")
def review(data: Review, request: Request):
    security.require_officer(request)
    try:
        return hotspots.review(request.app.state.database, **data.model_dump())
    except hotspots.StaleProposal as exc:
        raise HTTPException(409, str(exc)) from None
