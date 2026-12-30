"""Extension 07: transactional dispute, SLA, owner inbox and clock isolation."""
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from pathlib import Path
import os
import tempfile
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient
from backend.core.database import transaction, initialize
from backend.main import create_app
from backend.services import accountability, policy, live_policy, grievances
from backend.workflows import monitor
from tests.test_policy_agent import response


class AccountabilityTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path=Path(self.tmp.name)/"cases.db"
        env=patch.dict(os.environ,{"JANSETU_OFFICER_PASSWORD":"test-accountability-password",
                                    "GEMINI_API_KEY":"mock", "JANSETU_NOTIFICATION_MODE":"off",
                                    "JANSETU_LANGFUSE_EXPORT":"0"})
        env.start(); self.addCleanup(env.stop)
        self.client=TestClient(create_app(self.path,monitor_enabled=False))
        self.client.__enter__();self.addCleanup(self.client.__exit__,None,None,None)

    def login(self):
        self.assertEqual(self.client.post("/api/auth/login",json={"password":"test-accountability-password"}).status_code,200)

    def logout(self):
        self.client.post("/api/auth/logout")

    def submit(self,category="C001"):
        with patch("backend.agents.policy_agent.httpx.post",return_value=response(category,.99)):
            r=self.client.post("/api/tickets",json={"locality":"Demo Ward 04","taluka":"Nanded",
                "complaint":"Fictional pothole near bus stand.", "policy_consent":True})
        self.assertEqual(r.status_code,201,r.text)
        return r.json()

    def track(self,tid):
        return self.client.get("/api/tickets/"+tid).json()

    def resolve(self,tid):
        self.login()
        r=self.client.post("/api/tickets/"+tid+"/decisions",json={"action":"resolve","note":"Fictional repair reported."})
        self.assertEqual(r.status_code,200,r.text)
        return r.json()

    def dispute_body(self,tid,code):
        return {"action":"reopen","verification_code":code,"resolution_anchor":self.track(tid)["resolution_anchor"],
                "note":"Fictional issue persists."}

    def post_dispute(self,tid,body):
        return self.client.post("/api/tickets/"+tid+"/decisions",json=body)

    def test_required_demo_full_timeline_and_senior_limit(self):
        self.login()
        demo=self.client.post("/api/accountability/demo")
        self.assertEqual(demo.status_code,201,demo.text)
        d=demo.json();tid=d["ticket_id"];code=d["verification_code"]
        original=d["responsibility"]
        self.assertEqual(original["level"],"Duty officer")
        self.assertTrue(original["paused"])
        advance=f"/api/accountability/demo/{tid}/advance"
        self.assertEqual(self.client.post(advance,json={"deadline_revision":0}).status_code,409)
        self.logout()
        body=self.dispute_body(tid,code)
        result=self.post_dispute(tid,body)
        self.assertEqual(result.status_code,200,result.text)
        self.assertEqual(result.json()["id"],tid)
        self.assertEqual(result.json()["status"],"Reopened")
        self.assertEqual(result.json()["responsibility"]["level"],"Supervisor")
        self.assertEqual(self.post_dispute(tid,body).status_code,200)
        self.login()
        route=f"/api/accountability/tickets/{tid}"
        state=self.client.get(route).json()
        self.assertEqual(len(state["timeline"]),2)
        first=self.client.post(advance,json={"deadline_revision":state["deadline_revision"]})
        self.assertEqual(first.status_code,200,first.text)
        senior=first.json()
        self.assertEqual(senior["responsibility"]["level"],"Senior officer")
        self.assertEqual(senior["responsibility"]["submitted_at"],original["submitted_at"])
        self.assertEqual(senior["responsibility"]["original_due_at"],original["original_due_at"])
        self.assertEqual(senior["timeline"][-1]["previous_due_at"],state["responsibility"]["due_at"])
        self.assertEqual(self.client.post(advance,json={"deadline_revision":state["deadline_revision"]}).status_code,409)
        payload={"deadline_revision":senior["deadline_revision"]}
        final=self.client.post(advance,json=payload).json()
        self.assertTrue(final["responsibility"]["human_attention"])
        self.assertEqual(final["status"],"Reopened")
        self.assertEqual(final["responsibility"]["level"],"Senior officer")
        self.assertEqual([e["kind"] for e in final["timeline"]],["assigned","citizen_dispute","deadline_missed","human_intervention"])
        self.assertEqual(self.client.post(advance,json=payload).json()["timeline"],final["timeline"])
        dashboard=self.client.get("/api/accountability").json()
        self.assertEqual(dashboard["unread"],3)
        seq=dashboard["notifications"][0]["seq"]
        for _ in range(2):
            self.assertEqual(self.client.post(f"/api/accountability/notifications/{seq}/ack").json()["unread"],2)
        self.assertEqual(len(final["case_history"]),3)
        with transaction(self.path) as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM tickets").fetchone()[0],1)

    def test_actual_sla_concurrent_monitor_only_moves_one_level(self):
        t=self.submit();tid=t["id"]
        origin=t["responsibility"]
        due=accountability._dt(origin["due_at"])
        at=due+timedelta(seconds=1)
        with ThreadPoolExecutor(max_workers=6) as pool:
            counts=list(pool.map(lambda _:accountability.cycle(self.path,at=at)["processed"],range(6)))
        self.assertEqual(sum(counts),1)
        d=accountability.detail(self.path,tid)
        self.assertEqual(d["responsibility"]["level"],"Supervisor")
        self.assertEqual(d["responsibility"]["submitted_at"],origin["submitted_at"])
        self.assertEqual(d["responsibility"]["original_due_at"],origin["due_at"])
        self.assertEqual(accountability._dt(d["responsibility"]["due_at"])-at,timedelta(hours=24))
        self.assertEqual(d["status"],"Awaiting review")
        self.assertEqual(accountability.cycle(self.path,at=at)["processed"],0)
        # Actual periodic worker uses the same deterministic case transition.
        with patch("backend.services.accountability.now",return_value=accountability._dt(d["responsibility"]["due_at"])+timedelta(seconds=1)):
            self.assertEqual(monitor.cycle(self.path)["accountability"]["processed"],1)
        self.assertEqual(accountability.detail(self.path,tid)["responsibility"]["level"],"Senior officer")

    def test_stale_retry_cannot_reopen_newer_resolution(self):
        t=self.submit();tid=t["id"];code=t["verification_code"]
        self.resolve(tid); self.logout()
        first=self.dispute_body(tid,code)
        self.assertEqual(self.post_dispute(tid,first).json()["status"],"Reopened")
        self.resolve(tid); self.logout()
        self.assertEqual(self.post_dispute(tid,first).json()["status"],"Awaiting confirmation")
        self.assertEqual(self.track(tid)["responsibility"]["level"],"Supervisor")
        second=self.dispute_body(tid,code)
        self.assertNotEqual(first["resolution_anchor"],second["resolution_anchor"])
        self.assertEqual(self.post_dispute(tid,second).json()["responsibility"]["level"],"Senior officer")
        self.assertEqual(sum(e["kind"]=="citizen_dispute" for e in accountability.detail(self.path,tid)["timeline"]),2)

    def test_missing_anchor_wrong_code_and_private_officer_routes(self):
        t=self.submit();tid=t["id"]
        self.resolve(tid);self.logout()
        body=self.dispute_body(tid,t["verification_code"])
        self.assertEqual(self.post_dispute(tid,{**body,"verification_code":"invalid"}).status_code,403)
        self.assertEqual(self.post_dispute(tid,{k:v for k,v in body.items() if k!="resolution_anchor"}).status_code,409)
        self.assertEqual(self.client.get("/api/accountability").status_code,401)
        for path in ("/api/accountability/demo","/api/accountability/check",
                     f"/api/accountability/demo/{tid}/advance"):
            self.assertEqual(self.client.post(path,json={"deadline_revision":0}).status_code,401)
        self.assertEqual(self.track(tid)["status"],"Awaiting confirmation")

    def test_no_sla_escalation_for_waiting_citizen_or_closed(self):
        t=self.submit();tid=t["id"];code=t["verification_code"]
        reported=self.resolve(tid)
        far=accountability._dt(reported["responsibility"]["due_at"])+timedelta(days=10)
        self.assertEqual(accountability.cycle(self.path,at=far)["processed"],0)
        self.logout()
        self.assertEqual(self.client.post("/api/tickets/"+tid+"/decisions",json={"action":"confirm","verification_code":code}).json()["status"],"Closed")
        self.assertEqual(accountability.cycle(self.path,at=far)["processed"],0)
        # Verified later dispute still uses the original ID.
        self.assertEqual(self.post_dispute(tid,self.dispute_body(tid,code)).json()["status"],"Reopened")
        self.assertEqual(self.track(tid)["responsibility"]["level"],"Supervisor")

    def test_policy_changes_preserve_original_and_elevated_deadline(self):
        t=self.submit();tid=t["id"];base=t["responsibility"]
        self.login()
        self.assertEqual(self.client.post("/api/policy/activate",json={"version":"V2"}).status_code,200)
        changed=self.track(tid)["responsibility"]
        self.assertNotEqual(changed["due_at"],base["due_at"])
        self.assertEqual(changed["original_due_at"],base["original_due_at"])
        accountability.cycle(self.path,at=accountability._dt(changed["due_at"])+timedelta(seconds=1))
        elevated=self.track(tid)["responsibility"]
        self.assertEqual(elevated["level"],"Supervisor")
        for version in ("V3","V4"):
            self.assertEqual(self.client.post("/api/policy/activate",json={"version":version}).status_code,200)
        current=self.track(tid)["responsibility"]
        self.assertEqual(current["due_at"],elevated["due_at"])
        self.assertEqual(current["original_due_at"],base["original_due_at"])
        self.assertEqual(len([e for e in accountability.detail(self.path,tid)["timeline"] if e["kind"]=="policy_updated"]),3)
        at=accountability._dt(current["due_at"])+timedelta(seconds=1)
        accountability.cycle(self.path,at=at)
        self.assertEqual(accountability._dt(self.track(tid)["responsibility"]["due_at"])-at,timedelta(hours=6))

    def test_simulation_cannot_move_real_case_or_other_demo(self):
        t=self.submit();tid=t["id"]
        self.login()
        self.assertEqual(self.client.post(f"/api/accountability/demo/{tid}/advance",json={"deadline_revision":0}).status_code,409)
        before=self.track(tid)["responsibility"]
        d=self.client.post("/api/accountability/demo").json()
        second=self.client.post("/api/accountability/demo").json()
        self.logout()
        self.post_dispute(d["ticket_id"],self.dispute_body(d["ticket_id"],d["verification_code"]))
        self.login()
        state=accountability.detail(self.path,d["ticket_id"])
        self.client.post(f"/api/accountability/demo/{d['ticket_id']}/advance",json={"deadline_revision":state["deadline_revision"]})
        self.assertEqual(self.track(tid)["responsibility"],before)
        self.assertEqual(accountability.detail(self.path,second["ticket_id"])["responsibility"],second["responsibility"])

    def test_sensitive_and_unknown_cases_do_not_get_guessed_deadlines(self):
        protected=self.submit("C017")
        self.assertIsNone(protected["responsibility"])
        unknown=self.client.post("/api/tickets",json={"locality":"Demo Area","complaint":"Fictional unclear report."}).json()
        self.assertIsNone(unknown["responsibility"]["due_at"])
        self.assertEqual(accountability.cycle(self.path,at=accountability.now()+timedelta(days=100))["processed"],0)
        self.login()
        data=self.client.get("/api/accountability").json()
        self.assertNotIn(protected["id"],{r["ticket_id"] for r in data["items"]})
        self.assertEqual(self.client.get("/api/accountability/tickets/"+protected["id"]).status_code,403)

    def test_previous_evidence_rows_survive_dispute_and_reinitialization(self):
        t=self.submit();tid=t["id"]
        reported=self.resolve(tid)
        # An illustrative old stored evidence record; no fresh approval inferred.
        with transaction(self.path,write=True) as db:
            stamp=db.execute("SELECT MAX(seq) FROM events WHERE ticket=?",(tid,)).fetchone()[0]
            p=reported["policy"]["run_id"]
            db.execute("""INSERT INTO evidence_submissions VALUES
                ('EV-PREV',?,?,?,'approved','2026-01-01','{}','a','b','c','d',X'01',X'02')""",(tid,p,stamp))
        self.logout()
        self.assertEqual(self.post_dispute(tid,self.dispute_body(tid,t["verification_code"])).status_code,200)
        initialize(self.path)
        d=accountability.detail(self.path,tid)
        self.assertEqual(d["evidence"][0]["id"],"EV-PREV")
        self.assertEqual(len(d["timeline"]),2)
        with transaction(self.path) as db:
            self.assertEqual(db.execute("SELECT before_preview FROM evidence_submissions WHERE id='EV-PREV'").fetchone()[0],b"\x01")


if __name__ == "__main__":
    unittest.main()
