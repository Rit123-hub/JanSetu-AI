from fastapi import APIRouter, Request
from backend.services import security_audit

router = APIRouter(prefix="/api/security", tags=["Input safety"])

@router.get("/overview")
def overview(request: Request):
    return security_audit.overview(request.app.state.database)
