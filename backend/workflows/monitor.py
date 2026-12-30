"""Periodic local SLA checks. Never contact a department or auto-close a case."""
from datetime import datetime,timezone
from uuid import uuid4
import json,time,os
from backend.core.database import transaction
from backend.services import predictive, accountability
from backend.observability import langfuse

def interval():
    try:return max(30,min(3600,int(os.getenv("JANSETU_MONITOR_SECONDS","60"))))
    except ValueError:return 60

def cycle(path):
    t=time.monotonic()
    try:
        # Read current forecasts and deterministic deadlines. No repeated
        # model prediction logs; predictions originate from the workflow.
        v=predictive.overview(path)
        result={"id":"MON-"+uuid4().hex,"created":datetime.now(timezone.utc).isoformat(),
            "state":"ok","monitored":v["monitored"],"counts":v["counts"],"review_excluded":v["review_excluded"],"verification_pending":v["verification_pending"]}
    except Exception:
        result={"id":"MON-"+uuid4().hex,"created":datetime.now(timezone.utc).isoformat(),"state":"error","monitored":0,"counts":{}}
    try:
        result["accountability"]=accountability.cycle(path)
    except Exception:
        result["accountability"]={"state":"error","processed":0}
    result["latency_ms"]=int((time.monotonic()-t)*1000)
    with transaction(path,write=True) as db:
        db.execute("INSERT INTO monitor_cycles(id,created,payload) VALUES (?,?,?)",(result["id"],result["created"],json.dumps(result)))
        db.execute("DELETE FROM monitor_cycles WHERE rowid NOT IN (SELECT rowid FROM monitor_cycles ORDER BY rowid DESC LIMIT 200)")
    return result

def overview(path):
    with transaction(path) as db:
        rows=db.execute("SELECT payload FROM monitor_cycles ORDER BY rowid DESC LIMIT 20").fetchall()
    return {"interval_seconds":interval(),"cycles":[json.loads(r["payload"]) for r in rows],"export":langfuse.status(path)}
