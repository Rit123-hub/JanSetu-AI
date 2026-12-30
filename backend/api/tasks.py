from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field
from typing import Literal
from backend.core import security
from backend.services import tasks, grievances

router = APIRouter(prefix="/api/tasks", tags=["Department tasks"])

class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")

class Assignment(Strict):
    department: str = Field(min_length=2, max_length=80)
    owner: str = Field(min_length=2, max_length=80)

class NewTask(Assignment):
    title: str = Field(min_length=3, max_length=160)
    deadline: str = Field(max_length=10)
    depends_on: list[str] = Field(default_factory=list, max_length=20)
    required: bool = True

class Update(Strict):
    action: Literal["start", "progress", "complete"]
    note: str = Field(default="", max_length=500)

class Transfer(Assignment):
    reason: str = Field(min_length=5, max_length=500)

class SeniorDecision(Assignment):
    deadline: str = Field(max_length=10)
    decision: str = Field(min_length=10, max_length=500)

def run(request, fn, *args, **kwargs):
    security.require_officer(request)
    try:
        return fn(request.app.state.database, *args, **kwargs)
    except grievances.MissingTicket as exc:
        raise HTTPException(404, str(exc)) from None
    except grievances.InvalidTransition as exc:
        raise HTTPException(409, str(exc)) from None

@router.get("/alerts")
def alerts(request: Request):
    return run(request, tasks.alerts)

@router.get("/departments")
def departments(request: Request):
    return run(request, tasks.departments)

@router.post("/tickets/{ticket_id}/auto")
def auto(ticket_id: str, request: Request):
    return run(request, tasks.auto_plan, ticket_id)

@router.post("/board")
def board(request: Request):
    return run(request, tasks.board)

@router.post("/demo", status_code=201)
def demo(request: Request):
    return run(request, tasks.seed_demo)

@router.get("/tickets/{ticket_id}")
def view(ticket_id: str, request: Request):
    return run(request, tasks.view, ticket_id)

@router.post("/tickets/{ticket_id}", status_code=201)
def add(ticket_id: str, data: NewTask, request: Request):
    return run(request, tasks.add, ticket_id, **data.model_dump())

@router.post("/{task_id}/update")
def update(task_id: str, data: Update, request: Request):
    return run(request, tasks.update, task_id, data.action, data.note)

@router.post("/{task_id}/transfer")
def transfer(task_id: str, data: Transfer, request: Request):
    return run(request, tasks.transfer, task_id, **data.model_dump())

@router.post("/{task_id}/senior-decision")
def senior(task_id: str, data: SeniorDecision, request: Request):
    return run(request, tasks.resolve_escalation, task_id, **data.model_dump())
