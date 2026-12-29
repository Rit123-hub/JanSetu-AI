"""Load organiser-provided synthetic CSVs. Validate schema and foreign keys.
These are development records, not real jurisdiction or contact information.
"""
from collections import Counter
import csv
from datetime import date
import os
from pathlib import Path
from dataclasses import dataclass, field
from backend.schemas.policy import CategoryRule

DEFAULT_DIR = Path(__file__).resolve().parents[2]/"data"/"raw"
CATEGORIES = "grievance_category_master.csv"
DEPARTMENTS = "department_directory.csv"
HISTORY = "mock_grievance_history.csv"

class DatasetError(Exception):
    pass

def data_dir():
    return Path(os.environ.get("JANSETU_DATA_DIR",DEFAULT_DIR))

def field_bool(value):
    value = value.strip().casefold()
    if value not in ("true","false"):
        raise DatasetError("Invalid boolean in mock dataset")
    return value == "true"

def read_csv(root, filename, required, id_key):
    try:
        with (root/filename).open(encoding="utf-8-sig",newline="") as f:
            reader = csv.DictReader(f)
            if not reader.fieldnames or not set(required).issubset(reader.fieldnames):
                raise DatasetError(f"{filename}: missing required columns")
            if len(reader.fieldnames)!=len(set(reader.fieldnames)):
                raise DatasetError(f"{filename}: duplicate column names")
            rows=[]
            for line in reader:
                if None in line or any(v is None for v in line.values()):
                    raise DatasetError(f"{filename}: malformed row")
                rows.append({k:v.strip() for k,v in line.items()})
    except (OSError,UnicodeError,csv.Error):
        raise DatasetError(f"{filename}: unavailable or unreadable") from None
    ids=[r[id_key] for r in rows]
    if not rows or any(not x for x in ids) or len(ids)!=len(set(ids)):
        raise DatasetError(f"{filename}: missing or duplicate IDs")
    return rows

@dataclass
class Dataset:
    categories: dict
    departments: dict
    history: list
    version: str = "V1"
    fields: dict = field(default_factory=dict)
    local_rules: dict = field(default_factory=dict)
    extensions: dict = field(default_factory=dict)

    def effective(self, category_id, taluka=None):
        master = self.categories.get(category_id)
        local = self.local_rules.get((category_id, taluka))
        if master is None or local is None:
            return master, False
        department = self.departments[local["department_id"]]
        return master.model_copy(update={
            "responsible_department_id": department["department_id"],
            "responsible_department": department["department_name"],
            "default_assignee": department["department_name"] + " - Duty Officer (Demo)",
            "sla_days": local["sla_days"],
        }), local["require_review"]

def _load_base(root=None):
    root=Path(root) if root is not None else data_dir()
    categories=read_csv(root,CATEGORIES,CategoryRule.model_fields,"category_id")
    departments=read_csv(root,DEPARTMENTS,
        "department_id department_name service_scope jurisdiction_type jurisdiction_mapping contact_email_demo contact_channel mock_webhook_id is_real_contact notes".split(),"department_id")
    history=read_csv(root,HISTORY,
        "grievance_id complaint_text category_id category subcategory department_id broad_location_taluka broad_location_locality submission_date resolution_date status resolution_text citizen_feedback priority sla_days sensitive identity_hiding resolution_actor ai_auto_closed data_origin".split(),"grievance_id")
    try:
        dept={row["department_id"]:row for row in departments}
        for row in departments:
            if field_bool(row["is_real_contact"]):
                raise DatasetError("Dataset must contain only mock department contacts")
        master={}
        for row in categories:
            rule=CategoryRule.model_validate({
                **{k:row[k] for k in CategoryRule.model_fields},
                "sensitive":field_bool(row["sensitive"]),
                "identity_hiding":field_bool(row["identity_hiding"]),
                "auto_resolution_allowed":field_bool(row["auto_resolution_allowed"]),
                "sla_days":int(row["sla_days"]),
            })
            if not all([rule.category,rule.subcategory,rule.responsible_department,rule.default_assignee]):
                raise DatasetError("Category master has incomplete fields")
            if rule.responsible_department_id not in dept:
                raise DatasetError("Category master contains unknown department ID")
            if rule.responsible_department != dept[rule.responsible_department_id]["department_name"]:
                raise DatasetError("Category department mapping inconsistent")
            master[rule.category_id]=rule
        for row in history:
            if row["category_id"] not in master or row["department_id"] not in dept:
                raise DatasetError("History contains unknown category or department ID")
            if not row["complaint_text"] or row["data_origin"]!="SYNTHETIC_DEMO":
                raise DatasetError("History must be explicitly synthetic")
            if int(row["sla_days"])<=0:
                raise DatasetError("History SLA must be positive")
            date.fromisoformat(row["submission_date"])
            if row["resolution_date"]:
                date.fromisoformat(row["resolution_date"])
            for flag in ("sensitive","identity_hiding","ai_auto_closed"):
                field_bool(row[flag])
            if field_bool(row["sensitive"]) and field_bool(row["ai_auto_closed"]):
                raise DatasetError("History contains invalid sensitive auto-closure")
        return Dataset(master,dept,history)
    except (ValueError,KeyError,TypeError):
        raise DatasetError("Mock datasets contain invalid fields or types") from None

def public_department(row):
    return {k:row[k] for k in ("department_id","department_name","service_scope","jurisdiction_type","jurisdiction_mapping","contact_channel","mock_webhook_id","notes")}


def load_datasets(root=None, *, path=None, db=None):
    base = _load_base(root)
    if path is None and db is None:
        return base
    from backend.services.live_policy import active_dataset
    if db is not None:
        return active_dataset(db, base)
    from backend.core.database import transaction
    with transaction(path) as conn:
        return active_dataset(conn, base)
