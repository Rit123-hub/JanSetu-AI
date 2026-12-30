"""Citizen accounts, isolated from the existing officer credential and AI payloads."""
from fastapi import APIRouter, HTTPException, Request, Response
from pydantic import BaseModel, ConfigDict, Field
from backend.core import citizen_auth, security
from backend.core.database import transaction
from backend.services import policy

router = APIRouter(prefix="/api/citizen", tags=["Citizen accounts"])


class Register(BaseModel):
    model_config = ConfigDict(extra="forbid")
    username: str = Field(min_length=3, max_length=32)
    full_name: str = Field(min_length=1, max_length=100)
    email: str = Field(min_length=3, max_length=254)
    phone: str = Field(default="", max_length=20)
    password: str = Field(min_length=12, max_length=128, repr=False)


class Login(BaseModel):
    model_config = ConfigDict(extra="forbid")
    username: str = Field(min_length=1, max_length=32)
    password: str = Field(min_length=1, max_length=128, repr=False)


class Claim(BaseModel):
    model_config = ConfigDict(extra="forbid")
    ticket_id: str = Field(min_length=1, max_length=128)
    verification_code: str = Field(min_length=1, max_length=128, repr=False)


def sign_in(request, response, account, token):
    # Mutual exclusion of privileged and citizen cookies in the same browser.
    security.logout(request.app.state.database, request.cookies.get(security.COOKIE, ""))
    response.delete_cookie(security.COOKIE, path="/")
    response.set_cookie(citizen_auth.COOKIE, token, httponly=True, samesite="strict",
                        secure=request.url.scheme=="https", max_age=citizen_auth.SESSION_SECONDS, path="/")
    return {"authenticated": True, "account": account}


@router.post("/auth/register", status_code=201)
def register(data: Register, request: Request, response: Response):
    account, token = citizen_auth.register(request.app.state.database, **data.model_dump(),
                                          old_token=request.cookies.get(citizen_auth.COOKIE, ""))
    return sign_in(request, response, account, token)


@router.post("/auth/login")
def login(data: Login, request: Request, response: Response):
    account, token = citizen_auth.login(request.app.state.database, data.username, data.password,
                                       request.cookies.get(citizen_auth.COOKIE, ""))
    return sign_in(request, response, account, token)


@router.get("/auth/status")
def status(request: Request):
    account = citizen_auth.active(request)
    return {"authenticated": bool(account), "account": account}


@router.post("/auth/logout")
def logout(request: Request, response: Response):
    citizen_auth.logout(request.app.state.database, request.cookies.get(citizen_auth.COOKIE, ""))
    response.delete_cookie(citizen_auth.COOKIE, path="/")
    return {"authenticated": False}


@router.get("/tickets")
def tickets(request: Request):
    account = citizen_auth.require(request)
    path = request.app.state.database
    with transaction(path) as db:
        rows = [dict(row) for row in db.execute("""SELECT t.id,t.locality,t.status FROM tickets t
                    JOIN citizen_ticket_owners o ON o.ticket=t.id WHERE o.user_id=?
                    ORDER BY t.rowid DESC""", (account["id"],))]
    return policy.public_queue(path, rows)


@router.post("/claim")
def claim(data: Claim, request: Request):
    account = citizen_auth.require(request)
    citizen_auth.claim(request.app.state.database, account["id"], data.ticket_id, data.verification_code)
    return {"linked": True, "id": data.ticket_id}
