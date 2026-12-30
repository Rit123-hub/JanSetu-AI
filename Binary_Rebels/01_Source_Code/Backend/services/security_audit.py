"""Privacy-safe, local security events. No user content or credentials."""
from backend.core.database import transaction
from backend.core.input_guard import PATTERNS

SOURCES = (
    "citizen_report", "intake_chat", "intake_preview", "model_output",
    "retrieved_record", "policy_details", "authorization_denied", "voice_transcript",
)
REASONS = (*PATTERNS, "private_details_masked", "officer_auth_required",
           "citizen_verification_required", "untrusted_model_output")


def record(db, source, reasons=(), *, private=False, ticket=None, count=1):
    if source not in SOURCES or type(count) is not int or not 1 <= count <= 10000:
        raise ValueError("Invalid security audit metadata")
    codes = set(reasons)
    if private:
        codes.add("private_details_masked")
    if not codes.issubset(REASONS):
        raise ValueError("Invalid security audit reason")
    for code in sorted(codes):
        db.execute("INSERT INTO security_events(ticket,source,reason,occurrences) VALUES (?,?,?,?)",
                   (ticket, source, code, count))


def add(path, source, reasons=(), **kwargs):
    if not reasons and not kwargs.get("private"):
        return
    with transaction(path, write=True) as db:
        record(db, source, reasons, **kwargs)


def overview(path):
    with transaction(path) as db:
        counts = {row["reason"]: row["total"] for row in db.execute(
            "SELECT reason,SUM(occurrences) total FROM security_events GROUP BY reason")}
        recent = [dict(row) for row in db.execute(
            "SELECT source,reason,occurrences,created FROM security_events ORDER BY seq DESC LIMIT 100")]
    return {"counts": counts, "recent": recent, "authorization": "Explicit server-side authentication and active policy"}
