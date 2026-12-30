from fastapi import APIRouter, HTTPException, Request, Query
from backend.schemas.policy import PolicyConsent, PolicyDecision
from backend.services import datasets, policy, grievances, live_policy
from pydantic import BaseModel, ConfigDict, Field, StrictBool
from typing import Literal
from backend.agents.policy_agent import threshold
from backend.agents.intake_agent import config
from backend.core.database import transaction
from backend.core import input_guard

router=APIRouter(prefix="/api",tags=["Safety and policy"])

def get_dataset(request):
    try:
        return datasets.load_datasets(path=request.app.state.database)
    except datasets.DatasetError as exc:
        raise HTTPException(503,str(exc)) from None

@router.get("/datasets/status")
def dataset_status(request: Request):
    try:
        dataset=datasets.load_datasets(path=request.app.state.database)
    except datasets.DatasetError as exc:
        return {"loaded":False,"message":str(exc),"categories":0,"departments":0,"historical_cases":0}
    return {"loaded":True,"message":"Official synthetic mock data loaded",
        "categories":len(dataset.categories),"departments":len(dataset.departments),
        "historical_cases":len(dataset.history),
        "sensitive_categories":sum(c.sensitive for c in dataset.categories.values()),
        "identity_hiding_categories":sum(c.identity_hiding for c in dataset.categories.values())}

@router.get("/categories")
def categories(request: Request):
    return list(get_dataset(request).categories.values())

@router.get("/departments")
def departments(request: Request):
    return [datasets.public_department(row) for row in get_dataset(request).departments.values()]

@router.get("/history")
def history(request: Request,category_id:str|None=None,offset:int=Query(0,ge=0),limit:int=Query(20,ge=1,le=100)):
    ds=get_dataset(request)
    records=ds.history
    if category_id:
        records=[r for r in records if r["category_id"]==category_id]
    def public(row):
        result=dict(row)
        if datasets.field_bool(row["sensitive"]) or datasets.field_bool(row["identity_hiding"]) or ds.categories[row["category_id"]].sensitive or ds.categories[row["category_id"]].identity_hiding:
            for key in ("complaint_text","resolution_text","broad_location_taluka","broad_location_locality","citizen_feedback"):
                result[key]="Restricted"
        else:
            fields=("complaint_text","resolution_text","broad_location_taluka","broad_location_locality","citizen_feedback")
            if input_guard.historical_reasons(row, (*fields,"category","subcategory","resolution_actor","status","grievance_id")):
                for key in (*fields,"category","subcategory","resolution_actor"):
                    result[key]="Withheld by input safety screening"
            else:
                for key in fields:
                    result[key]=input_guard.redact(result[key])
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


class Activation(BaseModel):
    model_config=ConfigDict(extra="forbid")
    version: Literal["V2","V3","V4"]
    invalid: Literal["duplicate_id","unknown_department","unknown_field","unsafe_closure"] | None = None

@router.get("/policy/updates")
def update_status(request:Request):
    return live_policy.status(request.app.state.database)

@router.post("/policy/activate")
def activate(data:Activation,request:Request):
    try:
        return live_policy.activate(request.app.state.database,data.version,data.invalid)
    except live_policy.UpdateError as exc:
        raise HTTPException(422,str(exc)) from None

class PolicySwitch(BaseModel):
    model_config=ConfigDict(extra="forbid")
    version: Literal["V1","V2","V3","V4"]
    expected_version: Literal["V1","V2","V3","V4"]
    expected_revision: int = Field(ge=0,strict=True)
    confirm: StrictBool

@router.post("/policy/switch")
def switch_policy(data:PolicySwitch,request:Request):
    from backend.core import security
    security.require_officer(request)
    try:
        return live_policy.switch(request.app.state.database,data.version,data.expected_version,data.expected_revision,data.confirm)
    except live_policy.SwitchConflict as exc:
        raise HTTPException(409,str(exc)) from None
    except live_policy.UpdateError as exc:
        raise HTTPException(422,str(exc)) from None

@router.get("/policy/intake-schema")
def intake_schema(request:Request):
    path=request.app.state.database
    with transaction(path) as db:
        version=live_policy.active_version(db)
    return {"active_version":version,"talukas":list(live_policy.TALUKAS)}
