import tempfile
import unittest
from pathlib import Path
from fastapi.testclient import TestClient
from backend.main import create_app

class PortalTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.client = TestClient(create_app(Path(self.tmp.name) / "test.db",enforce_auth=False))
        self.client.__enter__()

    def tearDown(self):
        self.client.__exit__(None,None,None)
        self.tmp.cleanup()

    def test_seed_is_idempotent_and_analytics_match(self):
        self.assertEqual(self.client.post("/api/demo/seed").json(), {"inserted": 5})
        self.assertEqual(self.client.post("/api/demo/seed").json(), {"inserted": 0})
        overview = self.client.get("/api/overview").json()
        self.assertEqual(overview["total"], 5)
        self.assertEqual(overview["events"], 10)
        self.assertEqual(overview["counts"], {
            "Awaiting review":2, "Awaiting confirmation":1, "Closed":1, "Reopened":1})
        self.assertEqual(len(self.client.get("/api/audit").json()), 10)

    def test_draft_preview_does_not_create_ticket(self):
        result = self.client.post("/api/intake/preview", json={
            "locality":"Demo ward", "complaint":"Water pipeline leaking"})
        self.assertEqual(result.json()["category_hint"], "Water supply")
        self.assertEqual(self.client.get("/api/overview").json()["total"], 0)

    def test_sensitive_hint_and_unknown_require_manual_review(self):
        for complaint, review in [
            ("Fictional allegation of harassment", "Restricted review suggested"),
            ("Fictional issue without a recognized keyword", "Manual review required")]:
            result = self.client.post("/api/intake/preview", json={
                "locality":"Demo ward", "complaint":complaint}).json()
            self.assertEqual(result["category_hint"], "Needs classification")
            self.assertEqual(result["review"], review)

    def test_audit_omits_raw_resolution_notes(self):
        case = self.client.post("/api/tickets", json={"locality":"Fictional ward","complaint":"Fictional issue"}).json()
        self.client.post(f"/api/tickets/{case['id']}/decisions",
                         json={"action":"resolve","note":"DO NOT EXPOSE THIS NOTE"})
        raw = self.client.get("/api/audit").text
        self.assertNotIn("DO NOT EXPOSE", raw)
        self.assertIn("Awaiting confirmation", raw)
