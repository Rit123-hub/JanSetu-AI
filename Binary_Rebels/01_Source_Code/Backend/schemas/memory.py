from typing import Literal
from pydantic import BaseModel, ConfigDict, Field, StrictBool


class MemoryRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    generate_brief: StrictBool = False


class GroundedBrief(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    summary: str = Field(min_length=5, max_length=800)
    citations: list[str] = Field(min_length=1, max_length=5)


class Evidence(BaseModel):
    grievance_id: str
    category_id: str
    subcategory: str
    complaint: str
    status: str
    resolution: str
    resolution_actor: str
    resolution_days: int | None
    citizen_feedback: str
    similarity: float = Field(ge=-1, le=1)


class MatchRef(BaseModel):
    grievance_id: str
    similarity: float = Field(ge=-1, le=1)


class MemoryRun(BaseModel):
    run_id: str
    ticket_id: str
    actor: Literal["AI_SYSTEM"] = "AI_SYSTEM"
    timestamp: str
    model: str
    search_engine: str | None = None
    status: Literal["success", "no_match", "blocked", "error"]
    policy_run_id: str | None = None
    policy_confidence: float | None = None
    threshold: float
    top_k: int
    matches: list[MatchRef] = Field(default_factory=list)
    brief_status: Literal["not_requested", "generated", "unavailable", "no_resolved_evidence", "blocked"] = "not_requested"
    brief_model: str | None = None
    quarantined_records: int = Field(default=0, ge=0)
    decision: str
    latency_ms: int = Field(ge=0)


class MemoryResult(BaseModel):
    run: MemoryRun
    evidence: list[Evidence]
    brief: GroundedBrief | None = None
