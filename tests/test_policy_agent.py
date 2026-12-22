import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import httpx
from fastapi.testclient import TestClient
from backend.main import create_app
from backend.services.datasets import load_datasets
from backend.agents import policy_agent as agent

def response(category="C009",confidence=.96,possible=False):
    return httpx.Response(200,request=httpx.Request("POST","https://generativelanguage.googleapis.com/v1beta/interactions"),json={
        "status":"completed","steps":[{"type":"model_output","content":[{"type":"text","text":json.dumps({
            "category_id":category,"confidence":confidence,"possible_sensitive":possible
        })}]}]})

class PolicyTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.client=TestClient(create_app(Path(self.temp.name)/"test.db",enforce_auth=False))
        self.client.__enter__()
        self.env=patch.dict(os.environ,{"GEMINI_API_KEY":"fake-test-key","JANSETU_POLICY_THRESHOLD":"0.85"})
        self.env.start()
    def tearDown(self):
        self.env.stop()
        self.client.__exit__(None,None,None)
        self.temp.cleanup()

    def submit(self,consent=True,text="A fictional streetlight is broken in Demo Ward 04."):
        result=self.client.post("/api/tickets",json={"locality":"Demo Ward 04","complaint":text,"policy_consent":consent})
        self.assertEqual(result.status_code,201)
        return result.json()

    def test_three_official_datasets_validate(self):
        result=self.client.get("/api/datasets/status").json()
        self.assertTrue(result["loaded"])
        self.assertEqual((result["categories"],result["departments"],result["historical_cases"]),(30,20,800))
        self.assertEqual(result["sensitive_categories"],5)
        self.assertEqual(len(self.client.get("/api/categories").json()),30)
        self.assertEqual(len(self.client.get("/api/departments").json()),20)
        self.assertNotIn("contact_email_demo",self.client.get("/api/departments").text)
        h=self.client.get("/api/history",params={"category_id":"C017","limit":5}).json()
        self.assertTrue(h["items"])
        self.assertTrue(all(x["complaint_text"]=="Restricted" for x in h["items"]))

    @patch("backend.agents.policy_agent.httpx.post")
    def test_no_consent_does_not_call_model(self,post):
        ticket=self.submit(False)
        post.assert_not_called()
        self.assertFalse(ticket["policy"]["eligible"])
        self.assertIn("AI_CONSENT_NOT_GRANTED",ticket["policy"]["rule_codes"])
        self.assertEqual(ticket["status"],"Awaiting review")

    @patch("backend.agents.policy_agent.httpx.post")
    def test_routine_uses_master_and_never_closes(self,post):
        post.return_value=response()
        ticket=self.submit()
        policy=ticket["policy"]
        self.assertTrue(policy["eligible"])
        self.assertEqual(policy["actor"],"AI_SYSTEM")
        self.assertEqual(policy["category"]["category_id"],"C009")
        self.assertEqual(policy["category"]["sla_days"],5)
        self.assertEqual(ticket["status"],"Awaiting review")
        self.assertEqual(policy["rule_codes"],["MASTER_ROUTINE_ELIGIBLE"])
        self.assertFalse(post.call_args.kwargs["json"]["store"])
        self.assertIn("catalogue",post.call_args.kwargs["json"]["input"])
        logs=self.client.get("/api/policy/runs").json()
        self.assertEqual(logs[0]["actor"],"AI_SYSTEM")
        self.assertNotIn("fictional streetlight is broken",str(logs))
        self.assertNotIn("fake-test-key",str(logs))

    @patch("backend.agents.policy_agent.httpx.post")
    def test_sensitive_master_overrides_high_confidence_and_masks_detail(self,post):
        post.return_value=response("C017",.99,False)
        ticket=self.submit(text="Fictional confidential harassment concern at a demo locality.")
        p=ticket["policy"]
        self.assertTrue(p["restricted"])
        self.assertFalse(p["eligible"])
        self.assertTrue(p["category"]["identity_hiding"])
        self.assertIn("MASTER_SENSITIVE",p["rule_codes"])
        self.assertIn("MASTER_IDENTITY_HIDING",p["rule_codes"])
        self.assertEqual(ticket["locality"],"Restricted locality")
        self.assertNotIn("confidential harassment",ticket["complaint"])
        self.assertEqual(self.client.get("/api/queue").json()[0]["locality"],"Restricted locality")
        self.assertEqual(self.client.get("/api/overview").json()["tickets"][0]["locality"],"Restricted locality")
        for action in ("resolve","confirm","reopen"):
            self.assertEqual(self.client.post(f"/api/tickets/{ticket['id']}/decisions",json={"action":action,"note":"test"}).status_code,403)
        self.assertEqual(self.client.get(f"/api/tickets/{ticket['id']}").json()["status"],"Awaiting review")

    @patch("backend.agents.policy_agent.httpx.post")
    def test_low_confidence_unknown_and_possible_sensitive(self,post):
        for variant,expected in [(response("C009",.5),"LOW_CONFIDENCE"),(response("UNKNOWN",.99),"UNKNOWN_CATEGORY"),(response("C009",.98,True),"POSSIBLE_SENSITIVE")]:
            post.return_value=variant
            ticket=self.submit()
            self.assertFalse(ticket["policy"]["eligible"])
            self.assertIn(expected,ticket["policy"]["rule_codes"])

    @patch("backend.agents.policy_agent.httpx.post")
    def test_restriction_is_sticky(self,post):
        post.return_value=response("C017")
        ticket=self.submit()
        post.return_value=response("C009")
        p=self.client.post(f"/api/policy/tickets/{ticket['id']}",json={"consent":True}).json()
        self.assertTrue(p["restricted"])
        self.assertFalse(p["eligible"])
        self.assertIn("PREVIOUS_RESTRICTION_RETAINED",p["rule_codes"])

    @patch("backend.agents.policy_agent.httpx.post")
    def test_provider_failure_keeps_ticket_for_review(self,post):
        post.side_effect=httpx.ConnectError("provider unavailable")
        ticket=self.submit()
        self.assertFalse(ticket["policy"]["eligible"])
        self.assertIn("CLASSIFICATION_UNAVAILABLE",ticket["policy"]["rule_codes"])
        self.assertEqual(ticket["status"],"Awaiting review")

    @patch("backend.agents.policy_agent.httpx.post")
    def test_missing_master_fails_closed(self,post):
        with tempfile.TemporaryDirectory() as empty,patch.dict(os.environ,{"JANSETU_DATA_DIR":empty}):
            ticket=self.submit()
            self.assertFalse(ticket["policy"]["eligible"])
            self.assertIn("MASTER_UNAVAILABLE",ticket["policy"]["rule_codes"])
            self.assertFalse(self.client.get("/api/datasets/status").json()["loaded"])
            post.assert_not_called()
