from typing import Literal
from pydantic import BaseModel, ConfigDict, Field, StrictBool

MAX_IMAGE_BYTES = 4 * 1024 * 1024
MAX_IMAGE_B64 = 4 * ((MAX_IMAGE_BYTES + 2) // 3)
MAX_REQUEST_BYTES = 2 * MAX_IMAGE_B64 + 8192

class EvidenceUpload(BaseModel):
    model_config = ConfigDict(extra="forbid")
    before_base64: str = Field(min_length=1, max_length=MAX_IMAGE_B64, repr=False)
    after_base64: str = Field(min_length=1, max_length=MAX_IMAGE_B64, repr=False)
    fictional_only: StrictBool = False
    vision_consent: StrictBool = False
    before_location: str = Field(default="", max_length=120)
    after_location: str = Field(default="", max_length=120)
    before_captured_at: str = Field(default="", max_length=50)
    after_captured_at: str = Field(default="", max_length=50)

class EvidenceReview(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    decision: Literal["approve", "request_more", "reject"]
    note: str = Field(min_length=10, max_length=500)
    confirm: StrictBool = False
    corroborated: StrictBool = False

class VisionAssessment(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    scene_match: Literal["consistent", "mismatch", "uncertain"]
    complaint_match: Literal["consistent", "mismatch", "uncertain"]
    visible_change: Literal["plausible_improvement", "no_clear_improvement", "uncertain"]
    observations: list[str] = Field(min_length=1, max_length=4)
    uncertainty: str = Field(min_length=1, max_length=500)
