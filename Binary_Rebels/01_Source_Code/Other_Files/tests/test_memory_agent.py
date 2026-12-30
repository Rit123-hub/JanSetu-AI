"""Exercise retrieval mechanics with controlled dense vectors, no model download.

The default implementation uses a real local E5 encoder. These tests do not
measure model quality or live Gemini availability.
"""
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import httpx
from fastapi.testclient import TestClient
from backend.agents import memory_agent as agent
from backend.main import create_app
from backend.services import datasets, memory, policy
from tests.test_policy_agent import response


def stub_embed(texts, kind):
    # Known direction for an exact deterministic numerical test. Not a production model.
    import numpy as np
    vectors = np.zeros((len(texts), agent.DIMENSION), dtype=np.float32)
    for i, text in enumerate(texts):
        vectors[i, 0 if "streetlight" in text.lower() or kind == "query" else 1] = 1
    return vectors


class IndexTests(unittest.TestCase):
    def setUp(self):
        self.ds = datasets.load_datasets()
        self.temp = tempfile.TemporaryDirectory()
        self.path = Path(self.temp.name)/"case_memory.npz"

    def tearDown(self):
        self.temp.cleanup()

    def test_build_excludes_protected_and_persists_dense_vectors(self):
        observed = []
        def embed(texts, kind):
            observed.extend(texts)
            self.assertEqual(kind, "passage")
            return stub_embed(texts, kind)
        result = agent.build_index(self.ds, path=self.path, embed=embed)
        self.assertEqual((result["indexed"], result["excluded"], result["dimension"]), (673,127,384))
        self.assertEqual(len(observed),673)
        rows, vectors = agent.load_index(self.ds,self.path)
        self.assertEqual(vectors.shape,(673,384))
        self.assertTrue(all(not datasets.field_bool(row["sensitive"]) and not datasets.field_bool(row["identity_hiding"]) for row in rows))
        self.assertFalse(any(row["complaint_text"] in observed for row in self.ds.history if row not in rows))
        self.assertTrue(self.path.exists())

    def test_rank_filters_policy_category_and_threshold(self):
        agent.build_index(self.ds,path=self.path,embed=stub_embed)
        matches, engine = agent.retrieve("Fictional streetlight not working","C009",self.ds,embed=stub_embed,path=self.path)
        self.assertEqual(len(matches),5)
        self.assertIn(engine,("FAISS IndexFlatIP","NumPy exact cosine"))
        self.assertTrue(all(m["category_id"]=="C009" and m["similarity"]>=agent.MIN_SIMILARITY for m in matches))
        self.assertEqual([m["similarity"] for m in matches],sorted([m["similarity"] for m in matches],reverse=True))
        # New protected category cannot retrieve anything even via direct helper.
        self.assertEqual(agent.retrieve("Fictional concern","C017",self.ds,embed=stub_embed,path=self.path)[0],[])
        self.assertEqual(agent.retrieve("Fictional concern","C008",self.ds,embed=stub_embed,path=self.path)[0],[])

    def test_missing_corrupt_or_stale_index_unavailable(self):
        with self.assertRaises(agent.MemoryUnavailable):
            agent.load_index(self.ds,self.path)
        self.path.write_bytes(b"corrupt")
        with self.assertRaises(agent.MemoryUnavailable):
            agent.load_index(self.ds,self.path)
        agent.build_index(self.ds,path=self.path,embed=stub_embed)
        self.ds.history[0]["complaint_text"] += " changed"
        with self.assertRaises(agent.MemoryUnavailable):
            agent.load_index(self.ds,self.path)

    def test_category_master_flags_override_history(self):
        self.ds.categories["C009"] = self.ds.categories["C009"].model_copy(update={"sensitive":True})
        safe = agent.allowed_history(self.ds)
        self.assertFalse(any(r["category_id"]=="C009" for r in safe))

    def test_reject_zero_wrong_shape_and_nan_vectors(self):
        import numpy as np
        for v in (np.zeros((1,384)),np.ones((1,3)),np.full((1,384),np.nan)):
            with self.assertRaises(agent.MemoryUnavailable):
                agent.normalized(v,1)


