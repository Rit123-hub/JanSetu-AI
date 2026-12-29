from typing import Annotated, Literal
from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

Language = Literal["en", "hi", "mr"]
Text = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=2000)]

class ChatMessage(BaseModel):
    model_config = ConfigDict(extra="forbid")
    role: Literal["user", "assistant"]
    text: Text

class IntakeRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    language: Language = "en"
    consent: bool = False
    messages: list[ChatMessage] = Field(min_length=1, max_length=15)

    @model_validator(mode="after")
    def validate_history(self):
        # Client history is untrusted context, not system instructions.
        if self.messages[-1].role != "user":
            raise ValueError("The final message must come from the citizen")
        if sum(len(m.text) for m in self.messages) > 12000:
            raise ValueError("Conversation is too long; start a new chat")
        return self

class IntakeExtraction(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    complaint: str = Field(max_length=2000)
    locality: str = Field(max_length=120)
    duration: str = Field(max_length=120)
    category_hint: str = Field(max_length=100)
    sensitivity_hint: Literal["possible", "unknown"]
    assistant_reply: str = Field(max_length=400)

class IntakeResponse(BaseModel):
    run_id: str
    model: str
    latency_ms: int
    ready_for_confirmation: bool
    missing_fields: list[str]
    complaint: str
    locality: str
    duration: str
    category_hint: str
    review: str
    reply: str
    security_notice: dict[str, bool] = Field(default_factory=dict)
    safe_message: str = ""
    provider_called: bool = True
