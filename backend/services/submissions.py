"""Idempotent citizen registration keyed by a private, high-entropy device capability."""
import hashlib
import hmac
import json
import logging
import re
import time
from uuid import uuid4

from backend.core.database import transaction
from backend.core import citizen_auth
from backend.services import grievances, policy, tasks
from backend.workflows import orchestrator

KEY = re.compile(r"^[a-f0-9]{64}$")
LEASE_SECONDS = 180

class Conflict(Exception):
    pass

class RetryLater(Exception):
    pass


def _hash(key, purpose, value=b""):
    return hmac.new(bytes.fromhex(key),purpose+b"\0"+value,hashlib.sha256).hexdigest()


def register(path,data,key,*,issue_code,worker_enabled,user_id=None):
    if not KEY.fullmatch(key or ""):
        raise ValueError("Idempotency-Key must be a private 64-character lowercase hexadecimal value.")
    key_hash=hashlib.sha256(bytes.fromhex(key)).hexdigest()
    canonical=json.dumps(data.model_dump(mode="json"),sort_keys=True,ensure_ascii=False,separators=(",",":"),allow_nan=False).encode()
    request_hash=_hash(key,b"jansetu-submission-v1",canonical)
    code=_hash(key,b"jansetu-citizen-verification-v1")
    claim=uuid4().hex
    now=time.time()
    with transaction(path,write=True) as db:
        receipt=db.execute("SELECT * FROM submission_receipts WHERE key_hash=?",(key_hash,)).fetchone()
        fresh=receipt is None
        if receipt:
            if not hmac.compare_digest(receipt["request_hash"],request_hash):
                raise Conflict("This submission key is already reserved for a different report. Do not generate a second key to retry.")
            ticket_id=receipt["ticket"]
            if citizen_auth.owner(db,ticket_id)!=user_id:
                raise Conflict("This submission belongs to another session. Resume it in the original citizen workspace.")
            if receipt["state"]=="done":
                terminal=True
            elif receipt["state"]=="processing" and receipt["claimed_at"]>now-LEASE_SECONDS:
                return None,False
            else:
                terminal=False
        else:
            ticket=grievances._insert(db,data,issue_code=issue_code,verification_code=code,user_id=user_id)
            ticket_id=ticket["id"]
            db.execute("INSERT INTO submission_receipts(key_hash,request_hash,ticket,state) VALUES (?,?,?,'pending')",
                       (key_hash,request_hash,ticket_id))
            terminal=False
        if not terminal:
            db.execute("UPDATE submission_receipts SET state='processing',claim_token=?,claimed_at=? WHERE key_hash=?",
                       (claim,now,key_hash))
    if not terminal:
        try:
            # Recover safely if the response/worker was interrupted after policy or queue persistence.
            if policy.latest(path,ticket_id) is None:
                policy.assess(path,ticket_id,data.policy_consent)
            # Extension 03: the plan transaction is idempotent; retries cannot duplicate tasks.
            try:
                tasks.auto_plan(path,ticket_id)
            except Exception as exc:
                logging.getLogger("jansetu.tasks").warning("Task planning failed: %s",type(exc).__name__)
            if worker_enabled:
                orchestrator.enqueue(path,ticket_id,source="citizen_submission",once=True)
            with transaction(path,write=True) as db:
                updated=db.execute("UPDATE submission_receipts SET state='done',claim_token=NULL WHERE key_hash=? AND claim_token=?",
                                   (key_hash,claim)).rowcount
                if not updated:
                    return None,False
        except Exception:
            with transaction(path,write=True) as db:
                db.execute("UPDATE submission_receipts SET state='pending',claim_token=NULL WHERE key_hash=? AND claim_token=?",
                           (key_hash,claim))
            raise RetryLater("Report saved. Retry the same submission to finish registration.") from None
    ticket=grievances.get(path,ticket_id)
    if issue_code:
        # The capability is regenerated only by the holder of the secret key; no plaintext key/code in the receipt table.
        with transaction(path) as db:
            stored=db.execute("SELECT token_hash FROM citizen_capabilities WHERE ticket=?",(ticket_id,)).fetchone()
        if stored and hmac.compare_digest(stored["token_hash"],hashlib.sha256(code.encode()).hexdigest()):
            ticket["verification_code"]=code
    return ticket,fresh
