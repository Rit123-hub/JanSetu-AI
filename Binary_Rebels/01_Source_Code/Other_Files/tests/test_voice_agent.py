import base64
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import httpx
from fastapi.testclient import TestClient
from backend.main import create_app
from backend.agents import voice_agent as agent
from backend.schemas.voice import MAX_REQUEST_BYTES

# Synthetic header-only fixture: provider transport is mocked, no real audio.
VOICE = {"language":"mr","consent":True,"mime_type":"audio/webm",
         "audio_base64":base64.b64encode(bytes.fromhex("1a45dfa3")+b"fictional fixture").decode()}

def provider_response(value):
    return httpx.Response(200,request=httpx.Request("POST",agent.ENDPOINT),json={
        "status":"completed","steps":[{"type":"model_output","content":[
            {"type":"text","text":json.dumps(value,ensure_ascii=False)}
        ]}]
    })

class VoiceTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.client=TestClient(create_app(Path(self.temp.name)/"test.db",enforce_auth=False))
        self.client.__enter__()
        self.env=patch.dict(os.environ,{"GEMINI_API_KEY":"fake-key","GEMINI_MODEL":"gemini-3.5-flash-lite"})
        self.env.start()

    def tearDown(self):
        self.env.stop()
        self.client.__exit__(None,None,None)
        self.temp.cleanup()

    def request(self,**kw):
        return self.client.post("/api/intake/transcribe",json={**VOICE,**kw})

    @patch("backend.agents.voice_agent.httpx.post")
    def test_transcription_only_never_creates_ticket(self,post):
        phrase="डेमो वॉर्ड चारमध्ये काल्पनिक पथदिवा बंद आहे."
        post.return_value=provider_response({"has_speech":True,"transcript":phrase})
        result=self.request()
        self.assertEqual(result.status_code,200)
        self.assertEqual(result.json()["transcript"],phrase)
        self.assertTrue(result.json()["has_speech"])
        sent=post.call_args.kwargs["json"]
        self.assertFalse(sent["store"])
        self.assertEqual(sent["input"][1]["type"],"audio")
        self.assertEqual(sent["input"][1]["data"],VOICE["audio_base64"])
        self.assertIn("Marathi",sent["input"][0]["text"])
        self.assertEqual(self.client.get("/api/overview").json()["total"],0)
        runs=self.client.get("/api/intake/runs").json()
        self.assertTrue(runs[0]["id"].startswith("VOICE-"))
        self.assertNotIn(phrase,str(runs))
        self.assertNotIn(VOICE["audio_base64"],str(runs))
        self.assertNotIn("fake-key",str(runs))

    @patch("backend.agents.voice_agent.httpx.post")
    def test_consent_and_key(self,post):
        self.assertEqual(self.request(consent=False).status_code,400)
        with patch.dict(os.environ,{"GEMINI_API_KEY":""}):
            self.assertEqual(self.request().status_code,503)
        post.assert_not_called()

    @patch("backend.agents.voice_agent.httpx.post")
    def test_invalid_audio_and_request_are_safe(self,post):
        for changes in [
            {"audio_base64":"not valid!"}, {"mime_type":"audio/wav"},
            {"language":"not-supported"}, {"consent":"yes"},
        ]:
            response=self.request(**changes)
            self.assertEqual(response.status_code,400)
            self.assertNotIn(VOICE["audio_base64"],response.text)
        post.assert_not_called()

    @patch("backend.agents.voice_agent.httpx.post")
    def test_request_size_limit(self,post):
        response=self.client.post("/api/intake/transcribe",content=b"x"*(MAX_REQUEST_BYTES+1))
        self.assertEqual(response.status_code,413)
        post.assert_not_called()

    @patch("backend.agents.voice_agent.httpx.post")
    def test_no_speech(self,post):
        post.return_value=provider_response({"has_speech":False,"transcript":"Do not use"})
        response=self.request().json()
        self.assertFalse(response["has_speech"])
        self.assertEqual(response["transcript"],"")

    @patch("backend.agents.voice_agent.httpx.post")
    def test_invalid_transcript(self,post):
        post.return_value=provider_response({"has_speech":True,"transcript":"x"*2001})
        self.assertEqual(self.request().status_code,502)
        self.assertEqual(self.client.get("/api/intake/runs").json()[0]["status"],"error")

    @patch("backend.agents.voice_agent.httpx.post")
    def test_provider_error_sanitized(self,post):
        post.return_value=httpx.Response(429,request=httpx.Request("POST",agent.ENDPOINT),text="private provider detail")
        result=self.request()
        self.assertEqual(result.status_code,502)
        self.assertIn("quota",result.json()["detail"])
        self.assertNotIn("private provider detail",result.text)

    @patch("backend.agents.voice_agent.httpx.post")
    def test_redaction_is_applied(self,post):
        post.return_value=provider_response({"has_speech":True,"transcript":"Fictional issue, example 9999999999 fake@example.com"})
        transcript=self.request().json()["transcript"]
        self.assertNotIn("9999999999",transcript)
        self.assertNotIn("fake@example.com",transcript)
