"""Integration coverage for the Extension 03/05/06 merge."""
from datetime import datetime,timedelta,timezone
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from uuid import uuid4

from fastapi.testclient import TestClient
from backend.core.database import initialize,transaction
from backend.main import create_app
from backend.services import followups, notifications, tasks
from tests.test_policy_agent import response


class ExtensionsIntegration(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path=Path(self.tmp.name)/"merge.db"
        env=patch.dict(os.environ,{"JANSETU_OFFICER_PASSWORD":"test-officer-password",
            "GEMINI_API_KEY":"mock-key","JANSETU_LANGFUSE_EXPORT":"0",
            "JANSETU_NOTIFICATION_MODE":"demo","JANSETU_REPLY_REMINDER_SECONDS":"20",
            "JANSETU_URGENT_REPLY_SECONDS":"10","JANSETU_REPLY_ATTENTION_SECONDS":"40"})
        env.start();self.addCleanup(env.stop)
        self.client=TestClient(create_app(self.path,monitor_enabled=False))
        self.client.__enter__();self.addCleanup(self.client.__exit__,None,None,None)
        self.body={"locality":"Demo Ward 04","taluka":"Nanded",
            "complaint":"Fictional burst pipe damaged the road and a streetlight.","policy_consent":True}
        self.key=uuid4().hex+uuid4().hex

    def post(self,body=None,keyed=True,category="C001"):
        with patch("backend.agents.policy_agent.httpx.post",return_value=response(category,.99)):
            return self.client.post("/api/tickets",json=body or self.body,
                                    headers={"Idempotency-Key":self.key} if keyed else {})

    def officer(self):
        self.assertEqual(self.client.post("/api/auth/login",json={"password":"test-officer-password"}).status_code,200)

    def test_idempotent_multidepartment_plan_and_citizen_read(self):
        first=self.post();self.assertEqual(first.status_code,201,first.text)
        ticket=first.json();tid=ticket["id"]
        plan=tasks.view(self.path,tid)
        self.assertEqual([t["state"] for t in plan["tasks"]],["can_start","can_start","waiting"])
        again=self.post();self.assertEqual(again.status_code,200,again.text)
        self.assertEqual(again.json()["id"],tid)
        self.assertEqual(again.json()["verification_code"],ticket["verification_code"])
        self.assertEqual(tasks.view(self.path,tid),plan)
        with transaction(self.path) as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM tickets").fetchone()[0],1)
            self.assertEqual(db.execute("SELECT COUNT(*) FROM grievance_tasks").fetchone()[0],3)
        public=self.client.get(f"/api/tickets/{tid}/department-tasks")
        self.assertEqual(public.status_code,200,public.text)
        self.assertEqual(len(public.json()["tasks"]),3)
        self.assertEqual(set(public.json()["tasks"][0]),{"title","department","state","deadline","waiting_on"})
        self.assertEqual(self.client.get("/api/tasks/alerts").status_code,401)
        self.assertEqual(self.client.get("/api/hotspots").status_code,401)

    def test_legacy_post_also_plans_and_restricted_citizen_view_hidden(self):
        first=self.post(keyed=False)
        self.assertEqual(first.status_code,201,first.text)
        self.assertEqual(len(tasks.view(self.path,first.json()["id"])["tasks"]),3)
        hidden=self.post(category="C017")
        self.assertEqual(hidden.status_code,201,hidden.text)
        self.assertTrue(hidden.json()["policy"]["restricted"])
        self.assertEqual(self.client.get(f"/api/tickets/{hidden.json()['id']}/department-tasks").json(),{"tasks":[]})
        self.assertEqual(tasks.view(self.path,hidden.json()["id"])["tasks"],[])

    def test_department_closure_gate_then_silent_confirmation(self):
        ticket=self.post().json();tid=ticket["id"]
        self.assertEqual(self.client.post(f"/api/tickets/{tid}/notification-preferences",json={
            "action":"save","verification_code":ticket["verification_code"],"channels":["email","sms"],
            "consent":True,"expected_mode":"demo"}).status_code,200)
        self.officer()
        payload={"action":"resolve","note":"Fictional connected repairs completed."}
        self.assertEqual(self.client.post(f"/api/tickets/{tid}/decisions",json=payload).status_code,409)
        plan=tasks.view(self.path,tid)["tasks"]
        for task in plan:
            r=self.client.post(f"/api/tasks/{task['id']}/update",json={"action":"complete","note":"Fictional work completed and reviewed."})
            self.assertEqual(r.status_code,200,r.text)
        r=self.client.post(f"/api/tickets/{tid}/decisions",json=payload)
        self.assertEqual(r.status_code,200,r.text)
        self.assertEqual(r.json()["status"],"Awaiting confirmation")
        self.client.post("/api/auth/logout")
        base=datetime.now(timezone.utc)
        followups.cycle(self.path,now=base+timedelta(seconds=45))
        self.assertEqual(notifications.dispatch(self.path),{"simulated":2})
        followups.cycle(self.path,now=base+timedelta(seconds=90))
        self.assertEqual(notifications.dispatch(self.path),{"simulated":2})
        followups.cycle(self.path,now=base+timedelta(seconds=150))
        self.assertEqual(notifications.dispatch(self.path),{})
        track=self.client.get(f"/api/tickets/{tid}").json()
        self.assertEqual(track["status"],"Awaiting confirmation")
        self.assertEqual(track["followup"]["reminders"],2)
        self.assertTrue(track["followup"]["attention_required"])

    def test_hotspots_review_and_followup_tables_coexist(self):
        self.officer()
        r=self.client.post("/api/hotspots/demo")
        self.assertEqual(r.status_code,200,r.text)
        data=r.json()
        found=next(h for h in data["hotspots"] if h["area"]=="Demo Temple Street")
        self.assertEqual(found["incident_count"],3)
        self.assertEqual(next(h for h in data["not_recurring"] if h["area"]=="Demo Lake Road")["incident_count"],1)
        for _ in range(2):
            r=self.client.post("/api/hotspots/review",json={"key":found["key"],"signature":found["signature"],"decision":"approved"})
            self.assertEqual(r.status_code,200,r.text)
        self.assertEqual(self.client.get("/api/followups/overview").status_code,200)
        with transaction(self.path) as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM hotspot_reviews").fetchone()[0],1)
        for route in ("/","/sw.js","/hotspots.js"):
            self.assertEqual(self.client.get(route).status_code,200)

    def test_existing_database_records_survive_additive_initialization(self):
        ticket=self.post().json();tid=ticket["id"]
        before=self.client.get(f"/api/tickets/{tid}").json()
        plan=tasks.view(self.path,tid)
        # Repeat initialization on the actual merged schema.
        initialize(self.path)
        after=self.client.get(f"/api/tickets/{tid}").json()
        self.assertEqual(before,after)
        self.assertEqual(tasks.view(self.path,tid),plan)
        self.assertEqual(self.post().json()["id"],tid)
        with transaction(self.path) as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM submission_receipts").fetchone()[0],1)

if __name__=="__main__":
    unittest.main()
