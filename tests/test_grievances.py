import tempfile
import unittest
from pathlib import Path
from fastapi.testclient import TestClient
from backend.main import create_app

class GrievanceTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db = Path(self.tmp.name) / "test.db"
        self.client = TestClient(create_app(self.db,enforce_auth=False))
        self.client.__enter__()

    def tearDown(self):
        self.client.__exit__(None, None, None)
        self.tmp.cleanup()

    def submit(self):
        result = self.client.post("/api/tickets", json={
            "locality": "Demo locality", "complaint": "A fictional pipe is leaking."
        })
        self.assertEqual(result.status_code, 201)
        return result.json()["id"]

    def decision(self, ticket, action, note=""):
        return self.client.post(f"/api/tickets/{ticket}/decisions",
                                json={"action": action, "note": note})

    def test_health_and_home(self):
        self.assertEqual(self.client.get("/health").json()["status"], "ok")
        self.assertEqual(self.client.get("/").status_code, 200)

    def test_submission_tracking_queue(self):
        ticket = self.submit()
        self.assertEqual(self.client.get(f"/api/tickets/{ticket}").json()["status"], "Awaiting review")
        self.assertIn(ticket, [x["id"] for x in self.client.get("/api/queue").json()])

    def test_closed_reopen_and_event_history(self):
        ticket = self.submit()
        self.assertEqual(self.decision(ticket, "resolve", "Fictional repair").json()["status"], "Awaiting confirmation")
        self.assertEqual(self.decision(ticket, "reopen").json()["status"], "Reopened")
        self.assertEqual(self.decision(ticket, "resolve", "Fictional follow-up").status_code, 200)
        closed = self.decision(ticket, "confirm").json()
        self.assertEqual(closed["status"], "Closed")
        self.assertEqual(len(closed["events"]), 5)
        self.assertEqual(self.client.get("/api/queue").json(), [])

    def test_bad_transition(self):
        ticket = self.submit()
        self.assertEqual(self.decision(ticket, "confirm").status_code, 409)
        self.assertEqual(len(self.client.get(f"/api/tickets/{ticket}").json()["events"]), 1)

    def test_resolution_requires_note(self):
        ticket = self.submit()
        self.assertEqual(self.decision(ticket, "resolve", " ").status_code, 422)

    def test_invalid_payload_and_missing_ticket(self):
        self.assertEqual(self.client.post("/api/tickets", json={"locality":" ", "complaint":"x"}).status_code, 422)
        self.assertEqual(self.client.get("/api/tickets/missing").status_code, 404)
        self.assertEqual(self.decision("missing", "reopen").status_code, 404)

    def test_persistence(self):
        ticket = self.submit()
        with TestClient(create_app(self.db,enforce_auth=False)) as second:
            self.assertEqual(second.get(f"/api/tickets/{ticket}").status_code, 200)

    def test_distinct_tracking_ids(self):
        self.assertNotEqual(self.submit(), self.submit())

if __name__ == "__main__":
    unittest.main()
