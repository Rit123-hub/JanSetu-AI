from typing import Literal
from pydantic import BaseModel, ConfigDict, Field, StrictBool

MAX_AUDIO_BYTES = 2 * 1024 * 1024
MAX_BASE64_CHARS = 4 * ((MAX_AUDIO_BYTES + 2) // 3)
MAX_REQUEST_BYTES = MAX_BASE64_CHARS + 4096

class VoiceRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    language: Literal["en", "hi", "mr"]
    consent: StrictBool = False
    mime_type: Literal["audio/webm", "audio/ogg", "audio/wav"]
    audio_base64: str = Field(min_length=1, max_length=MAX_BASE64_CHARS)

class VoiceExtraction(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    has_speech: bool
    transcript: str = Field(max_length=2000)

class VoiceResponse(BaseModel):
    run_id: str
    model: str
    latency_ms: int
    transcript: str
    has_speech: bool
