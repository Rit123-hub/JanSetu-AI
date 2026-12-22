"""Real sklearn fit/evaluation and JSON inference; mocked policy provider."""
from pathlib import Path
from datetime import datetime,timedelta,timezone
import json
import os
import tempfile
import unittest
from unittest.mock import patch
from fastapi.testclient import TestClient
from backend.agents import predictive_agent as agent
from backend.core.database import transaction
from backend.main import create_app
from backend.services import datasets,policy,predictive
from tests.test_policy_agent import response


class PredictiveTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.training_temp=tempfile.TemporaryDirectory()
        cls.source=Path(cls.training_temp.name)/"sla_model.json"
        cls.ds=datasets.load_datasets()
        cls.artifact=agent.train(cls.ds,cls.source)
    @classmethod
    def tearDownClass(cls):
        cls.training_temp.cleanup()

    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.db=Path(self.tmp.name)/"demo.db"
        self.model=Path(self.tmp.name)/"sla_model.json"
        self.model.write_bytes(self.source.read_bytes())
        self.env=patch.dict(os.environ,{"JANSETU_SLA_MODEL":str(self.model),"GEMINI_API_KEY":"fake-test-key","JANSETU_POLICY_THRESHOLD":"0.85"})
        self.env.start()
        self.client=TestClient(create_app(self.db,enforce_auth=False))
        self.client.__enter__()

    def tearDown(self):
        self.client.__exit__(None,None,None)
        self.env.stop()
        self.tmp.cleanup()

    def ticket(self,category="C001",confidence=.97,consent=True):
        with patch("backend.agents.policy_agent.httpx.post",return_value=response(category,confidence)):
            r=self.client.post("/api/tickets",json={"complaint":"Fictional issue UNIQUE_CURRENT_TEXT","locality":"Demo Ward 04","policy_consent":consent})
        self.assertEqual(r.status_code,201)
        return r.json()["id"]

    def predict(self,ticket):
        r=self.client.post(f"/api/predictive/tickets/{ticket}/predict")
        self.assertEqual(r.status_code,200,r.text)
        return r.json()

    def backdate(self,ticket,hours):
        stamp=(datetime.now(timezone.utc)-timedelta(hours=hours)).isoformat()
        with transaction(self.db,write=True) as db:
            db.execute("UPDATE events SET created=? WHERE ticket=? AND note='Complaint submitted'",(stamp,ticket))

    def test_real_training_holdout_and_features(self):
        rows=agent.observations(self.ds)
        train,test,cutoff=agent.chronological_split(rows)
        self.assertEqual((len(rows),len(train),len(test)),(435,346,87))
        self.assertTrue(all(r["resolved"]<cutoff and r["submitted"]<cutoff for r in train))
        self.assertTrue(all(r["submitted"]>=cutoff for r in test))
        self.assertTrue(all(not r["rule"].sensitive and not r["rule"].identity_hiding for r in rows))
        self.assertTrue(set(r["id"] for r in train).isdisjoint(r["id"] for r in test))
        features=self.artifact["features"]
        self.assertTrue(all(n.startswith(("category:","department:","priority:")) or n=="sla_days_div_10" for n in features))
        self.assertIn("median_baseline_mae_days",self.artifact["evaluation"]["metrics"])
        self.assertIn("roc_auc",self.artifact["evaluation"]["metrics"])
        a=agent.load(self.ds,self.model)
        days,risk=agent.predict(a,self.ds.categories["C001"])
        self.assertGreaterEqual(days,0)
        self.assertTrue(0<=risk<=1)

    def test_predictions_persist_and_no_cloud_or_status_changes(self):
        ticket=self.ticket()
        prior=self.client.get(f"/api/tickets/{ticket}").json()
        with patch("backend.agents.policy_agent.httpx.post") as post:
            r=self.predict(ticket);post.assert_not_called()
        self.assertEqual(r["run"]["status"],"predicted")
        self.assertEqual(r["run"]["actor"],"AI_SYSTEM")
        self.assertIsNotNone(r["forecast"]["breach_score"])
        self.assertEqual(r["forecast"]["sla_days"],5)
        self.assertEqual(self.client.get(f"/api/tickets/{ticket}").json(),prior)
        ov=self.client.get("/api/predictive/overview").json()
        self.assertEqual(ov["monitored"],1)
        self.assertEqual(ov["forecasts"][0]["run_id"],r["run"]["run_id"])
        self.assertEqual(ov["runs"],1)
        audit=self.client.get("/api/predictive/runs").json()[0]
        self.assertEqual(audit["alert_band"],r["forecast"]["band"])
        self.assertNotIn("UNIQUE_CURRENT_TEXT",json.dumps(audit))
        self.assertNotIn("Demo Ward",json.dumps(audit))
        self.assertNotIn("fake-test-key",json.dumps(audit))

    def test_deadline_overrides_lowest_risk_even_without_model(self):
        # Category C014 has a 15-day SLA and a lower model score.
        t=self.ticket("C014")
        self.backdate(t,16*24)
        r=self.predict(t)
        self.assertEqual(r["forecast"]["band"],"overdue")
        self.assertLess(r["forecast"]["remaining_hours"],0)
        self.model.unlink()
        overview=self.client.get("/api/predictive/overview").json()
        self.assertEqual(overview["counts"]["overdue"],1)
        self.assertIsNone(overview["forecasts"][0]["breach_score"])
        self.assertEqual(self.predict(t)["run"]["status"],"deadline_only")

    def test_due_soon_computed_from_submission_not_reported_duration(self):
        t=self.ticket("C001")
        self.backdate(t,4*24+12)
        r=self.predict(t)
        self.assertEqual(r["forecast"]["band"],"due_soon")
        self.assertTrue(11.9<r["forecast"]["remaining_hours"]<12.1)

    def test_batch_skips_protected_uncertain_closed_and_pending_verification(self):
        safe=self.ticket()
        sensitive=self.ticket("C017")
        uncertain=self.ticket("C001",confidence=.4)
        unassessed=self.ticket(consent=False)
        closed=self.ticket()
        pending=self.ticket()
        with transaction(self.db,write=True) as db:
            db.execute("UPDATE tickets SET status='Closed' WHERE id=?",(closed,))
            db.execute("UPDATE tickets SET status='Awaiting confirmation' WHERE id=?",(pending,))
        with patch("backend.agents.policy_agent.httpx.post") as cloud:
            r=self.client.post("/api/predictive/refresh");cloud.assert_not_called()
        self.assertEqual(r.status_code,200)
        self.assertEqual(r.json()["scored"],1)
        self.assertEqual(r.json()["review_excluded"],3)
        ov=self.client.get("/api/predictive/overview").json()
        self.assertEqual([f["ticket_id"] for f in ov["forecasts"]],[safe])
        self.assertEqual(ov["verification_pending"],1)
        for ticket in (sensitive,uncertain,unassessed,closed,pending):
            result=self.predict(ticket)
            self.assertEqual(result["run"]["status"],"blocked")
            self.assertIsNone(result["forecast"])

    def test_reclassification_hides_previous_forecast_and_audit_score(self):
        ticket=self.ticket()
        self.predict(ticket)
        with patch("backend.agents.policy_agent.httpx.post",return_value=response("C017",.99)):
            policy.assess(self.db,ticket,True)
        self.assertEqual(self.client.get("/api/predictive/overview").json()["forecasts"],[])
        run=self.client.get("/api/predictive/runs").json()[0]
        self.assertEqual(run["status"],"withheld")
        self.assertIsNone(run["breach_score"])
        self.assertIsNone(run["demo_due_at"])

    def test_missing_and_stale_model_only_deadline(self):
        ticket=self.ticket()
        self.model.unlink()
        r=self.predict(ticket)
        self.assertEqual(r["run"]["status"],"deadline_only")
        self.assertIsNone(r["forecast"]["breach_score"])
        a=dict(self.artifact);a["fingerprint"]="wrong"
        self.model.write_text(json.dumps(a))
        ov=self.client.get("/api/predictive/overview").json()
        self.assertFalse(ov["model"]["ready"])
        self.assertIn("stale",ov["model"]["message"])
        self.assertEqual(self.predict(ticket)["run"]["status"],"deadline_only")

    def test_invalid_artifact_and_retraining_invalidates_saved_score(self):
        ticket=self.ticket()
        self.predict(ticket)
        a=dict(self.artifact);a["trained_at"]="2026-01-01T00:00:00+00:00"
        self.model.write_text(json.dumps(a))
        ov=self.client.get("/api/predictive/overview").json()
        self.assertTrue(ov["model"]["ready"])
        self.assertIsNone(ov["forecasts"][0]["breach_score"])
        self.model.write_text("{}")
        self.assertFalse(self.client.get("/api/predictive/overview").json()["model"]["ready"])

    def test_unknown_ticket_and_missing_dataset(self):
        self.assertEqual(self.client.post("/api/predictive/tickets/unknown/predict").status_code,404)
        ticket=self.ticket()
        with tempfile.TemporaryDirectory() as empty,patch.dict(os.environ,{"JANSETU_DATA_DIR":empty}):
            result=self.predict(ticket)
            self.assertEqual(result["run"]["status"],"blocked")
            self.assertEqual(self.client.get("/api/predictive/overview").json()["forecasts"],[])
