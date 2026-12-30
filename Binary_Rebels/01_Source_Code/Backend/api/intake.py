import time
from uuid import uuid4
from fastapi import APIRouter, HTTPException, Request
from pydantic import ValidationError
from starlette.concurrency import run_in_threadpool

from backend.agents import intake_agent as agent
from backend.agents import voice_agent
from backend.schemas.voice import VoiceRequest, VoiceResponse, MAX_REQUEST_BYTES
from backend.core.database import transaction
from backend.core import input_guard
from backend.services import security_audit
from backend.schemas.intake import IntakeExtraction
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
        user_screens = [input_guard.screen(m.text) for m in data.messages if m.role == "user"]
        all_screens = [input_guard.screen(m.text) for m in data.messages]
        reasons = {r for screened in all_screens for r in screened.reasons}
        private = any(screened.private for screened in all_screens)
        security_audit.add(request.app.state.database, "intake_chat", reasons, private=private)
        if reasons and not any(input_guard.usable(screened.text) for screened in user_screens):
            outcome = "not_attempted"
            extracted = IntakeExtraction(complaint="",locality="",duration="",category_hint="",
                sensitivity_hint="unknown",assistant_reply=agent.QUESTIONS[data.language]["complaint"])
        else:
            extracted = agent.gemini_extract(data,key,model)
        output_screens = [input_guard.screen(v) for v in extracted.model_dump().values()]
        output_reasons = {r for screened in output_screens for r in screened.reasons}
        if agent.UNSUITABLE_REPLY.search(extracted.assistant_reply):
            output_reasons.add("untrusted_model_output")
        security_audit.add(request.app.state.database, "model_output", output_reasons,
                           private=any(screened.private for screened in output_screens))
        result = agent.build_response(extracted,data.language,run_id,model,int((time.monotonic()-start)*1000))
        if outcome != "not_attempted":
            outcome = "success"
        return result.model_copy(update={
            "security_notice": {"instructions_blocked": bool(reasons or output_reasons),
                                "private_details_masked": private or any(s.private for s in output_screens)},
            "safe_message": user_screens[-1].redacted,
            "provider_called": outcome != "not_attempted",
        })
    except agent.IntakeError as exc:
        raise HTTPException(exc.status,str(exc)) from None
    finally:
        # No model text, prompts, citizen details, keys, or provider error bodies are recorded.
        if outcome != "not_attempted":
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
        screened = input_guard.screen(result.transcript)
        await run_in_threadpool(security_audit.add, request.app.state.database, "voice_transcript", screened.reasons, private=screened.private)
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
