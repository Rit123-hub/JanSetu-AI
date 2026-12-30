"""Opt-in, sandbox-first delivery of existing citizen reminder events.

One outbox record and at most one provider attempt per reminder/channel.
Ambiguous outcomes are never automatically retried; in-app reminders remain.
Recipients are operator-approved test destinations in the process environment.
"""
from datetime import datetime, timedelta, timezone
from email.message import EmailMessage
import hashlib
import hmac
import os
import re
import smtplib
import ssl
from uuid import uuid4

import httpx

from backend.core.database import transaction

CHANNELS = ("sms", "email")
LIVE_DAILY_LIMIT = 10
EMAIL = re.compile(r"^[A-Za-z0-9.!#$%&'*+/=?^_\x60{|}~-]{1,64}@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+$")
PHONE = re.compile(r"^\+[1-9][0-9]{7,14}$")
SECRET = re.compile(r"^[a-fA-F0-9]{64}$")
SID = re.compile(r"^AC[a-fA-F0-9]{32}$")


class PreferenceError(ValueError):
    pass


def _env(name):
    return os.getenv(name, "").strip()


def mode():
    value = os.getenv("JANSETU_NOTIFICATION_MODE", "demo").strip().lower()
    return value if value in ("demo", "live", "off") else "off"


def _normalize(channel, value):
    value = value.strip()
    if channel == "email":
        return value.lower() if len(value) <= 254 and EMAIL.fullmatch(value) else ""
    return value if PHONE.fullmatch(value) else ""


def _target(channel):
    return _normalize(channel, _env("JANSETU_NOTIFICATION_TEST_" + ("PHONE" if channel == "sms" else "EMAIL")))


def _secret():
    value = _env("JANSETU_NOTIFICATION_SECRET")
    return bytes.fromhex(value) if SECRET.fullmatch(value) else None


def _live_ready(channel):
    if not _secret() or not _target(channel):
        return False
    if channel == "sms":
        return bool(SID.fullmatch(_env("JANSETU_TWILIO_ACCOUNT_SID"))
                    and _env("JANSETU_TWILIO_AUTH_TOKEN")
                    and PHONE.fullmatch(_env("JANSETU_TWILIO_FROM")))
    return bool(_env("JANSETU_SMTP_HOST") and _env("JANSETU_SMTP_PORT") in ("465", "587")
                and _env("JANSETU_SMTP_USERNAME") and _env("JANSETU_SMTP_PASSWORD")
                and _normalize("email", _env("JANSETU_SMTP_FROM")))


def config():
    value = mode()
    ready = {c: value == "demo" or (value == "live" and _live_ready(c)) for c in CHANNELS}
    return {"mode": value, "channels": ready, "live_daily_limit": LIVE_DAILY_LIMIT}


def _tag(channel, target):
    key = _secret()
    return hmac.new(key, (channel + "\0" + target).encode(), hashlib.sha256).hexdigest() if key else ""


def _stamp():
    return datetime.now(timezone.utc).isoformat()


def preferences(path, ticket, *, action, channels=(), consent=False, expected_mode="", email="", phone=""):
    """Caller must first verify the citizen capability (including for officers)."""
    from backend.services.policy import protected_ids
    with transaction(path, write=True) as db:
        case = db.execute("SELECT status FROM tickets WHERE id=?", (ticket,)).fetchone()
        if not case:
            raise PreferenceError("Grievance not available.")
        if action == "disable":
            db.execute("DELETE FROM notification_preferences WHERE ticket=?", (ticket,))
            _cancel_pending(db, ticket)
        elif action == "save":
            active = config()
            if expected_mode != active["mode"] or active["mode"] == "off":
                raise PreferenceError("Notification mode changed or is disabled. Reload the settings.")
            if case["status"] == "Closed" or ticket in protected_ids(db):
                raise PreferenceError("External reminders unavailable for this case.")
            if not consent or not channels or len(channels) != len(set(channels)):
                raise PreferenceError("Select channels and explicitly consent.")
            targets = {}
            for channel in channels:
                if channel not in CHANNELS or not active["channels"][channel]:
                    raise PreferenceError("A selected channel is not configured.")
                if active["mode"] == "live":
                    supplied = _normalize(channel, email if channel == "email" else phone)
                    target = _target(channel)
                    if not supplied or not hmac.compare_digest(supplied.encode(), target.encode()):
                        raise PreferenceError("Use your operator-approved test recipient, or select a different channel.")
                    targets[channel] = _tag(channel, target)
                else:
                    targets[channel] = ""
            # Identical saves do not invalidate pending deliveries.
            old = {r["channel"]: (r["mode"], r["target_tag"]) for r in db.execute(
                "SELECT channel,mode,target_tag FROM notification_preferences WHERE ticket=?", (ticket,))}
            new = {c: (active["mode"], tag) for c, tag in targets.items()}
            if old != new:
                db.execute("DELETE FROM notification_preferences WHERE ticket=?", (ticket,))
                _cancel_pending(db, ticket)
                for channel, tag in targets.items():
                    db.execute("INSERT INTO notification_preferences VALUES (?,?,?,?,?,?)",
                               (ticket, channel, active["mode"], tag, uuid4().hex, _stamp()))
        return {"config": config(), "preferences": [
            {"channel": r["channel"], "mode": r["mode"], "consent_at": r["consent_at"]}
            for r in db.execute("SELECT * FROM notification_preferences WHERE ticket=? ORDER BY channel", (ticket,))],
            "deliveries": _case_deliveries(db, ticket)}


