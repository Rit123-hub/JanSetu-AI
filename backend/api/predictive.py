from fastapi import APIRouter,HTTPException,Request
from backend.schemas.predictive import PredictionResult
from backend.services import predictive,grievances

router=APIRouter(prefix="/api/predictive",tags=["Predictive intelligence"])

@router.get("/overview")
def overview(request:Request):
    return predictive.overview(request.app.state.database)

@router.post("/refresh")
def refresh(request:Request):
    return predictive.refresh(request.app.state.database)

@router.post("/tickets/{ticket_id}/predict",response_model=PredictionResult)
def predict(ticket_id:str,request:Request):
    try:
        return predictive.predict_ticket(request.app.state.database,ticket_id)
    except grievances.MissingTicket:
        raise HTTPException(404,"Tracking ID not found") from None

@router.get("/runs")
def runs(request:Request):
    return predictive.audit(request.app.state.database)
