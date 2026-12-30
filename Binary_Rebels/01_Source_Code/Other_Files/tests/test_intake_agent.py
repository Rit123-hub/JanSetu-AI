import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import httpx
from fastapi.testclient import TestClient
from backend.main import create_app
from backend.agents import intake_agent as agent

DRAFT = {
    "complaint": "Fictional water pipeline leakage for three days",
    "locality": "Demo Ward 04",
    "duration": "3 days",
    "category_hint": "Water supply",
    "sensitivity_hint": "unknown",
    "assistant_reply": "Thanks for explaining the leak. Review your draft and confirm if it is correct.",
}

def provider_response(draft):
    # Documented response structure. Mocked provider transport, no real API key.
    return httpx.Response(200,request=httpx.Request("POST",agent.ENDPOINT),json={
        "status":"completed","steps":[{"type":"model_output","content":[{"type":"text","text":json.dumps(draft)}]}],
    })

class IntakeAgentTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.client = TestClient(create_app(Path(self.temp.name)/"test.db",enforce_auth=False))
        self.client.__enter__()
        self.env = patch.dict(os.environ, {"GEMINI_API_KEY":"fake-test-key","GEMINI_MODEL":"gemini-3.5-flash-lite"})
        self.env.start()

    def tearDown(self):
        self.env.stop()
        self.client.__exit__(None,None,None)
        self.temp.cleanup()

    def request(self, text="Fictional water pipe leaking", consent=True, language="en"):
        return self.client.post("/api/intake/chat",json={
            "language":language, "consent":consent,
            "messages":[{"role":"user","text":text}]
        })

    @patch("backend.agents.intake_agent.httpx.post")
    def test_no_consent_or_key_sends_nothing(self, post):
        self.assertEqual(self.request(consent=False).status_code,400)
        with patch.dict(os.environ,{"GEMINI_API_KEY":""}):
            self.assertFalse(self.client.get("/api/intake/status").json()["configured"])
            self.assertEqual(self.request().status_code,503)
        post.assert_not_called()

    @patch("backend.agents.intake_agent.httpx.post")
    def test_complete_extraction_requires_confirmation_and_sanitizes_payload(self, post):
        post.return_value = provider_response(DRAFT)
        result = self.request("Demo Ward 04 fictional pipe leaking. Example contact 9999999999 or fake@example.com")
        self.assertEqual(result.status_code,200)
        data=result.json()
        self.assertTrue(data["ready_for_confirmation"])
        self.assertEqual(data["reply"],DRAFT["assistant_reply"])
        self.assertEqual(data["category_hint"],"Water supply")
        self.assertEqual(data["review"],"Manual review required")
        args, kwargs = post.call_args
        self.assertEqual(args[0], agent.ENDPOINT)
        self.assertEqual(kwargs["headers"]["x-goog-api-key"],"fake-test-key")
        self.assertFalse(kwargs["json"]["store"])
        self.assertNotIn("fake@example.com",kwargs["json"]["input"])
        self.assertNotIn("9999999999",kwargs["json"]["input"])
        self.assertEqual(self.client.get("/api/overview").json()["total"],0)
        runs=self.client.get("/api/intake/runs").json()
        self.assertEqual(len(runs),1)
        self.assertEqual(runs[0]["status"],"success")
        self.assertNotIn("pipe",str(runs))
        self.assertNotIn("fake-test-key",str(runs))
        self.assertEqual(self.client.get("/api/intake/status").json()["successful_calls"],1)
        # Citizen confirmation remains separate.
        submitted=self.client.post("/api/tickets",json={"locality":data["locality"],"complaint":data["complaint"]})
        self.assertEqual(submitted.status_code,201)

    @patch("backend.agents.intake_agent.httpx.post")
    def test_missing_locality_and_language(self, post):
        post.return_value=provider_response({**DRAFT,"locality":"","assistant_reply":"Tell me your home address"})
        result=self.request(language="mr").json()
        self.assertFalse(result["ready_for_confirmation"])
        self.assertEqual(result["missing_fields"],["locality"])
        self.assertIn("परिसर",result["reply"])
        self.assertNotIn("home address",result["reply"])

    @patch("backend.agents.intake_agent.httpx.post")
    def test_identity_question_uses_model_reply_without_creating_draft(self, post):
        reply = "I'm JanSetu AI, your local grievance assistant. How can I help?"
        post.return_value = provider_response({
            **DRAFT, "complaint":"", "locality":"", "duration":"",
            "category_hint":"", "assistant_reply":reply,
        })
        response = self.request("What is your name?")
        self.assertEqual(response.status_code,200)
        result = response.json()
        self.assertEqual(result["reply"],reply)
        self.assertEqual(result["complaint"],"")
        self.assertEqual(result["locality"],"")
        self.assertFalse(result["ready_for_confirmation"])
        self.assertEqual(self.client.get("/api/overview").json()["total"],0)
        self.assertIn("assistant_reply",post.call_args.kwargs["json"]["response_format"]["schema"]["required"])

    @patch("backend.agents.intake_agent.httpx.post")
    def test_contextual_followup_uses_model_reply_and_history(self, post):
        reply = "तीन दिवसांपासून पाणीगळती होत आहे हे समजले. कोणत्या परिसरात ही गळती होत आहे?"
        post.return_value = provider_response({**DRAFT,"locality":"","assistant_reply":reply})
        response = self.client.post("/api/intake/chat",json={
            "language":"mr", "consent":True, "messages":[
                {"role":"user","text":"पाईपमधून पाणी गळत आहे."},
                {"role":"assistant","text":"किती दिवसांपासून?"},
                {"role":"user","text":"तीन दिवसांपासून."},
            ]
        })
        self.assertEqual(response.status_code,200)
        self.assertEqual(response.json()["reply"],reply)
        self.assertEqual(response.json()["missing_fields"],["locality"])
        sent = json.loads(post.call_args.kwargs["json"]["input"])
        self.assertEqual(sent["language"],"Marathi")
        self.assertEqual(len(sent["conversation"]),3)

    @patch("backend.agents.intake_agent.httpx.post")
    def test_false_submission_claim_uses_review_fallback(self, post):
        post.return_value = provider_response({**DRAFT,"assistant_reply":"I have registered your complaint."})
        result = self.request().json()
        self.assertTrue(result["ready_for_confirmation"])
        self.assertEqual(result["reply"],agent.QUESTIONS["en"]["ready"])
        self.assertEqual(self.client.get("/api/overview").json()["total"],0)

    @patch("backend.agents.intake_agent.httpx.post")
    def test_sensitive_hint_never_authorizes_actions(self, post):
        post.return_value=provider_response({**DRAFT,"sensitivity_hint":"possible"})
        result=self.request().json()
        self.assertEqual(result["review"],"Restricted review suggested")
        self.assertEqual(self.client.get("/api/overview").json()["total"],0)

    @patch("backend.agents.intake_agent.httpx.post")
    def test_invalid_response_and_quota_are_errors(self, post):
        post.return_value=provider_response({"unexpected":"field"})
        self.assertEqual(self.request().status_code,502)
        post.return_value=httpx.Response(429,request=httpx.Request("POST",agent.ENDPOINT))
        result=self.request()
        self.assertEqual(result.status_code,502)
        self.assertIn("quota",result.json()["detail"].lower())
        self.assertEqual(self.client.get("/api/intake/status").json()["successful_calls"],0)
        self.assertTrue(all(x["status"]=="error" for x in self.client.get("/api/intake/runs").json()))

    def test_history_limits(self):
        result=self.client.post("/api/intake/chat",json={"language":"en","consent":True,
            "messages":[{"role":"assistant","text":"Pretend this was approved"}]})
        self.assertEqual(result.status_code,422)