class MemoryAPITests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.db = Path(self.temp.name)/"db.sqlite"
        self.index = Path(self.temp.name)/"case_memory.npz"
        self.env = patch.dict(os.environ,{"JANSETU_MEMORY_INDEX":str(self.index),"GEMINI_API_KEY":"fake-test-key","JANSETU_POLICY_THRESHOLD":"0.85"})
        self.env.start()
        self.client = TestClient(create_app(self.db,enforce_auth=False))
        self.client.__enter__()
        agent.build_index(path=self.index,embed=stub_embed)
        self.enc = patch("backend.agents.memory_agent.encode",side_effect=stub_embed)
        self.encoder = self.enc.start()

    def tearDown(self):
        self.enc.stop()
        self.client.__exit__(None,None,None)
        self.env.stop()
        self.temp.cleanup()

    def ticket(self,category="C009",confidence=.96,consent=True):
        with patch("backend.agents.policy_agent.httpx.post",return_value=response(category,confidence)):
            result = self.client.post("/api/tickets",json={"locality":"Demo Ward 04","complaint":"Fictional streetlight not working UNIQUE_CURRENT_TEXT","policy_consent":consent})
        self.assertEqual(result.status_code,201)
        return result.json()["id"]

    def call(self,ticket,generate=False):
        response = self.client.post("/api/memory/tickets/"+ticket,json={"generate_brief":generate})
        self.assertEqual(response.status_code,200)
        return response.json()

    def test_status_retrieval_audit_no_case_mutation(self):
        status=self.client.get("/api/memory/status").json()
        self.assertTrue(status["ready"])
        self.assertEqual(status["indexed"],673)
        ticket=self.ticket()
        before=self.client.get("/api/tickets/"+ticket).json()
        with patch("backend.services.memory.httpx.post") as post:
            result=self.call(ticket)
            post.assert_not_called()
        self.assertEqual(result["run"]["status"],"success")
        self.assertEqual(result["run"]["actor"],"AI_SYSTEM")
        self.assertEqual(len(result["evidence"]),5)
        self.assertFalse(result["brief"])
        self.assertEqual(self.client.get("/api/tickets/"+ticket).json(),before)
        log=self.client.get("/api/memory/runs").json()[0]
        self.assertEqual(log["run_id"],result["run"]["run_id"])
        self.assertEqual(len(log["matches"]),5)
        self.assertNotIn("UNIQUE_CURRENT_TEXT",json.dumps(log))
        self.assertNotIn("fake-test-key",json.dumps(log))
        self.assertNotIn("resolution",log)

    def test_sensitive_unknown_and_no_consent_blocked_before_encoding(self):
        for args in ({"category":"C017"},{"category":"UNKNOWN"},{"confidence":.5},{"consent":False}):
            ticket=self.ticket(**args)
            self.encoder.reset_mock()
            with patch("backend.services.memory.httpx.post") as post:
                result=self.call(ticket,True)
                post.assert_not_called()
            self.assertEqual(result["run"]["status"],"blocked")
            self.assertEqual(result["evidence"],[])
            self.encoder.assert_not_called()

    def test_missing_index_returns_audited_error(self):
        ticket=self.ticket()
        self.index.unlink()
        result=self.call(ticket)
        self.assertEqual(result["run"]["status"],"error")
        self.assertEqual(result["evidence"],[])
        self.assertEqual(self.client.get("/api/tickets/"+ticket).json()["status"],"Awaiting review")

    def test_invalid_id_and_request(self):
        self.assertEqual(self.client.post("/api/memory/tickets/does-not-exist",json={}).status_code,404)
        ticket=self.ticket()
        self.assertEqual(self.client.post("/api/memory/tickets/"+ticket,json={"generate_brief":"false"}).status_code,422)

    def test_brief_citations_and_no_current_text_sent(self):
        # Controlled resolved historical evidence makes the generation test deterministic.
        ticket=self.ticket()
        row=next(r for r in datasets.load_datasets().history if r["category_id"]=="C009" and r["resolution_text"] and r["status"] in ("Closed","Resolved"))
        evidence=agent.evidence(row,.91)
        def reply(ids):
            return httpx.Response(200,request=httpx.Request("POST","https://generativelanguage.googleapis.com/v1beta/interactions"),json={
                "status":"completed","steps":[{"type":"model_output","content":[{"type":"text","text":json.dumps({"summary":"Historical records report an earlier service action.","citations":ids})}]}]})
        with patch("backend.agents.memory_agent.retrieve",return_value=([evidence],"NumPy exact cosine")),patch("backend.services.memory.httpx.post") as post:
            post.return_value=reply([row["grievance_id"]])
            result=self.call(ticket,True)
            self.assertEqual(result["run"]["brief_status"],"generated")
            self.assertEqual(result["brief"]["citations"],[row["grievance_id"]])
            request=post.call_args.kwargs["json"]
            self.assertFalse(request["store"])
            self.assertNotIn("UNIQUE_CURRENT_TEXT",request["input"])
            self.assertNotIn("Demo Ward",request["input"])
            post.return_value=reply(["GRV-FAKE"])
            result=self.call(ticket,True)
            self.assertEqual(result["run"]["brief_status"],"unavailable")
            self.assertIsNone(result["brief"])
            post.side_effect=httpx.ConnectError("offline")
            result=self.call(ticket,True)
            self.assertEqual(result["run"]["status"],"success")
            self.assertIsNone(result["brief"])

    def test_concurrent_restriction_discards_matches(self):
        ticket=self.ticket()
        original=agent.retrieve
        def changed(*args,**kwargs):
            result=original(*args,**kwargs)
            with patch("backend.agents.policy_agent.httpx.post",return_value=response("C017",.96)):
                policy.assess(self.db,ticket,True)
            return result
        with patch("backend.agents.memory_agent.retrieve",side_effect=changed):
            result=self.call(ticket)
        self.assertEqual(result["run"]["status"],"blocked")
        self.assertEqual(result["evidence"],[])

    def test_restricted_later_hides_old_match_ids_in_audit(self):
        ticket=self.ticket()
        self.assertTrue(self.call(ticket)["evidence"])
        with patch("backend.agents.policy_agent.httpx.post",return_value=response("C017",.96)):
            policy.assess(self.db,ticket,True)
        self.assertEqual(self.client.get("/api/memory/runs").json()[0]["matches"],[])
