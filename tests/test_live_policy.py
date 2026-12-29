"""Extension 01: real SQLite, validated organizer snapshots and no network."""
import csv, json, os, tempfile, unittest
from datetime import date, timedelta
from pathlib import Path
from unittest.mock import patch
from fastapi.testclient import TestClient
from backend.main import create_app
from backend.core.database import transaction
from backend.services import datasets, live_policy, policy, actions
from backend.schemas.action import ActionRequest
from backend.agents import memory_agent
from tests.test_policy_agent import response

class LivePolicyTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.path=Path(self.temp.name)/"case.db"
        self.env=patch.dict(os.environ,{"JANSETU_OFFICER_PASSWORD":"fictional-officer-password","GEMINI_API_KEY":"fake-test","JANSETU_LANGFUSE_EXPORT":"0"})
        self.env.start();self.addCleanup(self.env.stop)
        self.client=TestClient(create_app(self.path,monitor_enabled=False))
        self.client.__enter__();self.addCleanup(self.client.__exit__,None,None,None)
    def login(self):
        r=self.client.post("/api/auth/login",json={"password":"fictional-officer-password"});self.assertEqual(r.status_code,200)
    def ticket(self,taluka="Nanded",category="C001",answers=None):
        with patch("backend.agents.policy_agent.httpx.post",return_value=response(category,.99)):
            r=self.client.post("/api/tickets",json={"locality":taluka,"taluka":taluka,"complaint":"Fictional pothole near the bus stand","policy_consent":True,"answers":answers or {}})
        self.assertEqual(r.status_code,201,r.text)
        return r.json()
    def activate(self,version,invalid=None,status=200):
        r=self.client.post("/api/policy/activate",json={"version":version,"invalid":invalid})
        self.assertEqual(r.status_code,status,r.text);return r.json()
    def track(self,t):
        return self.client.get("/api/tickets/"+t).json()
    def test_version_flow_rejections_and_idempotence(self):
        a=self.ticket();t=a["id"]
        self.login()
        with transaction(self.path,write=True) as db:
            db.execute("UPDATE events SET created='2026-12-24 09:00:00' WHERE ticket=? AND note='Complaint submitted'",(t,))
        with patch("backend.agents.policy_agent.httpx.post",return_value=response("C001",.99)):
            policy.assess(self.path,t,True)
        before=self.track(t);self.assertEqual(before["policy"]["category"]["responsible_department_id"],"D001")
        self.assertEqual(before["policy"]["due_at"][:10],"2026-12-29")
        order=actions.execute(self.path,t,ActionRequest(action="assign",confirm=True))
        self.assertEqual(order.runs[0].status,"success")
        self.assertEqual(self.activate("V2")["updated_cases"],1)
        v2=self.track(t);self.assertEqual(v2["id"],t);self.assertEqual(v2["policy"]["policy_version"],"V2")
        self.assertEqual(v2["policy"]["category"]["responsible_department_id"],"D021")
        self.assertEqual(v2["policy"]["due_at"][:10],"2026-12-28")
        self.assertEqual([f["field_id"] for f in v2["policy"]["missing_fields"]],["landmark"])
        self.assertFalse(v2["policy"]["eligible"])
        with transaction(self.path) as db:
            count=db.execute("SELECT COUNT(*) FROM policy_runs").fetchone()[0]
            self.assertEqual(db.execute("SELECT state FROM work_orders").fetchone()[0],"cancelled")
        self.assertEqual(self.activate("V2")["outcome"],"unchanged")
        with transaction(self.path) as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM policy_runs").fetchone()[0],count)
            self.assertEqual(db.execute("SELECT COUNT(*) FROM work_orders").fetchone()[0],1)
        for variant in live_policy.INVALID:
            with self.subTest(invalid=variant):
                r=self.activate("V3",variant,422)
                self.assertIn("row",r["detail"])
                self.assertEqual(self.track(t)["policy"]["policy_version"],"V2")
        self.activate("V3")
        self.assertEqual(self.track(t)["policy"]["evidence_mode"],"before_after")
        self.assertEqual(self.track(t)["policy"]["due_at"][:10],"2026-12-26")
        self.activate("V4")
        v4=self.track(t)
        self.assertEqual(v4["policy"]["due_at"][:10],"2026-12-27")
        self.assertEqual(v4["policy"]["escalation_hours"],[12,6])
        self.assertEqual([f["field_id"] for f in v4["policy"]["missing_fields"]],["landmark","access_blocked","days_seen"])
        self.assertEqual(v4["events"][0]["created"],"2026-12-24 09:00:00")
        status=self.client.get("/api/policy/updates").json()
        self.assertEqual(status["active_version"],"V4")
        self.assertEqual(sum(x["outcome"]=="rejected" for x in status["log"]),4)
        self.assertEqual(len(datasets.load_datasets(path=self.path).history),800)

    def test_new_cases_local_review_and_citizen_answers(self):
        self.login();self.activate("V2")
        a=self.ticket("Bhokar")
        self.assertEqual(a["policy"]["category"]["responsible_department_id"],"D001")
        self.assertEqual(a["policy"]["category"]["sla_days"],3)
        b=self.ticket("Hadgaon",answers={"landmark":"Public bus stand"})
        self.assertIn("LOCAL_REVIEW_REQUIRED",b["policy"]["rule_codes"])
        self.assertFalse(b["policy"]["eligible"])
        self.client.post("/api/auth/logout")
        path="/api/tickets/"+a["id"]+"/policy-details"
        self.assertEqual(self.client.post(path,json={"answers":{"landmark":"Public bus stop"}}).status_code,403)
        r=self.client.post(path,json={"answers":{"landmark":"Public bus stop"},"verification_code":a["verification_code"]})
        self.assertEqual(r.status_code,200,r.text);self.assertEqual(r.json()["id"],a["id"]);self.assertTrue(r.json()["policy"]["eligible"])
        self.assertFalse(r.json()["policy"]["missing_fields"])
        # Public response does not disclose the supplied answer.
        self.assertNotIn("Public bus stop",json.dumps(r.json()))
        self.assertEqual(self.client.get("/api/policy/updates").status_code,401)

    def test_closed_history_and_protected(self):
        a=self.ticket();t=a["id"];self.login()
        self.assertEqual(self.client.post("/api/tickets/"+t+"/decisions",json={"action":"resolve","note":"Demo repair"}).status_code,200)
        self.client.post("/api/auth/logout")
        self.assertEqual(self.client.post("/api/tickets/"+t+"/decisions",json={"action":"confirm","verification_code":a["verification_code"]}).status_code,200)
        self.login();self.activate("V2")
        self.assertEqual(self.track(t)["status"],"Closed");self.assertEqual(self.track(t)["policy"]["policy_version"],"V1")
        b=self.ticket(category="C017")
        self.assertTrue(b["policy"]["restricted"]);self.assertEqual(b["locality"],"Restricted locality")
        self.assertIsNone(b["policy"]["taluka"]);self.assertFalse(b["policy"]["eligible"])

    def test_index_safe_subset_and_ordered_activation(self):
        self.login();self.activate("V4",status=422);self.activate("V2")
        ds=datasets.load_datasets(path=self.path)
        rows,vectors=memory_agent.load_index(ds)
        self.assertEqual(len(rows),587);self.assertEqual(vectors.shape,(587,384))
        for row in rows:self.assertFalse(ds.categories[row["category_id"]].sensitive or ds.categories[row["category_id"]].identity_hiding)

    def test_all_supplied_independent_cases(self):
        base=datasets.load_datasets()
        for version in live_policy.VERSIONS[1:]:
            snapshot=live_policy.validate(version)
            ds=live_policy.dataset_from(snapshot,base)
            folder=live_policy.ROOT/version
            with (folder/"policy_cases.csv").open(encoding="utf-8-sig",newline="") as f:
                count=0
                for row in csv.DictReader(f):
                    count+=1
                    answers=json.loads(row["answers_json"])
                    got=live_policy.effective(ds,row["category_id"],row["taluka"],answers,row["submitted_on"])
                    master=snapshot["categories"][row["category_id"]]
                    local=next((r for r in snapshot["local_rules"] if r["category_id"]==row["category_id"] and r["taluka"]==row["taluka"]),None)
                    days=local["sla_days"] if local else master["sla_days"]
                    self.assertEqual(got["rule"].responsible_department_id,local["department_id"] if local else master["responsible_department_id"])
                    self.assertEqual(got["due_at"][:10],str(date.fromisoformat(row["submitted_on"])+timedelta(days=days)))
                    self.assertEqual(got["local_review"],bool(local and local["require_review"]))
                    self.assertEqual(got["rule"].sensitive,master["sensitive"])
                    self.assertEqual(got["rule"].identity_hiding,master["identity_hiding"])
                    ext=snapshot["extensions"][row["category_id"]]
                    expected=[]
                    for key in ext["required_fields"]:
                        field=snapshot["fields"][key];value=answers.get(key)
                        if field["type"]=="boolean":valid=type(value) is bool
                        elif field["type"]=="text":valid=type(value) is str and bool(value.strip())
                        elif field["type"]=="enum":valid=type(value) is str and value in field["constraint"].split("|")
                        else:
                            lo,hi=map(int,field["constraint"].split(".."))
                            valid=type(value) is int and lo<=value<=hi
                        if not valid:expected.append(key)
                    self.assertEqual([x["field_id"] for x in got["missing_fields"]],expected)
                    self.assertEqual(got["evidence_mode"],ext["evidence_mode"])
                    self.assertEqual(list(got["escalation_hours"]),ext["escalation_hours"])
                self.assertEqual(count,8000)

if __name__=="__main__": unittest.main()
