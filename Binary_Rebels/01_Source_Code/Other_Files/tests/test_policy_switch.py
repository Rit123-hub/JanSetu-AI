"""Policy switching: database migration, preservation, concurrency and authorization."""
import json
import io
from contextlib import redirect_stdout
import os
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

from backend.main import create_app
from backend.core.database import initialize, transaction
from backend.services import live_policy, datasets, policy, actions
from backend.schemas.action import ActionRequest
from tests.test_policy_agent import response


class PolicySwitchTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path=Path(self.temp.name)/"switch.db"
        env=patch.dict(os.environ,{"JANSETU_OFFICER_PASSWORD":"fictional-officer-password",
            "JANSETU_OFFICER_USERNAME":"admin","GEMINI_API_KEY":"fake-test",
            "JANSETU_LANGFUSE_EXPORT":"0","JANSETU_NOTIFICATION_MODE":"off"})
        env.start();self.addCleanup(env.stop)
        self.client=TestClient(create_app(self.path,monitor_enabled=False))
        self.client.__enter__();self.addCleanup(self.client.__exit__,None,None,None)

    def login(self):
        r=self.client.post("/api/auth/login",json={"password":"fictional-officer-password"})
        self.assertEqual(r.status_code,200,r.text)

    def ticket(self,category="C001",key=None):
        with patch("backend.agents.policy_agent.httpx.post",return_value=response(category,.99)):
            r=self.client.post("/api/tickets",json={"locality":"Nanded","taluka":"Nanded",
                "complaint":"Fictional public issue near a bus stand","policy_consent":True},
                headers={"Idempotency-Key":key} if key else {})
        self.assertEqual(r.status_code,201,r.text)
        return r.json()

    def status(self):
        r=self.client.get("/api/policy/updates")
        self.assertEqual(r.status_code,200,r.text)
        return r.json()

    def load_v4(self):
        self.login()
        for version in ("V2","V3","V4"):
            r=self.client.post("/api/policy/activate",json={"version":version})
            self.assertEqual(r.status_code,200,r.text)

    def switch(self,target,*,status=200,expected=None,confirm=True):
        before=expected or self.status()
        r=self.client.post("/api/policy/switch",json={"version":target,
            "expected_version":before["active_version"],"expected_revision":before["revision"],"confirm":confirm})
        self.assertEqual(r.status_code,status,r.text)
        return r.json()

    def track(self,t):
        r=self.client.get("/api/tickets/"+t)
        self.assertEqual(r.status_code,200,r.text);return r.json()

    def counts(self):
        with transaction(self.path) as db:
            return {table:db.execute("SELECT COUNT(*) FROM "+table).fetchone()[0] for table in
                ("tickets","policy_runs","events","policy_snapshots","policy_retained_protections","case_escalation_events")}

    def test_v4_to_v1_v2_v3_v4_and_restart(self):
        ticket=self.ticket();t=ticket["id"]
        self.login()
        with transaction(self.path,write=True) as db:
            db.execute("UPDATE events SET created='2026-12-24 09:00:00' WHERE ticket=? AND note='Complaint submitted'",(t,))
        with patch("backend.agents.policy_agent.httpx.post",return_value=response("C001",.99)):
            policy.assess(self.path,t,True)
        self.load_v4()
        before=self.track(t)
        original=before["responsibility"]["original_due_at"] if "original_due_at" in before["responsibility"] else None
        self.assertEqual(self.status()["available_versions"],["V1","V2","V3","V4"])
        with patch("backend.agents.policy_agent.httpx.post",side_effect=AssertionError("Switch must not invoke Gemini")):
            for v,categories,day in (("V1",30,"2026-12-29"),("V2",40,"2026-12-28"),
                                     ("V3",50,"2026-12-26"),("V4",60,"2026-12-27")):
                result=self.switch(v)
                self.assertEqual(result["active_version"],v)
                after=self.track(t)
                self.assertEqual(after["id"],t)
                self.assertEqual(after["events"][0]["created"],"2026-12-24 09:00:00")
                self.assertEqual(after["policy"]["policy_version"],v)
                self.assertEqual(after["policy"]["due_at"][:10],day)
                if original:self.assertEqual(after["responsibility"]["original_due_at"],original)
                self.assertEqual(len(datasets.load_datasets(path=self.path).categories),categories)
                self.assertEqual(self.client.get("/api/policy/intake-schema").json()["active_version"],v)
                initialize(self.path)
                self.assertEqual(self.status()["active_version"],v)
        self.assertEqual(self.counts()["policy_snapshots"],3)
        self.assertEqual(sum(r["outcome"]=="switched" for r in self.status()["log"]),4)
        before=self.counts()
        self.assertEqual(self.switch("V4")["outcome"],"unchanged")
        self.assertEqual(self.counts(),before)

    def test_migrate_old_database_keeps_v4_then_persists_v1(self):
        self.load_v4()
        with transaction(self.path,write=True) as db:
            db.execute("DROP TABLE policy_active_state")
        initialize(self.path)
        self.assertEqual(self.status()["active_version"],"V4")
        self.assertEqual(self.status()["revision"],0)
        self.switch("V1")
        initialize(self.path)
        self.assertEqual(self.status()["active_version"],"V1")
        self.assertEqual(self.status()["revision"],1)
        self.assertEqual(self.counts()["policy_snapshots"],3)

    def test_missing_category_human_review_and_restored_classification(self):
        self.load_v4()
        t=self.ticket("C052")["id"]
        self.assertEqual(self.track(t)["policy"]["category"]["category_id"],"C052")
        self.switch("V1")
        p=self.track(t)["policy"]
        self.assertIsNone(p["category"]);self.assertFalse(p["eligible"]);self.assertIsNone(p["due_at"])
        self.assertIn("CATEGORY_NOT_IN_ACTIVE_POLICY",p["rule_codes"])
        self.assertEqual(p["retained_category_id"],"C052")
        self.switch("V2")
        self.assertIsNone(self.track(t)["policy"]["category"])
        self.switch("V4")
        self.assertEqual(self.track(t)["policy"]["category"]["category_id"],"C052")
        self.assertIsNone(self.track(t)["policy"]["retained_category_id"])

    def test_protection_stays_and_closed_history_unchanged(self):
        a=self.ticket("C005");t=a["id"];self.login()
        self.assertFalse(self.track(t)["policy"]["restricted"])
        r=self.client.post("/api/tickets/"+t+"/decisions",json={"action":"resolve","note":"Fictional work complete"})
        self.assertEqual(r.status_code,200,r.text)
        self.client.post("/api/auth/logout")
        r=self.client.post("/api/tickets/"+t+"/decisions",json={"action":"confirm","verification_code":a["verification_code"]})
        self.assertEqual(r.status_code,200,r.text)
        def history():
            with transaction(self.path) as db:
                return ([tuple(x) for x in db.execute("SELECT * FROM events WHERE ticket=? ORDER BY seq",(t,))],
                        [tuple(x) for x in db.execute("SELECT * FROM policy_runs WHERE ticket=? ORDER BY rowid",(t,))])
        before=history()
        self.load_v4()
        self.assertTrue(self.track(t)["policy"]["restricted"])
        p=self.ticket("C060")["id"]
        self.assertTrue(self.track(p)["policy"]["restricted"])
        self.switch("V1")
        self.assertTrue(self.track(t)["policy"]["restricted"])
        self.assertEqual(self.track(t)["status"],"Closed")
        self.assertEqual(history(),before)
        self.assertTrue(self.track(p)["policy"]["restricted"])
        self.assertEqual(self.track(p)["locality"],"Restricted locality")
        self.assertFalse(self.track(p)["policy"]["eligible"])
        self.assertEqual(self.client.post("/api/tickets/"+t+"/decisions",json={"action":"reopen",
                         "verification_code":a["verification_code"]}).status_code,403)

    def test_accounts_pending_confirmation_and_mock_order(self):
        r=self.client.post("/api/citizen/auth/register",json={"username":"demoalice","full_name":"Demo Alice",
            "email":"alice@example.test","password":"fictional-password-123"})
        self.assertEqual(r.status_code,201,r.text)
        account=r.json()["account"]["id"]
        first=self.ticket(key="c"*64)["id"]
        second=self.ticket()["id"]
        self.login()
        with transaction(self.path) as db:
            before=[tuple(r) for r in db.execute("SELECT * FROM citizen_ticket_owners ORDER BY ticket")]
            users=[tuple(r) for r in db.execute("SELECT * FROM citizen_users ORDER BY id")]
        self.load_v4();self.switch("V1")
        r=self.client.post("/api/tickets/"+first+"/decisions",json={"action":"resolve","note":"Fictional work done"})
        self.assertEqual(r.status_code,200,r.text)
        result=actions.execute(self.path,second,ActionRequest(action="assign",confirm=True))
        self.assertEqual(result.runs[0].status,"success",result)
        self.switch("V4")
        with transaction(self.path) as db:
            self.assertEqual([tuple(r) for r in db.execute("SELECT * FROM citizen_ticket_owners ORDER BY ticket")],before)
            self.assertEqual([tuple(r) for r in db.execute("SELECT * FROM citizen_users ORDER BY id")],users)
            self.assertEqual(db.execute("SELECT state FROM work_orders WHERE ticket=?",(second,)).fetchone()[0],"cancelled")
        self.assertEqual(self.track(first)["status"],"Reopened")
        self.client.post("/api/auth/logout")
        self.assertEqual(self.client.get("/api/tickets/"+first).status_code,404)
        r=self.client.post("/api/citizen/auth/login",json={"username":"demoalice","password":"fictional-password-123"})
        self.assertEqual(r.json()["account"]["id"],account)
        self.assertEqual({r["id"] for r in self.client.get("/api/citizen/tickets").json()},{first,second})
        self.assertEqual(self.track(first)["policy"]["policy_version"],"V4")

    def test_confirmation_auth_and_stale_revision(self):
        r=self.client.post("/api/policy/switch",json={"version":"V1","expected_version":"V1","expected_revision":0,"confirm":True})
        self.assertEqual(r.status_code,401)
        self.login()
        self.switch("V4",status=422)
        self.assertEqual(self.status()["active_version"],"V1")
        self.load_v4();stale=self.status()
        self.switch("V1",confirm=False,status=422)
        self.assertEqual(self.status()["active_version"],"V4")
        self.switch("V1");self.switch("V4")
        self.switch("V2",expected=stale,status=409)
        self.assertEqual(self.status()["active_version"],"V4")
        self.switch("V2")
        self.assertEqual(self.status()["active_version"],"V2")

    def test_atomic_failure_and_snapshot_integrity(self):
        self.ticket();self.ticket();self.load_v4()
        before=self.counts();version=self.status()
        original=live_policy._recheck
        called=0
        def fail_second(*args,**kwargs):
            nonlocal called
            called+=1
            if called==2:raise sqlite3.OperationalError("synthetic forced failure")
            return original(*args,**kwargs)
        with patch("backend.services.live_policy._recheck",side_effect=fail_second):
            self.switch("V1",status=422)
        self.assertEqual(self.status()["active_version"],"V4")
        self.assertEqual(self.status()["revision"],version["revision"])
        self.assertEqual(self.counts(),before)
        with transaction(self.path,write=True) as db:
            db.execute("UPDATE policy_snapshots SET digest='broken' WHERE version='V2'")
        self.switch("V2",status=422)
        self.assertEqual(self.status()["active_version"],"V4")
        self.assertEqual(self.counts(),before)

    def test_closed_case_reopen_rechecks_active_policy(self):
        a=self.ticket();t=a["id"]
        self.login()
        resolved=self.client.post("/api/tickets/"+t+"/decisions",json={"action":"resolve","note":"Fictional repair completed"}).json()
        self.client.post("/api/auth/logout")
        r=self.client.post("/api/tickets/"+t+"/decisions",json={"action":"confirm","verification_code":a["verification_code"]})
        self.assertEqual(r.status_code,200,r.text)
        self.load_v4()
        self.assertEqual(self.track(t)["policy"]["policy_version"],"V1")
        self.client.post("/api/auth/logout")
        r=self.client.post("/api/tickets/"+t+"/decisions",json={"action":"reopen",
                      "verification_code":a["verification_code"],"resolution_anchor":resolved["resolution_anchor"],"note":"Issue remains"})
        self.assertEqual(r.status_code,200,r.text)
        self.assertEqual(r.json()["status"],"Reopened")
        self.assertEqual(r.json()["policy"]["policy_version"],"V4")
        self.assertIn("landmark",[f["field_id"] for f in r.json()["policy"]["missing_fields"]])

    def test_predictive_cli_uses_selected_policy_database(self):
        from backend.agents import predictive_agent as agent
        self.load_v4()
        self.switch("V2")
        artifact=Path(self.temp.name)/"model.json"
        with patch.dict(os.environ,{"JANSETU_SLA_MODEL":str(artifact)}), patch("sys.argv",["predictive_agent","train","--database",str(self.path)]), redirect_stdout(io.StringIO()) as stdout:
            agent.main()
        self.assertIn('"policy_version": "V2"',stdout.getvalue())
        self.assertEqual(json.loads(artifact.read_text())["fingerprint"],agent.fingerprint(datasets.load_datasets(path=self.path)))
        self.switch("V1")
        self.assertNotEqual(json.loads(artifact.read_text())["fingerprint"],agent.fingerprint(datasets.load_datasets(path=self.path)))
