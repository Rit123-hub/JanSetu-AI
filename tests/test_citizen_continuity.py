from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
import hashlib
import json
import os
from pathlib import Path
import tempfile
from threading import Event
import unittest
from unittest.mock import patch
from uuid import uuid4

from fastapi.testclient import TestClient
from backend.core.database import transaction
from backend.main import create_app
from backend.services import followups, policy, submissions
from backend.workflows import orchestrator
from tests.test_policy_agent import response


class CitizenContinuityTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path=Path(self.tmp.name)/"demo.db"
        env=patch.dict(os.environ,{"JANSETU_OFFICER_PASSWORD":"test-officer-password","JANSETU_LANGFUSE_EXPORT":"0",
            "GEMINI_API_KEY":"mock-key","JANSETU_REPLY_REMINDER_SECONDS":"30","JANSETU_URGENT_REPLY_SECONDS":"10",
            "JANSETU_REPLY_ATTENTION_SECONDS":"90"})
        env.start();self.addCleanup(env.stop)
        self.client=TestClient(create_app(self.path,monitor_enabled=False))
        self.client.__enter__();self.addCleanup(self.client.__exit__,None,None,None)
        self.key=uuid4().hex+uuid4().hex
        self.body={"locality":"Nanded","taluka":"Nanded","complaint":"Fictional pothole in the public square.","policy_consent":True}
        self.base=datetime.now(timezone.utc)

    def counts(self):
        with transaction(self.path) as db:
            return {table:db.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0] for table in
                    ("tickets","submission_receipts","policy_runs","workflow_runs","events")}

    def post(self,key=None,body=None,category="C001"):
        with patch("backend.agents.policy_agent.httpx.post",return_value=response(category,.99)):
            return self.client.post("/api/tickets",json=body or self.body,headers={"Idempotency-Key":key or self.key})

    def officer(self):
        self.assertEqual(self.client.post("/api/auth/login",json={"password":"test-officer-password"}).status_code,200)

    def ticket(self,category="C001"):
        result=self.post(category=category)
        self.assertEqual(result.status_code,201,result.text)
        return result.json()

    def resolve(self,ticket):
        self.officer()
        r=self.client.post(f"/api/tickets/{ticket['id']}/decisions",json={"action":"resolve","note":"Fictional demonstration repair."})
        self.assertEqual(r.status_code,200,r.text)
        self.client.post("/api/auth/logout")
        return r.json()

    def tick(self,seconds):
        return followups.cycle(self.path,now=self.base+timedelta(seconds=seconds))

    def current(self,ticket):
        return self.client.get(f"/api/tickets/{ticket['id']}").json()

    def test_retry_same_receipt_same_code_one_policy_and_workflow(self):
        self.client.app.state.worker_enabled=True
        first=self.ticket()
        counts=self.counts()
        self.assertEqual(counts["tickets"],1)
        self.assertEqual(counts["submission_receipts"],1)
        self.assertEqual(counts["policy_runs"],1)
        self.assertEqual(counts["workflow_runs"],1)
        with transaction(self.path,write=True) as db:
            db.execute("UPDATE workflow_runs SET state='completed'")
        again=self.post()
        self.assertEqual(again.status_code,200,again.text)
        self.assertEqual(again.json()["id"],first["id"])
        self.assertEqual(again.json()["verification_code"],first["verification_code"])
        self.assertEqual(self.counts(),counts)
        self.assertIsNone(self.current(first)["verification_code"])
        with transaction(self.path) as db:
            receipt=dict(db.execute("SELECT * FROM submission_receipts").fetchone())
            token=db.execute("SELECT token_hash FROM citizen_capabilities").fetchone()[0]
        self.assertNotIn(self.key,json.dumps(receipt))
        self.assertNotIn(first["verification_code"],json.dumps(receipt))
        self.assertEqual(token,hashlib.sha256(first["verification_code"].encode()).hexdigest())

    def test_conflicting_payload_cannot_reuse_key_and_new_intent_is_distinct(self):
        first=self.ticket()
        rejected=self.post(body={**self.body,"complaint":"Fictional changed report."})
        self.assertEqual(rejected.status_code,409)
        self.assertNotIn(first["id"],rejected.text)
        self.assertEqual(self.counts()["tickets"],1)
        second=self.post(key=uuid4().hex+uuid4().hex)
        self.assertNotEqual(second.json()["id"],first["id"])
        self.assertEqual(self.counts()["tickets"],2)

    def test_invalid_key_and_bad_payload_do_not_create_ticket(self):
        self.assertEqual(self.post(key="short").status_code,422)
        self.assertEqual(self.post(body={**self.body,"complaint":"x"}).status_code,422)
        self.assertEqual(self.counts()["tickets"],0)
        self.assertEqual(self.counts()["submission_receipts"],0)

    def test_failure_after_save_recovered_without_duplicate(self):
        with patch("backend.services.submissions.policy.assess",side_effect=RuntimeError("test interruption")):
            first=self.client.post("/api/tickets",json=self.body,headers={"Idempotency-Key":self.key})
        self.assertEqual(first.status_code,503)
        self.assertEqual(self.counts()["tickets"],1)
        with transaction(self.path) as db:
            old=db.execute("SELECT ticket,state FROM submission_receipts").fetchone()
            self.assertEqual(old["state"],"pending")
            old_id=old["ticket"]
        retry=self.post()
        self.assertEqual(retry.status_code,200)
        self.assertEqual(retry.json()["id"],old_id)
        self.assertEqual(self.counts()["policy_runs"],1)
        self.assertEqual(self.counts()["tickets"],1)

    def test_recovery_after_policy_before_queue_avoids_second_assessment(self):
        self.client.app.state.worker_enabled=True
        with patch("backend.workflows.orchestrator.enqueue",side_effect=RuntimeError("test interruption")):
            result=self.post()
        self.assertEqual(result.status_code,503)
        self.assertEqual(self.counts()["policy_runs"],1)
        with patch("backend.services.submissions.policy.assess") as assessor:
            result=self.post()
            assessor.assert_not_called()
        self.assertEqual(result.status_code,200)
        self.assertEqual(self.counts()["tickets"],1)
        self.assertEqual(self.counts()["workflow_runs"],1)

    def test_concurrent_requests_share_one_claim(self):
        entered=Event();release=Event()
        real=policy.assess
        def slow(*args,**kwargs):
            entered.set()
            if not release.wait(10):raise RuntimeError("test timeout")
            return real(*args,**kwargs)
        with patch("backend.services.submissions.policy.assess",side_effect=slow),patch("backend.agents.policy_agent.httpx.post",return_value=response("C001",.99)):
            with ThreadPoolExecutor(max_workers=2) as pool:
                future=pool.submit(self.client.post,"/api/tickets",json=self.body,headers={"Idempotency-Key":self.key})
                try:
                    self.assertTrue(entered.wait(5))
                    r=self.client.post("/api/tickets",json=self.body,headers={"Idempotency-Key":self.key})
                    self.assertEqual(r.status_code,202,r.text)
                    self.assertTrue(r.json()["pending"])
                    self.assertNotIn("verification_code",r.json())
                finally:
                    release.set()
                self.assertEqual(future.result(timeout=10).status_code,201)
        self.assertEqual(self.counts()["tickets"],1)
        self.assertEqual(self.counts()["policy_runs"],1)

    def test_expired_claim_recovered(self):
        with patch("backend.services.submissions.policy.assess",side_effect=RuntimeError("interrupted")):
            self.assertEqual(self.client.post("/api/tickets",json=self.body,headers={"Idempotency-Key":self.key}).status_code,503)
        with transaction(self.path,write=True) as db:
            db.execute("UPDATE submission_receipts SET state='processing',claim_token='expired',claimed_at=0")
        result=self.post()
        self.assertEqual(result.status_code,200)
        self.assertEqual(self.counts()["tickets"],1)

    def test_urgent_confirmation_silence_never_closes_and_checks_are_idempotent(self):
        ticket=self.ticket()
        pending=self.resolve(ticket)
        self.assertEqual(pending["status"],"Awaiting confirmation")
        first=self.tick(20)
        self.assertEqual(first["reminders_sent"],1)
        self.assertEqual(first["attention_flags"],1)
        self.assertEqual(self.tick(20)["reminders_sent"],0)
        f=self.current(ticket)["followup"]
        self.assertEqual(f["reminders"],1)
        self.assertTrue(f["attention_required"])
        self.assertEqual(self.tick(45)["reminders_sent"],1)
        self.assertEqual(self.tick(150)["reminders_sent"],0)
        current=self.current(ticket)
        self.assertEqual(current["status"],"Awaiting confirmation")
        self.assertEqual(current["followup"]["reminders"],2)
        self.assertEqual(sum(e["note"].startswith("Citizen reminder recorded") for e in current["events"]),2)
        code=ticket["verification_code"]
        self.assertEqual(self.client.post(f"/api/tickets/{ticket['id']}/decisions",json={"action":"confirm","verification_code":code}).json()["status"],"Closed")
        self.assertIsNone(self.current(ticket)["followup"])
        self.assertEqual(self.tick(200)["waiting"],0)
        self.assertEqual(self.tick(200)["attention_flags"],0)

    def test_reopen_stops_confirmation_wait_and_fresh_completion_new_episode(self):
        ticket=self.ticket();self.resolve(ticket);self.tick(20)
        result=self.client.post(f"/api/tickets/{ticket['id']}/decisions",json={"action":"reopen","verification_code":ticket["verification_code"],"resolution_anchor":self.current(ticket)["resolution_anchor"]})
        self.assertEqual(result.json()["status"],"Reopened")
        self.assertIsNone(result.json()["followup"])
        self.assertEqual(self.tick(30)["waiting"],0)
        self.resolve(ticket);self.tick(50)
        with transaction(self.path) as db:
            rows=db.execute("SELECT active,kind FROM citizen_followups ORDER BY rowid").fetchall()
        self.assertEqual([r["active"] for r in rows],[0,1])

    def test_missing_fields_reminders_and_response_stop(self):
        self.officer()
        for ver in ("V2","V3","V4"):
            self.assertEqual(self.client.post("/api/policy/activate",json={"version":ver}).status_code,200)
        ticket=self.ticket()
        self.assertTrue(ticket["policy"]["missing_fields"])
        self.assertEqual(ticket["followup"]["kind"],"missing_details")
        first=self.tick(20)
        self.assertEqual(first["reminders_sent"],1)
        self.assertEqual(first["attention_flags"],1)
        r=self.client.post(f"/api/tickets/{ticket['id']}/policy-details",json={"answers":{"landmark":"Public square","access_blocked":False,"days_seen":2}})
        self.assertEqual(r.status_code,200,r.text)
        self.assertFalse(r.json()["policy"]["missing_fields"])
        self.assertIsNone(r.json()["followup"])
        self.assertEqual(self.tick(100)["waiting"],0)
        self.assertEqual(r.json()["status"],"Awaiting review")

    def test_routine_wait_and_protected_case_and_officer_auth(self):
        self.assertEqual(self.client.get("/api/followups/overview").status_code,401)
        self.assertEqual(self.client.post("/api/followups/check").status_code,401)
        self.officer()
        normal=self.ticket("C009")
        self.resolve(normal)
        self.key=uuid4().hex+uuid4().hex
        protected=self.ticket("C017")
        self.assertTrue(protected["policy"]["restricted"])
        self.assertIsNone(protected["followup"])
        self.assertEqual(self.tick(15)["reminders_sent"],0)
        self.assertEqual(self.tick(40)["reminders_sent"],1)
        self.assertFalse(self.current(normal)["followup"]["attention_required"])
        self.assertEqual(self.tick(120)["attention_flags"],1)
        self.assertEqual(self.current(normal)["status"],"Awaiting confirmation")
        self.officer()
        data=self.client.get("/api/followups/overview").json()
        self.assertEqual(data["counts"]["waiting"],1)
        self.assertEqual(data["counts"]["attention"],1)
        self.assertNotIn(protected["id"],json.dumps(data))
        self.assertNotIn(normal["verification_code"],json.dumps(data))
        self.assertEqual(self.client.post("/api/followups/check").status_code,200)

    def test_shell_service_worker_only_serves_public_code(self):
        r=self.client.get("/sw.js")
        self.assertEqual(r.status_code,200)
        self.assertIn("javascript",r.headers["content-type"])
        self.assertIn('req.mode!=="navigate"',r.text)
        self.assertIn('url.pathname!=="/"',r.text)


if __name__=="__main__":
    unittest.main()
