from fastapi import APIRouter, HTTPException, Request, Query
from backend.schemas.policy import PolicyConsent, PolicyDecision
from backend.services import datasets, policy, grievances
from backend.agents.policy_agent import threshold
from backend.agents.intake_agent import config
from backend.core.database import transaction

router=APIRouter(prefix="/api",tags=["Safety and policy"])

def get_dataset():
    try:
        return datasets.load_datasets()
    except datasets.DatasetError as exc:
        raise HTTPException(503,str(exc)) from None

@router.get("/datasets/status")
def dataset_status(request: Request):
    try:
        dataset=datasets.load_datasets()
    except datasets.DatasetError as exc:
        return {"loaded":False,"message":str(exc),"categories":0,"departments":0,"historical_cases":0}
    return {"loaded":True,"message":"Official synthetic mock data loaded",
        "categories":len(dataset.categories),"departments":len(dataset.departments),
        "historical_cases":len(dataset.history),
        "sensitive_categories":sum(c.sensitive for c in dataset.categories.values()),
        "identity_hiding_categories":sum(c.identity_hiding for c in dataset.categories.values())}

@router.get("/categories")
def categories():
    return list(get_dataset().categories.values())

@router.get("/departments")
def departments():
    return [datasets.public_department(row) for row in get_dataset().departments.values()]

@router.get("/history")
def history(category_id:str|None=None,offset:int=Query(0,ge=0),limit:int=Query(20,ge=1,le=100)):
    records=get_dataset().history
    if category_id:
        records=[r for r in records if r["category_id"]==category_id]
    def public(row):
        result=dict(row)
        if datasets.field_bool(row["sensitive"]) or datasets.field_bool(row["identity_hiding"]):
            for key in ("complaint_text","resolution_text","broad_location_taluka","broad_location_locality","citizen_feedback"):
                result[key]="Restricted"
        return result
    return {"total":len(records),"items":[public(r) for r in records[offset:offset+limit]],"source":"Official synthetic mock history"}

@router.get("/policy/status")
def policy_status(request: Request):
    with transaction(request.app.state.database) as db:
        count=db.execute("SELECT COUNT(*) AS n FROM policy_runs").fetchone()["n"]
    return {"confidence_threshold":threshold(),"runs":count,"gemini_configured":bool(config()[0]),"auto_closure_enabled":False}

@router.get("/policy/runs")
def runs(request: Request):
    return policy.audit_runs(request.app.state.database)

@router.post("/policy/tickets/{ticket_id}",response_model=PolicyDecision)
def run_policy(ticket_id:str,data:PolicyConsent,request:Request):
    if not data.consent:
        raise HTTPException(400,"Consent is required to send the fictional grievance to Gemini.")
    try:
        return policy.assess(request.app.state.database,ticket_id,True)
    except grievances.MissingTicket as exc:
        raise HTTPException(404,str(exc)) from None
