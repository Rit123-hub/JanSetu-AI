import time
from uuid import uuid4
from fastapi import APIRouter, HTTPException, Request

from backend.agents import intake_agent as agent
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