def _cancel_pending(db, ticket):
    db.execute("""UPDATE notification_deliveries SET state='cancelled',reason='consent_changed',finished_at=?
        WHERE state='pending' AND followup_id IN (SELECT id FROM citizen_followups WHERE ticket=?)""",
        (_stamp(), ticket))


def queue_reminder(db, ticket, episode, event, now):
    """Runs in the same transaction as the reminder event; no historic backfill."""
    if event not in ("reminder_1", "reminder_2") or mode() == "off":
        return
    for p in db.execute("SELECT * FROM notification_preferences WHERE ticket=?", (ticket,)):
        if p["mode"] != mode() or p["consent_at"] > now.isoformat():
            continue
        db.execute("""INSERT OR IGNORE INTO notification_deliveries
            (id,followup_id,event_type,channel,mode,consent_id,target_tag,state,created_at)
            VALUES (?,?,?,?,?,?,?,'pending',?)""",
            (uuid4().hex, episode, event, p["channel"], p["mode"], p["consent_id"], p["target_tag"], now.isoformat()))


def _case_deliveries(db, ticket):
    return [dict(row) for row in db.execute("""SELECT d.channel,d.mode,d.state,d.reason,d.event_type,d.created_at
        FROM notification_deliveries d JOIN citizen_followups f ON f.id=d.followup_id
        WHERE f.ticket=? ORDER BY d.created_at DESC,d.channel LIMIT 12""", (ticket,))]


def overview(db):
    # No contact values, consent tags, provider identifiers or secret material.
    counts = [dict(row) for row in db.execute(
        "SELECT mode,channel,state,COUNT(*) AS count FROM notification_deliveries GROUP BY mode,channel,state")]
    items = [dict(row) for row in db.execute("""SELECT f.ticket AS ticket_id,d.channel,d.mode,d.state,d.reason,d.created_at
        FROM notification_deliveries d JOIN citizen_followups f ON f.id=d.followup_id
        WHERE f.ticket NOT IN (SELECT t.id FROM tickets t WHERE t.status='Closed')
        ORDER BY d.created_at DESC LIMIT 100""")]
    from backend.services.policy import protected_ids
    protected = protected_ids(db)
    return {"config": config(), "counts": counts,
            "items": [r for r in items if r["ticket_id"] not in protected][:30]}


def _current_delivery(db, row):
    from backend.services import followups
    from backend.services.policy import protected_ids
    case = db.execute("SELECT status FROM tickets WHERE id=?", (row["ticket"],)).fetchone()
    wait = followups._waiting(db, row["ticket"], case["status"],
                             followups._latest_policy(db, row["ticket"]),
                             datetime.now(timezone.utc), row["ticket"] in protected_ids(db)) if case else None
    return bool(wait and row["active"] and wait["kind"] == row["kind"] and wait["anchor"] == row["anchor"])


