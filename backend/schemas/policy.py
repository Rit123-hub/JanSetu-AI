from typing import Literal
from pydantic import BaseModel, ConfigDict, Field, StrictBool

class CategoryRule(BaseModel):
    category_id: str
    category: str
    subcategory: str
    responsible_department_id: str
    responsible_department: str
    default_assignee: str
    sla_days: int = Field(gt=0)
    sensitive: bool
    identity_hiding: bool
    default_priority: Literal["LOW","MEDIUM","HIGH","CRITICAL"]
    auto_resolution_allowed: bool
    policy_note: str

class Classification(BaseModel):
    model_config = ConfigDict(extra="forbid",str_strip_whitespace=True,allow_inf_nan=False)
    category_id: str = Field(min_length=1,max_length=80)
    confidence: float = Field(ge=0,le=1)
    possible_sensitive: StrictBool

class PolicyDecision(BaseModel):
    run_id: str
    ticket_id: str
    actor: Literal["AI_SYSTEM"] = "AI_SYSTEM"
    model: str
    confidence: float | None
    timestamp: str
    decision: Literal["Eligible for automated workflow","Human review required","Restricted human review"]
    category: CategoryRule | None
    retained_category_id: str | None = None
    restricted: bool
    eligible: bool
    rule_codes: list[str]
    reasoning: str
    latency_ms: int
    policy_version: str = "V1"
    taluka: str | None = None
    due_at: str | None = None
    missing_fields: list[dict] = Field(default_factory=list)
    evidence_mode: Literal["original","before_after","officer_note"] = "original"
    escalation_hours: tuple[int,int] = (24,12)

class PolicyConsent(BaseModel):
    model_config = ConfigDict(extra="forbid")
    consent: StrictBool = False
