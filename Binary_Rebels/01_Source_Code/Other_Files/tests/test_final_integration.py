"""Integration with default authorization, real SQLite/services, controlled LLM/vector responses."""
import os,json,tempfile,time,unittest
from pathlib import Path
from unittest.mock import patch
import httpx
from fastapi.testclient import TestClient
from backend.main import create_app
from backend.core.database import transaction
from backend.agents import memory_agent
from backend.services import policy
from backend.workflows import orchestrator,monitor
from backend.observability import langfuse
from tests.test_duplicate_agent import stub_embedding
from tests.test_policy_agent import response

class FinalIntegration(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.db=Path(self.temp.name)/"demo.db"
        self.index=Path(self.temp.name)/"memory.npz"
        self.env=patch.dict(os.environ,{"JANSETU_OFFICER_PASSWORD":"private-demo-password",
            "GEMINI_API_KEY":"fake-test-key","JANSETU_POLICY_THRESHOLD":"0.85",
            "JANSETU_MEMORY_INDEX":str(self.index),"JANSETU_LANGFUSE_EXPORT":"0"})
        self.env.start()
        self.client=TestClient(create_app(self.db,monitor_enabled=False));self.client.__enter__()
        memory_agent.build_index(path=self.index,embed=stub_embedding)
        self.enc=patch("backend.agents.memory_agent.encode",side_effect=stub_embedding);self.enc.start()
    def tearDown(self):
        self.enc.stop();self.client.__exit__(None,None,None);self.env.stop();self.temp.cleanup()
    def login(self):
        r=self.client.post("/api/auth/login",json={"password":"private-demo-password"})
        self.assertEqual(r.status_code,200,r.text)
        self.assertIn("HttpOnly",r.headers["set-cookie"]);self.assertIn("SameSite=strict",r.headers["set-cookie"])
    def ticket(self,category="C001",loc="Demo Ward 04",consent=True):
        with patch("backend.agents.policy_agent.httpx.post",return_value=response(category,.99)):
            r=self.client.post("/api/tickets",json={"complaint":"Fictional pothole UNIQUE_TEST_TEXT","locality":loc,"policy_consent":consent})
        self.assertEqual(r.status_code,201,r.text)
        return r.json()
    def queue(self,t,execute=True):
        r=self.client.post("/api/workflows/tickets/"+t,json={"execute_mock":execute,"confirm_mock":execute})
        self.assertEqual(r.status_code,202,r.text);return r.json()
    def get(self,t):return self.client.get("/api/tickets/"+t).json()
    def test_officer_allowlist_login_logout_and_csrf(self):
        for path in ("/api/overview","/api/queue","/api/actions/overview","/api/workflows/overview","/api/history","/api/intake/runs"):
            self.assertEqual(self.client.get(path).status_code,401)
        self.assertEqual(self.client.post("/api/demo/seed").status_code,401)
        self.assertEqual(self.client.post("/api/auth/login",json={"password":"bad"}).status_code,401)
        self.login();self.assertEqual(self.client.get("/api/overview").status_code,200)
        self.assertEqual(self.client.post("/api/demo/seed",headers={"Origin":"https://evil.example"}).status_code,403)
        self.client.post("/api/auth/logout")
        self.assertEqual(self.client.get("/api/overview").status_code,401)
    def test_password_missing_fails_closed_and_no_validation_echo(self):
        with patch.dict(os.environ,{"JANSETU_OFFICER_PASSWORD":""}):
            self.assertEqual(self.client.post("/api/auth/login",json={"password":"any"}).status_code,503)
        r=self.client.post("/api/auth/login",json={"password":"SECRET"*100})
        self.assertEqual(r.status_code,422);self.assertNotIn("SECRET",r.text)
    def test_citizen_code_and_role_separation(self):
        a=self.ticket();b=self.ticket(loc="Demo Ward 08");t=a["id"];code=a["verification_code"]
        self.assertTrue(code);self.assertIsNone(self.get(t)["verification_code"])
        with transaction(self.db) as db:
            self.assertNotEqual(db.execute("SELECT token_hash FROM citizen_capabilities WHERE ticket=?",(t,)).fetchone()[0],code)
        self.assertEqual(self.client.post("/api/tickets/"+t+"/decisions",json={"action":"resolve","note":"demo"}).status_code,401)
        self.login()
        self.assertEqual(self.client.post("/api/tickets/"+t+"/decisions",json={"action":"resolve","note":"fictional"}).status_code,200)
        self.client.post("/api/auth/logout")
        for c in ("",b["verification_code"]):
            self.assertEqual(self.client.post("/api/tickets/"+t+"/decisions",json={"action":"confirm","verification_code":c}).status_code,403)
        self.assertEqual(self.client.post("/api/tickets/"+t+"/decisions",json={"action":"confirm","verification_code":code}).json()["status"],"Closed")
    def test_integrated_workflow_and_citizen_confirmation(self):
        a=self.ticket();t=a["id"];self.login()
        self.assertEqual(self.client.post("/api/workflows/tickets/"+t,json={"execute_mock":True}).status_code,400)
        self.queue(t,False)
        self.assertEqual(self.client.post("/api/workflows/tickets/"+t,json={}).status_code,409)
        r=orchestrator.process_next(self.db);self.assertEqual(r["state"],"completed",r)
        self.assertEqual([s["agent"] for s in r["steps"]],list(range(1,7)))
        self.assertEqual(r["steps"][-1]["status"],"waiting")
        self.assertEqual(self.get(t)["status"],"Awaiting review")
        self.queue(t);r=orchestrator.process_next(self.db)
        self.assertEqual(r["state"],"completed",r)
        self.assertEqual(r["steps"][-1]["status"],"complete")
        self.assertTrue(r["steps"][-1]["output_summary"]["citizen_confirmation_required"])
        self.assertEqual(r["steps"][-1]["output_summary"]["mock_work_order_state"],"completed")
        self.assertEqual(self.get(t)["status"],"Awaiting confirmation")
        self.assertEqual(self.client.get("/api/actions/overview").json()["completed"],1)
        self.client.post("/api/auth/logout")
        self.assertEqual(self.client.post("/api/tickets/"+t+"/decisions",json={"action":"confirm","verification_code":a["verification_code"]}).json()["status"],"Closed")
    def test_workflow_blocks_sensitive_duplicates_and_missing_index(self):
        self.login()
        t=self.ticket("C017")["id"];self.queue(t)
        r=orchestrator.process_next(self.db);self.assertEqual(r["state"],"review")
        self.assertEqual([s["status"] for s in r["steps"]][2:],["skipped"]*4)
        for step in r["steps"][2:]:
            self.assertEqual(step["input_summary"]["processing"],"not_run")
            self.assertEqual(step["output_summary"]["reason"],"policy_review_required")
        a=self.ticket()["id"];self.ticket()
        self.queue(a);r=orchestrator.process_next(self.db)
        self.assertEqual(r["steps"][3]["status"],"review")
        self.assertEqual(r["steps"][5]["status"],"blocked")
        self.index.unlink();t=self.ticket(loc="Demo Ward 09")["id"];self.queue(t)
        r=orchestrator.process_next(self.db)
        self.assertEqual(r["state"],"review");self.assertEqual(r["steps"][5]["status"],"blocked")
        self.assertFalse(self.client.get("/api/actions/overview").json()["orders"])
    def test_monitor_and_opt_in_export_only_safe_metadata(self):
        t=self.ticket()["id"];self.login();self.queue(t,False)
        r=orchestrator.process_next(self.db)
        v=monitor.cycle(self.db);self.assertEqual(v["state"],"ok");self.assertEqual(v["monitored"],1)
        self.assertEqual(self.get(t)["status"],"Awaiting review")
        self.assertFalse(langfuse.export_next(self.db))
        with patch.dict(os.environ,{"JANSETU_LANGFUSE_EXPORT":"1","LANGFUSE_PROJECT_ID":"project-test","LANGFUSE_SECRET_KEY":"sk-lf-test"}):
            with patch("backend.observability.langfuse.httpx.post",return_value=httpx.Response(200,request=httpx.Request("POST","https://cloud.langfuse.com"),json={})) as call:
                self.assertTrue(langfuse.export_next(self.db))
                data=call.call_args.kwargs["json"];spans=data["resourceSpans"][0]["scopeSpans"][0]["spans"]
                self.assertEqual(len(spans),7)
                self.assertEqual(call.call_args.kwargs["headers"]["langfuse-project-id"],"project-test")
                self.assertEqual(call.call_args.kwargs["headers"]["x-langfuse-ingestion-version"],"4")
                for n, span in enumerate(spans):
                    attrs={a["key"]:a["value"]["stringValue"] for a in span["attributes"]}
                    self.assertEqual(attrs["langfuse.observation.type"],"span" if n==0 else "agent")
                    self.assertTrue(json.loads(attrs["langfuse.observation.input"]))
                    output=json.loads(attrs["langfuse.observation.output"])
                    self.assertEqual(output["status"],r["state"] if n==0 else r["steps"][n-1]["status"])
                    if n:
                        self.assertEqual(span["parentSpanId"],spans[0]["spanId"])
                        self.assertEqual(span["traceId"],spans[0]["traceId"])
                self.assertEqual(len({s["spanId"] for s in spans}),7)
                self.assertFalse(r["steps"][0]["output_summary"]["new_llm_call"])
                self.assertIsInstance(r["steps"][2]["output_summary"]["evidence_count"], int)
                self.assertIn(r["steps"][2]["output_summary"]["search_engine"], ("FAISS IndexFlatIP", "NumPy exact cosine"))
                self.assertIsInstance(r["steps"][3]["output_summary"]["records_compared"], int)
                self.assertIn(r["steps"][4]["output_summary"]["sla_alert_band"], ("overdue","due_soon","high_risk","monitor","unscored"))
                self.assertFalse(r["steps"][5]["output_summary"]["mock_execution_attempted"])
                for secret in (t,"UNIQUE_TEST_TEXT","Demo Ward","fake-test-key","project-test","sk-lf-test"):
                    self.assertNotIn(secret,json.dumps(data))
                self.assertEqual(self.client.get("/api/workflows/monitor").json()["export"]["counts"]["sent"],1)
    def test_export_failure_retry_stable_span_ids_and_progress_privacy(self):
        t=self.ticket()["id"];self.login();self.queue(t,False)
        r=orchestrator.process_next(self.db)
        first=langfuse.payload(r);second=langfuse.payload(r)
        self.assertEqual(first,second)
        with patch.dict(os.environ,{"JANSETU_LANGFUSE_EXPORT":"1","LANGFUSE_PROJECT_ID":"project-test","LANGFUSE_SECRET_KEY":"sk-lf-test"}):
            with patch("backend.observability.langfuse.httpx.post",side_effect=httpx.ConnectError("no network")):
                self.assertFalse(langfuse.export_next(self.db))
            self.assertEqual(self.client.get("/api/workflows/monitor").json()["export"]["counts"]["failed"],1)
            self.assertEqual(self.client.post("/api/workflows/retry-export").json()["requeued"],1)
            self.assertEqual(self.client.get("/api/workflows/monitor").json()["export"]["counts"]["not_sent"],1)
        self.client.post("/api/auth/logout")
        progress=self.client.get("/api/tickets/"+t+"/progress").json()
        self.assertEqual(set(progress),{"state","message"})
        self.assertEqual(self.client.get("/api/workflows/tickets/"+t).status_code,401)
    def test_policy_change_during_run_blocks_mock_action(self):
        t=self.ticket()["id"];self.login();self.queue(t)
        from backend.services import predictive
        original=predictive.predict_ticket
        def changed(path,ticket):
            with patch("backend.agents.policy_agent.httpx.post",return_value=response("C009",.99)):
                policy.assess(path,ticket,True)
            return original(path,ticket)
        with patch("backend.workflows.orchestrator.predictive.predict_ticket",side_effect=changed):
            r=orchestrator.process_next(self.db)
        self.assertEqual(r["steps"][-1]["status"],"blocked",r)
        self.assertEqual(self.get(t)["status"],"Awaiting review")
    def test_password_rotation_revokes_session(self):
        self.login()
        with patch.dict(os.environ,{"JANSETU_OFFICER_PASSWORD":"new-private-demo-password"}):
            self.assertEqual(self.client.get("/api/overview").status_code,401)
    def test_actual_background_queue(self):
        # Use a separate DB, worker enabled, default auth, no network export.
        with TestClient(create_app(Path(self.temp.name)/"worker.db",monitor_enabled=True)) as c:
            with patch("backend.agents.policy_agent.httpx.post",return_value=response("C001",.99)):
                t=c.post("/api/tickets",json={"locality":"Demo Ward 02","complaint":"Fictional pothole","policy_consent":True}).json()["id"]
            c.post("/api/auth/login",json={"password":"private-demo-password"})
            end=time.monotonic()+12
            while time.monotonic()<end:
                r=c.get("/api/workflows/tickets/"+t).json()
                if r and r["state"] not in ("queued","running"):break
                time.sleep(.25)
            self.assertEqual(r["state"],"completed",r)
            self.assertEqual(r["source"],"citizen_submission")
            self.assertEqual(r["steps"][-1]["status"],"waiting")
            self.assertTrue(c.get("/api/workflows/monitor").json()["cycles"])
if __name__=="__main__":unittest.main()
