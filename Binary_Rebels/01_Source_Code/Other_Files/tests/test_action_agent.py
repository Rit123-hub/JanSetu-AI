from pathlib import Path
from datetime import timedelta,datetime,timezone
import tempfile,os,json,unittest
from unittest.mock import patch
from fastapi.testclient import TestClient
from backend.main import create_app
from backend.services import policy
from backend.core.database import transaction
from backend.agents import action_agent
from tests.test_policy_agent import response
from tests.test_duplicate_agent import stub_embedding

class ActionsTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.db=Path(self.tmp.name)/"demo.db"
        self.env=patch.dict(os.environ,{"GEMINI_API_KEY":"fake-test-key","JANSETU_POLICY_THRESHOLD":"0.85","JANSETU_SLA_MODEL":str(Path(self.tmp.name)/"missing.json")})
        self.env.start()
        self.client=TestClient(create_app(self.db,enforce_auth=False));self.client.__enter__()
    def tearDown(self):
        self.client.__exit__(None,None,None);self.env.stop();self.tmp.cleanup()
    def ticket(self,category="C001",confidence=.96,consent=True,loc="Demo Ward 04"):
        with patch("backend.agents.policy_agent.httpx.post",return_value=response(category,confidence)):
            r=self.client.post("/api/tickets",json={"complaint":"Fictional potholes UNIQUE_TEXT","locality":loc,"policy_consent":consent})
        self.assertEqual(r.status_code,201);return r.json()["id"]
    def call(self,ticket,action,confirm=True,reviewed=False):
        r=self.client.post(f"/api/actions/tickets/{ticket}/execute",json={"action":action,"confirm":confirm,"duplicate_reviewed_as_separate":reviewed})
        self.assertEqual(r.status_code,200,r.text);return r.json()
    def get(self,t):
        return self.client.get(f"/api/tickets/{t}").json()
    def state(self,t):
        return self.client.get(f"/api/actions/tickets/{t}").json()
    def ov(self):return self.client.get("/api/actions/overview").json()
    def scan(self,t):
        with patch("backend.agents.memory_agent.encode",side_effect=stub_embedding):
            r=self.client.post(f"/api/duplicates/tickets/{t}/scan")
        self.assertEqual(r.status_code,200);return r.json()
    def group(self,a,b):
        scan=self.scan(a)
        r=self.client.post(f"/api/duplicates/tickets/{a}/confirm",json={"run_id":scan["run"]["run_id"],"candidate_id":b,"confirm":True})
        self.assertEqual(r.status_code,200,r.text)
        return r.json()

    def test_routine_automation_assign_complete_and_citizen_confirmation(self):
        t=self.ticket()
        with patch("httpx.post") as post:
            result=self.call(t,"automate");post.assert_not_called()
        self.assertEqual([r["action"] for r in result["runs"]],["assign","complete"])
        self.assertTrue(all(r["status"]=="success" and r["actor"]=="AI_SYSTEM" for r in result["runs"]))
        order=result["state"]["order"]
        self.assertTrue(order["order_id"].startswith("WO-"))
        self.assertEqual(order["department_id"],"D001")
        self.assertEqual(order["mock_channel"],"MOCK-WEBHOOK-D001")
        self.assertEqual(order["state"],"completed")
        self.assertEqual(order["completion_receipt"]["status"],"SIMULATED_OK")
        self.assertEqual(self.get(t)["status"],"Awaiting confirmation")
        self.assertEqual(self.call(t,"automate")["runs"][0]["status"],"blocked")
        self.assertEqual(self.ov()["completed"],1)
        r=self.client.post(f"/api/tickets/{t}/decisions",json={"action":"confirm"})
        self.assertEqual(r.status_code,200);self.assertEqual(r.json()["status"],"Closed")
        audit=self.client.get("/api/actions/audit").json()
        self.assertNotIn("UNIQUE_TEXT",json.dumps(audit));self.assertNotIn("fake-test-key",json.dumps(audit))
        self.assertEqual(self.get(t)["events"][-1]["actor"],"Citizen")

    def test_assign_is_idempotent_cancel_and_reopen(self):
        t=self.ticket()
        self.assertEqual(self.call(t,"assign",False)["runs"][0]["status"],"blocked")
        self.assertEqual(self.ov()["orders"],[])
        first=self.call(t,"assign")["state"]["order"]
        second=self.call(t,"assign")
        self.assertEqual(second["runs"][0]["status"],"reused")
        self.assertEqual(second["state"]["order"]["order_id"],first["order_id"])
        self.assertEqual(self.get(t)["status"],"Awaiting review")
        self.assertEqual(self.client.post(f"/api/tickets/{t}/decisions",json={"action":"resolve","note":"Mock manual"}).status_code,409)
        self.assertEqual(self.call(t,"cancel")["state"]["order"]["state"],"cancelled")
        order=self.call(t,"automate")["state"]["order"]
        self.assertNotEqual(order["order_id"],first["order_id"])
        self.assertEqual(self.client.post(f"/api/tickets/{t}/decisions",json={"action":"reopen"}).json()["status"],"Reopened")
        followup=self.call(t,"automate")["state"]["order"]
        self.assertNotEqual(followup["order_id"],order["order_id"])
        self.assertEqual(self.get(t)["status"],"Awaiting confirmation")

    def test_protected_uncertain_unassessed_never_execute(self):
        for kwargs in ({"category":"C017"},{"category":"UNKNOWN"},{"confidence":.4},{"consent":False}):
            t=self.ticket(**kwargs)
            result=self.call(t,"automate")
            self.assertEqual(result["runs"][0]["status"],"blocked")
            self.assertEqual(result["state"]["allowed_actions"],[])
            self.assertIsNone(result["state"]["order"])
            self.assertEqual(self.get(t)["status"],"Awaiting review")
        self.assertEqual(self.ov()["orders"],[])

    def test_reassessment_blocks_stale_completion_and_hides_protected(self):
        t=self.ticket()
        self.call(t,"assign")
        with patch("backend.agents.policy_agent.httpx.post",return_value=response("C009",.99)):
            policy.assess(self.db,t,True)
        self.assertEqual(self.call(t,"complete")["runs"][0]["status"],"blocked")
        self.assertEqual(self.call(t,"cancel")["runs"][0]["status"],"success")
        self.assertEqual(self.call(t,"assign")["state"]["order"]["department_id"],"D005")
        with patch("backend.agents.policy_agent.httpx.post",return_value=response("C017",.99)):
            policy.assess(self.db,t,True)
        self.assertEqual(self.call(t,"complete")["runs"][0]["status"],"blocked")
        self.assertEqual(self.ov()["orders"],[]);self.assertEqual(self.ov()["withheld_orders"],2)
        self.assertTrue(all(r["order_id"] is None for r in self.client.get("/api/actions/audit").json()))

    def test_shared_group_one_order_independent_status_and_confirmation(self):
        a=self.ticket();b=self.ticket()
        g=self.group(a,b)
        rep=g["representative_id"];other=next(i for i in (a,b) if i!=rep)
        self.assertEqual(self.call(other,"assign")["runs"][0]["status"],"blocked")
        result=self.call(rep,"automate")
        order=result["state"]["order"]
        self.assertEqual(order["incident_id"],g["group_id"])
        self.assertEqual(self.get(other)["status"],"Awaiting review")
        self.assertEqual(self.get(rep)["status"],"Awaiting confirmation")
        r=self.call(other,"apply_shared")
        self.assertEqual(r["runs"][0]["status"],"success")
        self.assertEqual(self.get(other)["status"],"Awaiting confirmation")
        self.assertEqual(self.ov()["completed"],1)
        self.assertEqual(self.client.get("/api/overview").json()["total"],2)
        self.client.post(f"/api/tickets/{rep}/decisions",json={"action":"confirm"})
        self.assertEqual(self.get(rep)["status"],"Closed");self.assertEqual(self.get(other)["status"],"Awaiting confirmation")
        self.client.post(f"/api/tickets/{other}/decisions",json={"action":"reopen"})
        self.assertEqual(self.call(other,"apply_shared")["runs"][0]["status"],"blocked")

    def test_pending_duplicate_alert_requires_review(self):
        a=self.ticket();b=self.ticket()
        self.assertEqual(self.scan(a)["run"]["status"],"matches")
        self.assertTrue(self.state(a)["pending_duplicate_review"])
        self.assertEqual(self.call(a,"automate")["runs"][0]["status"],"blocked")
        res=self.call(a,"assign",reviewed=True)
        self.assertEqual(res["runs"][0]["status"],"success")
        self.assertIn("SIMULATED_OFFICER_SEPARATE_INCIDENT_REVIEW",res["runs"][0]["rule_codes"])

    def test_overdue_escalation_idempotent_and_no_status_change(self):
        t=self.ticket()
        self.assertEqual(self.call(t,"escalate")["runs"][0]["status"],"blocked")
        stamp=(datetime.now(timezone.utc)-timedelta(days=6)).isoformat()
        with transaction(self.db,write=True) as db:
            db.execute("UPDATE events SET created=? WHERE ticket=? AND note='Complaint submitted'",(stamp,t))
        r=self.call(t,"escalate");self.assertEqual(r["runs"][0]["status"],"success")
        self.assertEqual(r["state"]["escalation"]["band"],"overdue")
        self.assertEqual(self.call(t,"escalate")["runs"][0]["status"],"reused")
        self.assertEqual(len(self.ov()["escalations"]),1)
        self.assertEqual(self.get(t)["status"],"Awaiting review")

    def test_atomic_automation_rolls_back_if_mock_completion_fails(self):
        t=self.ticket()
        original=action_agent.receipt
        def fail(tool,channel):
            if tool=="mock_department_completion":raise action_agent.ActionBlocked("Mock tool failure")
            return original(tool,channel)
        with patch("backend.agents.action_agent.receipt",side_effect=fail):
            result=self.call(t,"automate")
        self.assertEqual(result["runs"][0]["status"],"blocked")
        self.assertEqual(self.ov()["orders"],[])
        self.assertEqual(self.get(t)["status"],"Awaiting review")
        self.assertEqual(len(self.get(t)["events"]),1)

    def test_missing_dataset_and_unknown_ticket(self):
        t=self.ticket()
        with tempfile.TemporaryDirectory() as empty,patch.dict(os.environ,{"JANSETU_DATA_DIR":empty}):
            self.assertEqual(self.call(t,"automate")["runs"][0]["status"],"blocked")
        self.assertEqual(self.client.get("/api/actions/tickets/unknown").status_code,404)
        self.assertEqual(self.client.post(f"/api/actions/tickets/{t}/execute",json={"action":"assign","confirm":"yes"}).status_code,422)

    def test_policy_change_after_completion_prevents_closure(self):
        t=self.ticket()
        self.call(t,"automate")
        with patch("backend.agents.policy_agent.httpx.post",return_value=response("C001",.2)):
            policy.assess(self.db,t,True)
        r=self.client.post(f"/api/tickets/{t}/decisions",json={"action":"confirm"})
        self.assertEqual(r.status_code,403)
        self.assertEqual(self.get(t)["status"],"Awaiting confirmation")
