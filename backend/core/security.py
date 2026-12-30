"""Local-demo officer sessions and independent citizen verification capabilities."""
import hashlib
import hmac
import os
import re
import secrets
import time
from pathlib import Path
from fastapi import HTTPException, Request
from backend.core.database import transaction

COOKIE = "jansetu_officer"
SESSION_SECONDS = 8 * 3600
TOKEN = re.compile(r"^[A-Za-z0-9_-]{32,128}$")
RANDOM_TICKET = re.compile(r"^JS-[a-f0-9]{32}$")

def password():
    value = os.environ.get("JANSETU_OFFICER_PASSWORD", "")
    return value if len(value) >= 12 else ""

def digest(value):
    return hashlib.sha256(value.encode("utf-8")).hexdigest()

def active_session(request: Request):
    if not request.app.state.enforce_auth:
        return True
    token = request.cookies.get(COOKIE, "")
    if not password() or not TOKEN.fullmatch(token):
        return False
    with transaction(request.app.state.database) as db:
        row = db.execute("SELECT expires,password_tag FROM officer_sessions WHERE token_hash=?", (digest(token),)).fetchone()
    return bool(row and row["expires"] > time.time() and hmac.compare_digest(row["password_tag"], digest(password()+token)))

def require_officer(request: Request):
    if not active_session(request):
        from backend.services import security_audit
        security_audit.add(request.app.state.database,"authorization_denied",("officer_auth_required",))
        raise HTTPException(401,"Officer sign-in required.")

def login(path, supplied, source, *, username="admin"):
    configured = password()
    if not configured:
        raise HTTPException(503,"Set JANSETU_OFFICER_PASSWORD (at least 12 characters) in the server terminal and restart.")
    now = time.time()
    with transaction(path,write=True) as db:
        db.execute("DELETE FROM login_attempts WHERE attempted_at<?",(now-300,))
        # Global bound limits guessing in this single-officer local demo.
        if db.execute("SELECT COUNT(*) FROM login_attempts").fetchone()[0]>=10:
            return None,"rate"
        if not (hmac.compare_digest(digest(supplied),digest(configured)) and hmac.compare_digest(digest(username.strip().lower()),digest(os.getenv("JANSETU_OFFICER_USERNAME","admin").strip().lower()))):
            db.execute("INSERT INTO login_attempts(attempted_at) VALUES (?)",(now,))
            return None,"invalid"
        token=secrets.token_urlsafe(32)
        db.execute("DELETE FROM officer_sessions WHERE expires<=?",(now,))
        db.execute("INSERT INTO officer_sessions(token_hash,expires,password_tag) VALUES (?,?,?)",
                   (digest(token),now+SESSION_SECONDS,digest(configured+token)))
        db.execute("DELETE FROM login_attempts")
        return token,"ok"

def logout(path,token):
    if TOKEN.fullmatch(token or ""):
        with transaction(path,write=True) as db:
            db.execute("DELETE FROM officer_sessions WHERE token_hash=?",(digest(token),))

def issue_citizen_token(db,ticket_id,*,token=None):
    token=token or secrets.token_urlsafe(32)
    db.execute("INSERT INTO citizen_capabilities(ticket,token_hash) VALUES (?,?)",(ticket_id,digest(token)))
    return token

def require_tracking(request,ticket_id):
    """Account-owned records are never public, even to someone holding the tracking ID."""
    if not request.app.state.enforce_auth or active_session(request):
        return False
    from backend.core import citizen_auth
    with transaction(request.app.state.database) as db:
        user_id=citizen_auth.owner(db,ticket_id)
    account=citizen_auth.active(request)
    if user_id:
        if not account or account["id"]!=user_id:
            raise HTTPException(404,"Tracking ID not found")
        return True
    if not RANDOM_TICKET.fullmatch(ticket_id):
        raise HTTPException(404,"Tracking ID not found")
    return False

def verify_citizen(request,ticket_id,token):
    if not request.app.state.enforce_auth:return
    from backend.services import security_audit
    from backend.core import citizen_auth
    with transaction(request.app.state.database) as db:
        user_id=citizen_auth.owner(db,ticket_id)
    if user_id:
        account=citizen_auth.active(request)
        if account and account["id"]==user_id and not active_session(request):
            return
        raise HTTPException(403,"The citizen account that owns this grievance must sign in.")
    if not TOKEN.fullmatch(token or ""):
        security_audit.add(request.app.state.database,"authorization_denied",("citizen_verification_required",))
        raise HTTPException(403,"Citizen verification code required. Use the code provided when registering the grievance.")
    with transaction(request.app.state.database) as db:
        row=db.execute("SELECT token_hash FROM citizen_capabilities WHERE ticket=?",(ticket_id,)).fetchone()
    if not row or not hmac.compare_digest(row["token_hash"],digest(token)):
        security_audit.add(request.app.state.database,"authorization_denied",("citizen_verification_required",))
        raise HTTPException(403,"Citizen verification code invalid or not issued for this legacy ticket.")

def public_route(method,path):
    # Explicit allowlist; any new API is protected unless deliberately added.
    if (method,path) in {("GET","/api/citizen/auth/status"),("POST","/api/citizen/auth/register"),
        ("POST","/api/citizen/auth/login"),("POST","/api/citizen/auth/logout"),
        ("GET","/api/citizen/tickets"),("POST","/api/citizen/claim"),
        ("GET","/api/auth/status"),("POST","/api/auth/login"),("POST","/api/auth/logout"),
        ("GET","/api/policy/intake-schema"),("GET","/api/intake/status"),("GET","/api/notifications/config"),("POST","/api/intake/preview"),("POST","/api/intake/chat"),
        ("POST","/api/intake/transcribe"),("POST","/api/tickets")}:
        return True
    if method=="GET" and re.fullmatch(r"/api/tickets/[^/]+(?:/(?:progress|department-tasks))?",path):return True
    if method=="POST" and re.fullmatch(r"/api/tickets/[^/]+/(?:decisions|policy-details|notification-preferences)",path):return True
    return False
