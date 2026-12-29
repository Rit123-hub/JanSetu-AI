from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import Response
from pydantic import ValidationError
from starlette.concurrency import run_in_threadpool
from backend.agents.evidence_agent import EvidenceError
from backend.schemas.evidence import EvidenceUpload, EvidenceReview, MAX_REQUEST_BYTES
from backend.services import evidence, grievances

router=APIRouter(prefix="/api/evidence",tags=["Field evidence"])

def _call(fn,*args):
    try:
        return fn(*args)
    except grievances.MissingTicket as exc:
        raise HTTPException(404,str(exc)) from None
    except evidence.Forbidden as exc:
        raise HTTPException(403,str(exc)) from None
    except evidence.Conflict as exc:
        raise HTTPException(409,str(exc)) from None
    except EvidenceError as exc:
        raise HTTPException(422,str(exc)) from None

@router.get("/overview")
def overview(request:Request):
    return _call(evidence.overview,request.app.state.database)

@router.get("/tickets/{ticket_id}")
def status(request:Request,ticket_id:str):
    return _call(evidence.status,request.app.state.database,ticket_id)

@router.post("/tickets/{ticket_id}",status_code=201,
             openapi_extra={"requestBody":{"required":True,"content":{"application/json":{"schema":{"type":"object","required":["before_base64","after_base64","fictional_only"],"properties":{"before_base64":{"type":"string"},"after_base64":{"type":"string"},"fictional_only":{"type":"boolean"},"vision_consent":{"type":"boolean"},"before_location":{"type":"string"},"after_location":{"type":"string"},"before_captured_at":{"type":"string"},"after_captured_at":{"type":"string"}}}}}}})
async def submit(request:Request,ticket_id:str):
    content=bytearray()
    async for part in request.stream():
        if len(content)+len(part)>MAX_REQUEST_BYTES:
            raise HTTPException(413,"Evidence upload too large. Use two photos of no more than 4 MB each.")
        content.extend(part)
    try:
        data=EvidenceUpload.model_validate_json(content)
    except ValidationError:
        raise HTTPException(422,"Invalid evidence request. Select two photos and confirm fictional-data consent.") from None
    return await run_in_threadpool(_call,evidence.submit,request.app.state.database,ticket_id,data)

@router.post("/tickets/{ticket_id}/{evidence_id}/review")
def review(request:Request,ticket_id:str,evidence_id:str,data:EvidenceReview):
    return _call(evidence.review,request.app.state.database,ticket_id,evidence_id,data)

@router.get("/tickets/{ticket_id}/{evidence_id}/images/{side}")
def image(request:Request,ticket_id:str,evidence_id:str,side:str):
    photo=_call(evidence.image,request.app.state.database,ticket_id,evidence_id,side)
    return Response(photo,media_type="image/jpeg",headers={"Cache-Control":"no-store"})
