"""Opt-in metadata-only OTLP/HTTP JSON export to Langfuse Cloud.

No identifiers belonging to citizens/tickets, text, prompts, audio, claims,
API responses, policy categories or references are exported. An opaque
trace ID, agent names, timestamps and generic outcomes are sufficient.
"""
import json
import os
import time
import hashlib
import httpx
from backend.core.database import transaction

HOSTS={"eu":"https://cloud.langfuse.com","us":"https://us.cloud.langfuse.com","jp":"https://jp.cloud.langfuse.com"}

def config():
    region=os.getenv("LANGFUSE_REGION","eu").lower()
    pk=os.getenv("LANGFUSE_PUBLIC_KEY","").strip()
    sk=os.getenv("LANGFUSE_SECRET_KEY","").strip()
    host=HOSTS.get(region)
    return (host,pk,sk) if host and pk and sk and os.getenv("JANSETU_LANGFUSE_EXPORT")=="1" else None

def attr(k,v):
    return {"key":k,"value":{"stringValue":str(v)}}

def payload(run):
    trace=run["trace_id"]
    root=hashlib.sha256((trace+":root").encode()).hexdigest()[:16]
    def span(name,start,end,status,id_,parent=None):
        obj={"traceId":trace,"spanId":id_,"name":name,"kind":1,"startTimeUnixNano":str(start),"endTimeUnixNano":str(end),
            "attributes":[attr("langfuse.observation.type","span"),attr("langfuse.observation.metadata.outcome",status)],
            "status":{"code":2 if status=="error" else 1}}
        if parent:obj["parentSpanId"]=parent
        return obj
    spans=[span("JanSetu workflow",run["started_ns"],run["ended_ns"],run["state"],root)]
    for step in run["steps"]:
        spans.append(span("Agent %02d · %s"%(step["agent"],step["name"]),step["started_ns"],step["ended_ns"],step["status"],hashlib.sha256((trace+":"+str(step["agent"])).encode()).hexdigest()[:16],root))
    return {"resourceSpans":[{"resource":{"attributes":[attr("service.name","jansetu-ai"),attr("deployment.environment.name","fictional-demo")]},
          "scopeSpans":[{"scope":{"name":"jansetu.workflow"},"spans":spans}]}]}

def export_next(path):
    cfg=config()
    if not cfg:return False
    with transaction(path,write=True) as db:
        r=db.execute("SELECT id,payload FROM workflow_runs WHERE state IN ('completed','review','error','interrupted') AND export_state='not_sent' ORDER BY queued_at LIMIT 1").fetchone()
        if not r:return False
        db.execute("UPDATE workflow_runs SET export_state='sending',updated_at=? WHERE id=?",(time.time(),r["id"]))
    host,pk,sk=cfg
    status="failed"
    try:
        response=httpx.post(host+"/api/public/otel/v1/traces",json=payload(json.loads(r["payload"])),
            auth=(pk,sk),headers={"x-langfuse-ingestion-version":"4"},timeout=10,follow_redirects=False)
        response.raise_for_status()
        result=response.json() if response.content else {}
        if not result.get("partialSuccess",{}).get("rejectedSpans"):status="sent"
    except Exception:pass  # provider/proxy failure never blocks the local workflow
    with transaction(path,write=True) as db:
        db.execute("UPDATE workflow_runs SET export_state=? WHERE id=?",(status,r["id"]))
    return status=="sent"

def status(path):
    with transaction(path) as db:
        counts={r["export_state"]:r["n"] for r in db.execute("SELECT export_state,COUNT(*) n FROM workflow_runs GROUP BY export_state")}
    return {"enabled":bool(config()),"provider":"Langfuse OTLP/HTTP","metadata_only":True,"counts":counts}

def retry_failed(path):
    with transaction(path,write=True) as db:
        n=db.execute("UPDATE workflow_runs SET export_state='not_sent' WHERE export_state='failed' OR (export_state='sending' AND updated_at<?)",(time.time()-120,)).rowcount
    return {"requeued":n}