def _claim(path):
    stamp = _stamp()
    with transaction(path, write=True) as db:
        # A process may die after submission to the provider. Never resend that record.
        db.execute("""UPDATE notification_deliveries SET state='uncertain',reason='interrupted',finished_at=?
            WHERE state='sending' AND attempted_at<?""",
            (stamp, (datetime.now(timezone.utc) - timedelta(minutes=3)).isoformat()))
        row = db.execute("""SELECT d.*,f.ticket,f.kind,f.anchor,f.active FROM notification_deliveries d
            JOIN citizen_followups f ON f.id=d.followup_id WHERE d.state='pending'
            ORDER BY d.created_at,d.id LIMIT 1""").fetchone()
        if not row:
            return None
        row = dict(row)
        p = db.execute("SELECT * FROM notification_preferences WHERE ticket=? AND channel=?",
                       (row["ticket"], row["channel"])).fetchone()
        reason = None
        if not p or p["consent_id"] != row["consent_id"]:
            reason = "consent_changed"
        elif mode() != row["mode"]:
            reason = "mode_changed"
        elif not _current_delivery(db, row):
            reason = "reply_no_longer_needed"
        elif row["mode"] == "live":
            if not _live_ready(row["channel"]) or not hmac.compare_digest(row["target_tag"], _tag(row["channel"], _target(row["channel"]))):
                reason = "configuration_changed"
            elif db.execute("SELECT COUNT(*) FROM notification_deliveries WHERE mode='live' AND attempted_at>=?",
                            (datetime.now(timezone.utc).date().isoformat(),)).fetchone()[0] >= LIVE_DAILY_LIMIT:
                reason = "daily_limit"
        if row["mode"] == "demo" and not reason:
            db.execute("UPDATE notification_deliveries SET state='simulated',finished_at=? WHERE id=?", (stamp,row["id"]))
            return {"state": "simulated"}
        if reason:
            db.execute("UPDATE notification_deliveries SET state='cancelled',reason=?,finished_at=? WHERE id=?", (reason,stamp,row["id"]))
            return {"state": "cancelled"}
        db.execute("UPDATE notification_deliveries SET state='sending',attempted_at=? WHERE id=?", (stamp,row["id"]))
        row["target"] = _target(row["channel"])
        row["state"] = "sending"
        return row


def _message(kind):
    request = "Please review the result." if kind == "confirmation" else "Please reply to the missing questions."
    return "JanSetu AI demo: " + request + " Open your saved grievance. Silence never closes a case."


def _sms(target, message):
    sid = _env("JANSETU_TWILIO_ACCOUNT_SID")
    # No client retries, redirects or provider message/response logging.
    response = httpx.post(f"https://api.twilio.com/2010-04-01/Accounts/{sid}/Messages.json",
                          auth=(sid, _env("JANSETU_TWILIO_AUTH_TOKEN")),
                          data={"From": _env("JANSETU_TWILIO_FROM"), "To": target, "Body": message},
                          timeout=10.0, follow_redirects=False)
    if 400 <= response.status_code < 500:
        return "failed", "provider_rejected"
    if not 200 <= response.status_code < 300:
        return "uncertain", "provider_outcome_unknown"
    result = response.json()
    if result.get("status") in ("failed", "undelivered", "canceled"):
        return "failed", "provider_rejected"
    if result.get("sid") and result.get("status") in ("accepted", "queued", "sending", "sent", "delivered"):
        return "accepted", None
    return "uncertain", "provider_outcome_unknown"


def _email(target, message):
    host, port = _env("JANSETU_SMTP_HOST"), int(_env("JANSETU_SMTP_PORT"))
    context = ssl.create_default_context()
    mail = EmailMessage()
    mail["From"] = _normalize("email", _env("JANSETU_SMTP_FROM"))
    mail["To"] = target
    mail["Subject"] = "JanSetu AI demo - response requested"
    mail.set_content(message)
    server = None
    try:
        if port == 465:
            server = smtplib.SMTP_SSL(host, port, timeout=10, context=context)
        else:
            server = smtplib.SMTP(host, port, timeout=10)
            server.ehlo()
            server.starttls(context=context)
            server.ehlo()
        server.login(_env("JANSETU_SMTP_USERNAME"), _env("JANSETU_SMTP_PASSWORD"))
        refused = server.send_message(mail)
        return ("failed", "provider_rejected") if refused else ("accepted", None)
    except (smtplib.SMTPAuthenticationError, smtplib.SMTPRecipientsRefused, smtplib.SMTPSenderRefused):
        return "failed", "provider_rejected"
    finally:
        if server:
            # Closing a socket cannot change an already accepted SMTP result.
            try: server.close()
            except Exception: pass


def dispatch(path, limit=8):
    """Claim independently of case mutations; never hold the DB lock during I/O."""
    outcomes = {}
    for _ in range(limit):
        row = _claim(path)
        if not row:
            break
        state, reason = row["state"], None
        if state == "sending":
            try:
                send = _sms if row["channel"] == "sms" else _email
                state, reason = send(row["target"], _message(row["kind"]))
            except Exception:
                state, reason = "uncertain", "provider_outcome_unknown"
            with transaction(path, write=True) as db:
                db.execute("UPDATE notification_deliveries SET state=?,reason=?,finished_at=? WHERE id=? AND state='sending'",
                           (state,reason,_stamp(),row["id"]))
        outcomes[state] = outcomes.get(state,0) + 1
    return outcomes
