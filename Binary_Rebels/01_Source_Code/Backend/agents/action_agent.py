"""Agent 06 deterministic mock tool implementation. No external I/O or network."""
from datetime import datetime,timezone
import hashlib,json
from uuid import uuid4
from backend.services import datasets

MODEL="category-master-mock-tools-v1"


class ActionBlocked(Exception):
    pass


def route_plan(ds,rule):
    dept=ds.departments.get(rule.responsible_department_id)
    if (not dept or datasets.field_bool(dept["is_real_contact"]) or
        dept["department_name"]!=rule.responsible_department or
        not dept["mock_webhook_id"].startswith("MOCK-WEBHOOK-")):
        raise ActionBlocked("Validated mock routing metadata is unavailable.")
    return {"category_id":rule.category_id,"department_id":rule.responsible_department_id,
            "department_name":rule.responsible_department,"assignee":rule.default_assignee,
            "priority":rule.default_priority,"sla_days":rule.sla_days,"mock_channel":dept["mock_webhook_id"]}


def signature(plan):
    return hashlib.sha256(json.dumps(plan,sort_keys=True).encode()).hexdigest()


def receipt(tool,channel):
    # This receipt is generated locally, not a response from a department.
    if not channel.startswith("MOCK-WEBHOOK-"):
        raise ActionBlocked("Only local mock channels are permitted.")
    return {"receipt_id":"MOCK-"+uuid4().hex,"tool":tool,"channel":channel,
            "status":"SIMULATED_OK","timestamp":datetime.now(timezone.utc).isoformat()}
