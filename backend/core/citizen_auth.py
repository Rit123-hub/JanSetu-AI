"""Local citizen identities; credentials and ownership never enter AI workflows."""
import hashlib
import hmac
import re
import secrets
import sqlite3
import time
from uuid import uuid4

from fastapi import HTTPException, Request
from backend.core.database import transaction

COOKIE = "jansetu_citizen"
SESSION_SECONDS = 8 * 3600
TOKEN = re.compile(r"^[A-Za-z0-9_-]{32,128}$")
USERNAME = re.compile(r"^[a-z0-9][a-z0-9_.-]{2,31}$")
EMAIL = re.compile(r"^[^\s@]+@[^\s@]+\.[^\s@]+$")
PHONE = re.compile(r"^\+?[0-9]{7,15}$")


def digest(value):
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def password_hash(password, salt=None):
    # Memory-hard, salted scrypt, no additional dependency on the existing local setup.
    salt = salt or secrets.token_bytes(16)
    key = hashlib.scrypt(password.encode("utf-8"), salt=salt, n=32768, r=8, p=3,
                         dklen=32, maxmem=64 * 1024 * 1024)
    return salt.hex() + ":" + key.hex()


def password_matches(password, stored):
    try:
        salt, expected = stored.split(":")
        computed = password_hash(password, bytes.fromhex(salt))
        return hmac.compare_digest(computed, stored)
    except (ValueError, TypeError):
        return False


def profile(row):
    return {"id": row["id"], "username": row["username"], "full_name": row["full_name"],
            "role": "citizen"}


def active(request: Request):
    token = request.cookies.get(COOKIE, "")
    if not TOKEN.fullmatch(token):
        return None
    with transaction(request.app.state.database) as db:
        row = db.execute("""SELECT u.id,u.username,u.full_name FROM citizen_sessions s
            JOIN citizen_users u ON u.id=s.user_id
            WHERE s.token_hash=? AND s.expires>? AND u.is_active=1""",
                         (digest(token), time.time())).fetchone()
    return profile(row) if row else None


def require(request: Request):
    account = active(request)
    if not account:
        raise HTTPException(401, "Citizen sign-in required.")
    return account


def logout(path, token):
    if TOKEN.fullmatch(token or ""):
        with transaction(path, write=True) as db:
            db.execute("DELETE FROM citizen_sessions WHERE token_hash=?", (digest(token),))


def owner(db, ticket_id):
    row = db.execute("SELECT user_id FROM citizen_ticket_owners WHERE ticket=?", (ticket_id,)).fetchone()
    return row["user_id"] if row else None


def owns(path, ticket_id, user_id):
    with transaction(path) as db:
        return owner(db, ticket_id) == user_id and bool(user_id)


def attach(db, ticket_id, user_id):
    if user_id:
        db.execute("INSERT INTO citizen_ticket_owners(ticket,user_id) VALUES (?,?)", (ticket_id, user_id))


def claim(path, user_id, ticket_id, code):
    # Verify and claim in one write transaction, so competing accounts cannot claim the same ticket.
    with transaction(path, write=True) as db:
        existing = owner(db, ticket_id)
        if existing == user_id:
            return
        stored = db.execute("SELECT token_hash FROM citizen_capabilities WHERE ticket=?", (ticket_id,)).fetchone()
        if existing or not TOKEN.fullmatch(code or "") or not stored or not hmac.compare_digest(stored["token_hash"], digest(code)):
            raise HTTPException(403, "Grievance could not be linked. Check the tracking ID and private verification code.")
        attach(db, ticket_id, user_id)


def _reserve_attempt(path, kind, subject, *, per_subject, global_limit):
    now = time.time()
    with transaction(path, write=True) as db:
        db.execute("DELETE FROM citizen_auth_attempts WHERE attempted_at<?", (now-300,))
        total = db.execute("SELECT COUNT(*) FROM citizen_auth_attempts WHERE kind=?", (kind,)).fetchone()[0]
        count = db.execute("SELECT COUNT(*) FROM citizen_auth_attempts WHERE kind=? AND subject_hash=?",
                           (kind, digest(subject))).fetchone()[0]
        if total >= global_limit or count >= per_subject:
            raise HTTPException(429, "Too many attempts. Please try again in five minutes.")
        db.execute("INSERT INTO citizen_auth_attempts(kind,subject_hash,attempted_at) VALUES (?,?,?)",
                   (kind, digest(subject), now))


def _session(db, user_id, old_token):
    token = secrets.token_urlsafe(32)
    now = time.time()
    db.execute("DELETE FROM citizen_sessions WHERE expires<=?", (now,))
    if TOKEN.fullmatch(old_token or ""):
        db.execute("DELETE FROM citizen_sessions WHERE token_hash=?", (digest(old_token),))
    db.execute("INSERT INTO citizen_sessions(token_hash,user_id,expires) VALUES (?,?,?)",
               (digest(token), user_id, now+SESSION_SECONDS))
    return token


def register(path, *, username, full_name, email, phone, password, old_token=""):
    username, full_name, email, phone = username.strip().lower(), full_name.strip(), email.strip().lower(), phone.strip()
    if not USERNAME.fullmatch(username) or username in {"admin", "administrator", "officer"}:
        raise HTTPException(422, "Choose a username of 3–32 letters, numbers, dots, underscores or hyphens.")
    if not full_name or not EMAIL.fullmatch(email) or (phone and not PHONE.fullmatch(phone)):
        raise HTTPException(422, "Check your name, email and optional phone number.")
    _reserve_attempt(path, "register", username, per_subject=5, global_limit=30)
    hashed = password_hash(password)
    user_id = "CIT-" + uuid4().hex
    try:
        with transaction(path, write=True) as db:
            db.execute("""INSERT INTO citizen_users(id,username,full_name,email,phone,password_hash)
                VALUES (?,?,?,?,?,?)""", (user_id, username, full_name, email, phone, hashed))
            token = _session(db, user_id, old_token)
    except sqlite3.IntegrityError:
        raise HTTPException(409, "Username or email is already registered.") from None
    return {"id": user_id, "username": username, "full_name": full_name, "role": "citizen"}, token


def login(path, username, password, old_token=""):
    username = username.strip().lower()
    _reserve_attempt(path, "login", username, per_subject=10, global_limit=60)
    with transaction(path) as db:
        row = db.execute("SELECT * FROM citizen_users WHERE username=?", (username,)).fetchone()
    # Same expensive work for an unknown username; no early password-check shortcut.
    encoded = row["password_hash"] if row else "00"*16 + ":" + "00"*32
    valid = password_matches(password, encoded)
    if not row or not valid or not row["is_active"]:
        raise HTTPException(401, "Incorrect username or password.")
    with transaction(path, write=True) as db:
        token = _session(db, row["id"], old_token)
        db.execute("DELETE FROM citizen_auth_attempts WHERE kind='login' AND subject_hash=?", (digest(username),))
    return profile(row), token
