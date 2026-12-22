from typing import Literal
from pydantic import BaseModel, Field


class PredictionRun(BaseModel):
    run_id: str
    ticket_id: str
    actor: Literal["AI_SYSTEM"] = "AI_SYSTEM"
    timestamp: str
    model: str
    status: Literal["predicted","deadline_only","blocked","withheld"]
    policy_run_id: str | None = None
    policy_confidence: float | None = None
    model_fingerprint: str | None = None
    model_trained_at: str | None = None
    predicted_total_days: float | None = Field(default=None,ge=0)
    breach_score: float | None = Field(default=None,ge=0,le=1)
    alert_band: str | None = None
    demo_due_at: str | None = None
    remaining_hours_at_run: float | None = None
    risk_threshold: float = .70
    decision: str
    latency_ms: int = Field(ge=0)


class Forecast(BaseModel):
    ticket_id: str
    status: str
    category_id: str
    priority: str
    department: str
    submitted_at: str
    due_at: str
    sla_days: int
    elapsed_days: float
    remaining_hours: float
    band: Literal["overdue","due_soon","high_risk","monitor","unscored"]
    predicted_total_days: float | None = None
    breach_score: float | None = None
    run_id: str | None = None
    evaluated_at: str | None = None
    reason: str
    recommendation: str


class PredictionResult(BaseModel):
    run: PredictionRun
    forecast: Forecast | None = None
