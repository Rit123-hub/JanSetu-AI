"""No provider network calls: all real-mode adapters are mocked."""
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch, MagicMock
from uuid import uuid4

from fastapi.testclient import TestClient
from backend.core.database import transaction
from backend.main import create_app
from backend.services import followups, notifications as n
from tests.test_policy_agent import response


class NotificationTests(unittest.TestCase):
    def setUp(self):
        temp=tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.path=Path(temp.name)/"test.db"
        env=patch.dict(os.environ,{
            "JANSETU_OFFICER_PASSWORD":"test-officer-password",
            "GEMINI_API_KEY":"test-key","JANSETU_LANGFUSE_EXPORT":"0",
            "JANSETU_REPLY_REMINDER_SECONDS":"30","JANSETU_URGENT_REPLY_SECONDS":"10",
            "JANSETU_REPLY_ATTENTION_SECONDS":"90","JANSETU_NOTIFICATION_MODE":"demo",
            "JANSETU_NOTIFICATION_SECRET":"a"*64,
            "JANSETU_NOTIFICATION_TEST_PHONE":"+15550101010",
            "JANSETU_NOTIFICATION_TEST_EMAIL":"demo@example.invalid",
            "JANSETU_TWILIO_ACCOUNT_SID":"AC"+"b"*32,
            "JANSETU_TWILIO_AUTH_TOKEN":"test-token",
            "JANSETU_TWILIO_FROM":"+15550101011",
            "JANSETU_SMTP_HOST":"smtp.example.invalid","JANSETU_SMTP_PORT":"587",
            "JANSETU_SMTP_USERNAME":"sender@example.invalid","JANSETU_SMTP_PASSWORD":"test-password",
            "JANSETU_SMTP_FROM":"sender@example.invalid",
        })
        env.start();self.addCleanup(env.stop)
        self.client=TestClient(create_app(self.path,monitor_enabled=False))
        self.client.__enter__();self.addCleanup(self.client.__exit__,None,None,None)
        self.base=datetime.now(timezone.utc)
        # Catch unintended actual sends during all tests.
        self.no_sms=patch.object(n.httpx,"post",side_effect=AssertionError("network forbidden"))
        # httpx.post is also used by policy classification, so ticket() overrides it locally.
        self.no_sms.start();self.addCleanup(self.no_sms.stop)
        self.no_smtp=patch.object(n.smtplib,"SMTP",side_effect=AssertionError("network forbidden"))
        self.no_smtp.start();self.addCleanup(self.no_smtp.stop)
        self.no_ssl=patch.object(n.smtplib,"SMTP_SSL",side_effect=AssertionError("network forbidden"))
        self.no_ssl.start();self.addCleanup(self.no_ssl.stop)

    def ticket(self,category="C001",resolve=True):
        with patch("backend.agents.policy_agent.httpx.post",return_value=response(category,.99)):
            r=self.client.post("/api/tickets",json={"locality":"Nanded","taluka":"Nanded",
                "complaint":"Fictional pothole in a demo public square.","policy_consent":True},
                headers={"Idempotency-Key":uuid4().hex+uuid4().hex})
        self.assertEqual(r.status_code,201,r.text)
        ticket=r.json()
        if resolve:
            self.assertEqual(self.client.post("/api/auth/login",json={"password":"test-officer-password"}).status_code,200)
            r=self.client.post(f"/api/tickets/{ticket['id']}/decisions",json={"action":"resolve","note":"Fictional repair."})
            self.assertEqual(r.status_code,200,r.text)
            self.client.post("/api/auth/logout")
        return ticket

    def pref(self,ticket,action="save",**fields):
        return self.client.post(f"/api/tickets/{ticket['id']}/notification-preferences",
            json={"action":action,"verification_code":ticket["verification_code"],
                "channels":["sms","email"],"consent":True,"expected_mode":os.environ["JANSETU_NOTIFICATION_MODE"],
                "email":"demo@example.invalid","phone":"+15550101010",**fields})

    def tick(self,sec=20):
        return followups.cycle(self.path,now=self.base+timedelta(seconds=sec))

    def rows(self):
        with transaction(self.path) as db:
            return [dict(r) for r in db.execute("SELECT * FROM notification_deliveries ORDER BY rowid")]

    def test_demo_both_channels_once_per_reminder_no_closure(self):
        ticket=self.ticket()
        self.assertEqual(self.pref(ticket).status_code,200)
        self.assertEqual(self.tick()["reminders_sent"],1)
        self.assertEqual(self.tick()["reminders_sent"],0)
        with patch.object(n,"_sms") as sms,patch.object(n,"_email") as email:
            self.assertEqual(n.dispatch(self.path),{"simulated":2})
            self.assertEqual(n.dispatch(self.path),{})
            self.tick(50);n.dispatch(self.path)
            self.tick(200);n.dispatch(self.path)
            sms.assert_not_called();email.assert_not_called()
        self.assertEqual(len(self.rows()),4)
        self.assertTrue(all(r["state"]=="simulated" for r in self.rows()))
        current=self.client.get(f"/api/tickets/{ticket['id']}").json()
        self.assertEqual(current["status"],"Awaiting confirmation")
        self.assertEqual(current["followup"]["reminders"],2)

    def test_capability_consent_and_mode_are_required(self):
        ticket=self.ticket()
        self.assertEqual(self.pref(ticket,verification_code="").status_code,403)
        self.client.post("/api/auth/login",json={"password":"test-officer-password"})
        self.assertEqual(self.pref(ticket,verification_code="").status_code,403)
        self.assertEqual(self.pref(ticket,consent=False).status_code,422)
        self.assertEqual(self.pref(ticket,expected_mode="live").status_code,422)
        self.assertEqual(self.pref(ticket,channels=["sms","sms"]).status_code,422)
        self.tick();self.assertEqual(self.rows(),[])

    def test_no_backfill_and_identical_save_preserves_queue(self):
        ticket=self.ticket()
        self.tick()
        self.assertEqual(self.pref(ticket).status_code,200)
        self.assertEqual(n.dispatch(self.path),{})
        self.tick(50)
        self.assertEqual(self.pref(ticket).status_code,200)
        self.assertEqual(n.dispatch(self.path),{"simulated":2})
        self.assertEqual(len(self.rows()),2)

    def test_live_requires_approved_target_and_ready_configuration(self):
        os.environ["JANSETU_NOTIFICATION_MODE"]="live"
        ticket=self.ticket()
        self.assertEqual(self.pref(ticket,email="other@example.invalid").status_code,422)
        self.assertEqual(self.pref(ticket,phone="+15550109999").status_code,422)
        with patch.dict(os.environ,{"JANSETU_NOTIFICATION_SECRET":""}):
            self.assertFalse(n.config()["channels"]["sms"])
            self.assertEqual(self.pref(ticket).status_code,422)
        self.assertEqual(self.pref(ticket).status_code,200)

    def test_live_adapters_receive_generic_text_not_private_case_data(self):
        os.environ["JANSETU_NOTIFICATION_MODE"]="live"
        ticket=self.ticket();self.assertEqual(self.pref(ticket).status_code,200);self.tick()
        with patch.object(n,"_sms",return_value=("accepted",None)) as sms,patch.object(n,"_email",return_value=("accepted",None)) as email:
            self.assertEqual(n.dispatch(self.path),{"accepted":2})
            self.assertEqual(n.dispatch(self.path),{})
            sms.assert_called_once();email.assert_called_once()
            self.assertEqual(sms.call_args.args[0],"+15550101010")
            self.assertEqual(email.call_args.args[0],"demo@example.invalid")
            for sender in (sms,email):
                message=sender.call_args.args[1]
                self.assertNotIn(ticket["id"],message)
                self.assertNotIn(ticket["verification_code"],message)
                self.assertNotIn("pothole",message)
        for route in ("/api/notifications/config",f"/api/tickets/{ticket['id']}"):
            raw=self.client.get(route).text
            self.assertNotIn("demo@example.invalid",raw);self.assertNotIn("+15550101010",raw)
        with transaction(self.path) as db:
            raw=json.dumps([dict(r) for r in db.execute("SELECT * FROM notification_preferences")])+json.dumps(self.rows())
        self.assertNotIn("demo@example.invalid",raw);self.assertNotIn("+15550101010",raw)

    def test_demo_consent_cannot_be_promoted_to_live(self):
        ticket=self.ticket();self.pref(ticket);self.tick()
        os.environ["JANSETU_NOTIFICATION_MODE"]="live"
        with patch.object(n,"_sms") as sms,patch.object(n,"_email") as email:
            self.assertEqual(n.dispatch(self.path),{"cancelled":2})
            self.tick(50);self.assertEqual(n.dispatch(self.path),{})
            sms.assert_not_called();email.assert_not_called()

    def test_revocation_and_reply_cancel_queued_attempts(self):
        ticket=self.ticket();self.pref(ticket);self.tick()
        self.assertEqual(self.pref(ticket,"disable").status_code,200)
        self.assertTrue(all(r["state"]=="cancelled" for r in self.rows()))
        self.pref(ticket);self.tick(50)
        self.assertEqual(self.client.post(f"/api/tickets/{ticket['id']}/decisions",
            json={"action":"confirm","verification_code":ticket["verification_code"]}).status_code,200)
        self.assertEqual(n.dispatch(self.path),{"cancelled":2})

    def test_protected_case_cannot_enable_delivery(self):
        ticket=self.ticket("C017",resolve=False)
        self.assertEqual(self.pref(ticket).status_code,422)
        self.tick(200);self.assertEqual(self.rows(),[])

    def test_uncertain_does_not_retry_and_concurrent_dispatch_claims_once(self):
        os.environ["JANSETU_NOTIFICATION_MODE"]="live"
        ticket=self.ticket();self.pref(ticket,channels=["sms"]);self.tick()
        with patch.object(n,"_sms",side_effect=TimeoutError) as sms:
            with ThreadPoolExecutor(max_workers=4) as pool:
                list(pool.map(lambda _:n.dispatch(self.path),range(4)))
            self.assertEqual(n.dispatch(self.path),{})
            sms.assert_called_once()
        self.assertEqual(self.rows()[0]["state"],"uncertain")

    def test_recipient_change_cancels_live_attempt(self):
        os.environ["JANSETU_NOTIFICATION_MODE"]="live"
        ticket=self.ticket();self.pref(ticket,channels=["email"]);self.tick()
        os.environ["JANSETU_NOTIFICATION_TEST_EMAIL"]="new@example.invalid"
        with patch.object(n,"_email") as email:
            self.assertEqual(n.dispatch(self.path),{"cancelled":1})
            email.assert_not_called()

    def test_stale_claim_marked_uncertain_not_resent(self):
        os.environ["JANSETU_NOTIFICATION_MODE"]="live"
        ticket=self.ticket();self.pref(ticket,channels=["sms"]);self.tick()
        self.assertEqual(n._claim(self.path)["state"],"sending")
        with transaction(self.path,write=True) as db:
            db.execute("UPDATE notification_deliveries SET attempted_at='2000-01-01T00:00:00+00:00'")
        with patch.object(n,"_sms") as sms:
            self.assertEqual(n.dispatch(self.path),{})
            sms.assert_not_called()
        self.assertEqual(self.rows()[0]["state"],"uncertain")

    def test_live_daily_limit_preserves_in_app_reminder(self):
        os.environ["JANSETU_NOTIFICATION_MODE"]="live"
        ticket=self.ticket();self.pref(ticket);self.tick()
        with patch.object(n,"LIVE_DAILY_LIMIT",1),patch.object(n,"_sms",return_value=("accepted",None)) as sms,patch.object(n,"_email",return_value=("accepted",None)) as mail:
            self.assertEqual(n.dispatch(self.path),{"accepted":1,"cancelled":1})
            self.assertEqual(sms.call_count+mail.call_count,1)
        self.assertEqual(self.client.get(f"/api/tickets/{ticket['id']}").json()["followup"]["reminders"],1)
        self.assertIn("daily_limit",[r["reason"] for r in self.rows()])

    def test_twilio_and_smtp_protocol_adapters(self):
        mock=MagicMock(status_code=201);mock.json.return_value={"sid":"SMtest","status":"queued"}
        with patch.object(n.httpx,"post",return_value=mock) as post:
            self.assertEqual(n._sms("+15550101010","generic"),("accepted",None))
            self.assertEqual(post.call_args.kwargs["data"]["To"],"+15550101010")
            self.assertFalse(post.call_args.kwargs["follow_redirects"])
        server=MagicMock();server.send_message.return_value={}
        with patch.object(n.smtplib,"SMTP",return_value=server):
            self.assertEqual(n._email("demo@example.invalid","generic"),("accepted",None))
            server.starttls.assert_called_once()
            server.login.assert_called_once()
            self.assertEqual(server.send_message.call_args.args[0]["To"],"demo@example.invalid")
        with patch.dict(os.environ,{"JANSETU_SMTP_PORT":"465"}),patch.object(n.smtplib,"SMTP_SSL",return_value=server) as direct:
            self.assertEqual(n._email("demo@example.invalid","generic"),("accepted",None))
            direct.assert_called_once()


if __name__=="__main__":
    unittest.main()
