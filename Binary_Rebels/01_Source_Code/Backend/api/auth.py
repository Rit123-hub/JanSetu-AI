from fastapi import APIRouter,Request,HTTPException,Response
from pydantic import BaseModel,ConfigDict,Field
from backend.core import security, citizen_auth

router=APIRouter(prefix="/api/auth",tags=["Officer access"])

class Login(BaseModel):
    model_config=ConfigDict(extra="forbid")
    username:str=Field(default="admin",min_length=1,max_length=64)
    password:str=Field(min_length=1,max_length=256)

@router.get("/status")
def status(request:Request):
    active=security.active_session(request)
    return {"authenticated":active,"configured":bool(security.password()),
            "role":"officer" if active else "citizen"}

@router.post("/login")
def login(data:Login,request:Request,response:Response):
    token,result=security.login(request.app.state.database,data.password,request.client.host if request.client else "",username=data.username)
    if result=="rate":raise HTTPException(429,"Too many failed sign-in attempts. Try again in five minutes.")
    if not token:raise HTTPException(401,"Incorrect officer password or username.")
    citizen_auth.logout(request.app.state.database,request.cookies.get(citizen_auth.COOKIE,""))
    response.delete_cookie(citizen_auth.COOKIE,path="/")
    response.set_cookie(security.COOKIE,token,httponly=True,samesite="strict",secure=request.url.scheme=="https",
                        max_age=security.SESSION_SECONDS,path="/")
    return {"authenticated":True,"role":"officer"}

@router.post("/logout")
def logout(request:Request,response:Response):
    security.logout(request.app.state.database,request.cookies.get(security.COOKIE,""))
    response.delete_cookie(security.COOKIE,path="/")
    return {"authenticated":False}
