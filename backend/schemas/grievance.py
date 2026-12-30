from typing import Annotated, Literal
from pydantic import BaseModel, ConfigDict, Field, StringConstraints, StrictBool, JsonValue
from backend.schemas.policy import PolicyDecision

Status = Literal["Awaiting review", "Awaiting confirmation", "Closed", "Reopened"]

class Complaint(BaseModel):
    model_config = ConfigDict(extra="forbid")
    locality: Annotated[str, StringConstraints(strip_whitespace=True, min_length=2, max_length=120)]
    complaint: Annotated[str, StringConstraints(strip_whitespace=True, min_length=5, max_length=2000)]

class TicketSubmission(Complaint):
    policy_consent: StrictBool = False
    taluka: str | None = Field(default=None, max_length=80)
    answers: dict[str, JsonValue] = Field(default_factory=dict, max_length=30)

class Decision(BaseModel):
    model_config = ConfigDict(extra="forbid")
    action: Literal["resolve", "confirm", "reopen"]
    note: str = Field(default="", max_length=500)
    verification_code: str = Field(default="",max_length=128,repr=False)
    resolution_anchor: int | None = Field(default=None,gt=0)

class Event(BaseModel):
    actor: str
    note: str
    created: str

class QueueItem(BaseModel):
    id: str
    locality: str
    status: Status

class SecurityNotice(BaseModel):
    instructions_blocked: bool = False
    private_details_masked: bool = False

class CitizenFollowup(BaseModel):
    kind: Literal["missing_details","confirmation"]
    waiting_since: str
    reminders: int = Field(ge=0,le=2)
    last_reminder: str | None = None
    attention_required: bool

class Ticket(QueueItem):
    complaint: str
    events: list[Event]
    policy: PolicyDecision | None = None
    security_notice: SecurityNotice = Field(default_factory=SecurityNotice)
    verification_code: str | None = Field(default=None,repr=False)
    followup: CitizenFollowup | None = None
    resolution_anchor: int | None = None
    responsibility: dict | None = None
    account_owned: bool = False
