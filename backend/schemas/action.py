from typing import Literal
from pydantic import BaseModel,ConfigDict,StrictBool,Field

class ActionRequest(BaseModel):
    model_config=ConfigDict(extra="forbid")
    action:Literal["assign","complete","automate","apply_shared","escalate","cancel"]
    confirm:StrictBool=False
    duplicate_reviewed_as_separate:StrictBool=False

class MockReceipt(BaseModel):
    receipt_id:str
    tool:str
    channel:str
    status:Literal["SIMULATED_OK"]="SIMULATED_OK"
    timestamp:str

class WorkOrder(BaseModel):
    order_id:str
    ticket_id:str
    incident_id:str|None=None
    category_id:str
    department_id:str
    department_name:str
    assignee:str
    priority:str
    sla_days:int
    mock_channel:str
    due_at:str
    policy_run_id:str
    plan_signature:str
    state:Literal["assigned","completed","cancelled"]
    created_at:str
    updated_at:str
    assignment_receipt:MockReceipt
    completion_receipt:MockReceipt|None=None

class Escalation(BaseModel):
    escalation_id:str
    ticket_id:str
    policy_run_id:str
    band:Literal["overdue","due_soon","high_risk"]
    priority:str
    created_at:str
    receipt:MockReceipt

class ActionRun(BaseModel):
    run_id:str
    ticket_id:str
    actor:Literal["AI_SYSTEM"]="AI_SYSTEM"
    model:str
    timestamp:str
    action:str
    status:Literal["success","blocked","reused","withheld"]
    policy_run_id:str|None=None
    policy_confidence:float|None=None
    order_id:str|None=None
    incident_id:str|None=None
    escalation_id:str|None=None
    receipt_id:str|None=None
    tool:str
    rule_codes:list[str]=Field(default_factory=list)
    decision:str
    latency_ms:int

class ActionState(BaseModel):
    ticket_id:str
    ticket_status:str
    eligible:bool
    message:str
    pending_duplicate_review:bool=False
    evidence_required:bool=False
    evidence_approved:bool=False
    evidence_status:str="not_required"
    allowed_actions:list[str]=Field(default_factory=list)
    order:WorkOrder|None=None
    shared_order:WorkOrder|None=None
    incident_id:str|None=None
    representative_id:str|None=None
    escalation:Escalation|None=None

class ActionResult(BaseModel):
    runs:list[ActionRun]
    state:ActionState
