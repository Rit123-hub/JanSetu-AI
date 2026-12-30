from typing import Literal
from pydantic import BaseModel, ConfigDict, Field, StrictBool

class DuplicateCandidate(BaseModel):
    ticket_id: str
    policy_run_id: str
    semantic: float = Field(ge=-1, le=1)
    locality: float = Field(ge=0, le=1)
    temporal: float = Field(ge=0, le=1)
    gap_hours: float = Field(ge=0)
    score: float = Field(ge=0, le=1)

class DuplicateRun(BaseModel):
    run_id: str
    ticket_id: str
    actor: Literal["AI_SYSTEM"] = "AI_SYSTEM"
    timestamp: str
    model: str
    policy_run_id: str | None = None
    policy_confidence: float | None = None
    dataset_fingerprint: str | None = None
    status: Literal["grouped", "matches", "no_match", "blocked", "error"]
    criteria: dict = Field(default_factory=dict)
    compared: int = Field(ge=0)
    prefiltered: int = Field(ge=0)
    candidates: list[DuplicateCandidate] = Field(default_factory=list)
    decision: str
    latency_ms: int = Field(ge=0)

class CandidateView(DuplicateCandidate):
    complaint: str
    broad_locality: str
    submitted_at: str
    status: str

class ScanResult(BaseModel):
    run: DuplicateRun
    candidates: list[CandidateView]

class ConfirmGroup(BaseModel):
    model_config = ConfigDict(extra="forbid")
    run_id: str = Field(min_length=5, max_length=100)
    candidate_id: str = Field(min_length=5, max_length=100)
    confirm: StrictBool = False

class ConfirmDissolve(BaseModel):
    model_config = ConfigDict(extra="forbid")
    confirm: StrictBool = False

class GroupMember(BaseModel):
    ticket_id: str
    status: str
    locality: str
    submitted_at: str

class IncidentGroup(BaseModel):
    group_id: str
    representative_id: str
    category_id: str
    created_at: str
    members: list[GroupMember]
    review_required: bool = False

class GroupAction(BaseModel):
    event_id: str
    group_id: str
    action: Literal["created", "member_added", "dissolved"]
    actor: Literal["AI_SYSTEM","Officer (simulated)"] = "Officer (simulated)"
    timestamp: str
    match_score: float | None = None
    source_run_id: str | None = None
    involved_ids: list[str] = Field(default_factory=list)
