import time
from uuid import uuid4
from fastapi import APIRouter, HTTPException, Request
from pydantic import ValidationError
from starlette.concurrency import run_in_threadpool

from backend.agents import intake_agent as agent
from backend.agents import voice_agent
from backend.schemas.voice import VoiceRequest, VoiceResponse, MAX_REQUEST_BYTES
from backend.core.database import transaction
from backend.schemas.intake import IntakeRequest, IntakeResponse

router = APIRouter(prefix="/api/intake", tags=["Intake Agent"])

@router.get("/status")
def status(request: Request):
    key, model = agent.config()
    with transaction(request.app.state.database) as db:
        success = db.execute("SELECT COUNT(*) AS n FROM intake_runs WHERE status='success'").fetchone()["n"]
    return {"configured": bool(key), "model": model, "successful_calls": success}

@router.get("/runs")
def runs(request: Request):
    with transaction(request.app.state.database) as db:
        return [dict(row) for row in db.execute(
            "SELECT id,model,status,latency_ms,created FROM intake_runs ORDER BY rowid DESC LIMIT 100"
        )]

@router.post("/chat", response_model=IntakeResponse)
def converse(data: IntakeRequest, request: Request):
    if not data.consent:
        raise HTTPException(400, "Enable Gemini mode and consent to sending fictional conversation text.")
    key, model = agent.config()
    if not key:
        raise HTTPException(503, "Gemini is not configured. Set GEMINI_API_KEY in the server terminal, then restart.")
    run_id = "INT-" + uuid4().hex
    start = time.monotonic()
    outcome = "error"
    try:
        extracted = agent.gemini_extract(data,key,model)
        result = agent.build_response(extracted,data.language,run_id,model,int((time.monotonic()-start)*1000))
        outcome = "success"
        return result
    except agent.IntakeError as exc:
        raise HTTPException(exc.status,str(exc)) from None
    finally:
        # No model text, prompts, citizen details, keys, or provider error bodies are recorded.
        with transaction(request.app.state.database, write=True) as db:
            db.execute("INSERT INTO intake_runs(id,model,status,latency_ms) VALUES (?,?,?,?)",
                       (run_id,model,outcome,int((time.monotonic()-start)*1000)))


@router.post("/transcribe", response_model=VoiceResponse,
    openapi_extra={"requestBody":{"required":True,"content":{"application/json":{"schema":{
        "type":"object","required":["language","consent","mime_type","audio_base64"],
        "properties":{"language":{"type":"string","enum":["en","hi","mr"]},"consent":{"type":"boolean"},
                      "mime_type":{"type":"string","enum":["audio/webm","audio/ogg","audio/wav"]},
                      "audio_base64":{"type":"string","description":"Base64 of a short fictional audio clip"}}}}}}})
async def transcribe(request: Request):
    # Cap the body and avoid echoing the recording in validation errors.
    raw = bytearray()
    async for chunk in request.stream():
        if len(raw) + len(chunk) > MAX_REQUEST_BYTES:
            raise HTTPException(413, "Recording is too large. Record a shorter clip.")
        raw.extend(chunk)
    try:
        data = VoiceRequest.model_validate_json(bytes(raw))
    except ValidationError:
        raise HTTPException(400, "Invalid voice request. Check recording format and consent.") from None
    if not data.consent:
        raise HTTPException(400, "Consent is required before sending audio to Gemini.")
    key, model = agent.config()
    if not key:
        raise HTTPException(503, "Gemini is not configured. Restart with GEMINI_API_KEY.")
    try:
        voice_agent.check_audio(data)
    except agent.IntakeError as exc:
        raise HTTPException(exc.status, str(exc)) from None
    run_id = "VOICE-" + uuid4().hex
    start = time.monotonic()
    outcome = "error"
    try:
        result = await run_in_threadpool(voice_agent.transcribe, data, key, model)
        outcome = "success"
        return VoiceResponse(run_id=run_id, model=model, latency_ms=int((time.monotonic()-start)*1000),
                             transcript=result.transcript, has_speech=result.has_speech)
    except agent.IntakeError as exc:
        raise HTTPException(exc.status, str(exc)) from None
    finally:
        # Reuse intake metadata logging. No audio, transcript, prompt or key is stored.
        with transaction(request.app.state.database, write=True) as db:
            db.execute("INSERT INTO intake_runs(id,model,status,latency_ms) VALUES (?,?,?,?)",
                (run_id,model,outcome,int((time.monotonic()-start)*1000)))
