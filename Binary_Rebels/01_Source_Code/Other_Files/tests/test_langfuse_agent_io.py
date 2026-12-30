import copy
import importlib.util
import json
import sqlite3
import sys
import tempfile
import time
import types
import unittest
from contextlib import contextmanager
from pathlib import Path
from backend.core import input_guard
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[1]
PRIVATE = "PRIVATE_TEST_NAME_PHONE_OTP_GRIEVANCE_DOCUMENT_PROMPT_POLICY"
TICKET = PRIVATE + "_ticket"
POLICY = PRIVATE + "_policy"
STAGES = (1, 2, 3, 4, 5, 6)


@contextmanager
def transaction(path, write=False):
    db = sqlite3.connect(path)
    db.row_factory = sqlite3.Row
    try:
        db.execute("BEGIN IMMEDIATE" if write else "BEGIN")
        yield db
        db.commit()
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


def load_file(name, relative_path):
    spec = importlib.util.spec_from_file_location(name, ROOT / relative_path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def service_result(status, *, evidence=None, candidates=None, policy=POLICY):
    return types.SimpleNamespace(
        run=types.SimpleNamespace(
            status=status, run_id=PRIVATE + "_service", policy_run_id=policy
        ),
        evidence=[] if evidence is None else evidence,
        candidates=[] if candidates is None else candidates,
    )


def build_modules():
    services = types.ModuleType("backend.services")
    for service in ("grievances", "datasets", "memory", "duplicates", "predictive", "actions"):
        setattr(services, service, Mock())
    services.datasets.DatasetError = type("DatasetError", (Exception,), {})
    core = types.ModuleType("backend.core")
    core.input_guard = input_guard
    database = types.ModuleType("backend.core.database")
    database.transaction = transaction
    schema = types.ModuleType("backend.schemas.action")
    schema.ActionRequest = types.SimpleNamespace
    modules = {
        "backend": types.ModuleType("backend"),
        "backend.core": core,
        "backend.core.database": database,
        "backend.schemas": types.ModuleType("backend.schemas"),
        "backend.schemas.action": schema,
        "backend.services": services,
    }
    with patch.dict(sys.modules, modules):
        orchestrator = load_file("test_jansetu_orchestrator", "backend/workflows/orchestrator.py")
        exporter = load_file("test_jansetu_langfuse", "backend/observability/langfuse.py")
    return orchestrator, exporter, services


def spans(payload):
    return payload["resourceSpans"][0]["scopeSpans"][0]["spans"]


def attributes(span):
    return {entry["key"]: entry["value"]["stringValue"] for entry in span["attributes"]}


def io(span, direction):
    return json.loads(attributes(span)["langfuse.observation." + direction])


class AgentIOTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path = str(Path(self.temp.name) / "test.sqlite")
        with transaction(self.path, write=True) as db:
            db.execute("""
                CREATE TABLE workflow_runs (
                    id TEXT PRIMARY KEY,
                    ticket TEXT,
                    state TEXT,
                    queued_at REAL,
                    updated_at REAL,
                    payload TEXT,
                    export_state TEXT DEFAULT 'not_sent'
                )
            """)
        self.o, self.l, self.s = build_modules()
        self.s.grievances.get.return_value = {"status": "Awaiting review", "text": PRIVATE}
        self.s.datasets.load_datasets.return_value = {"test": True}
        self.s.memory._policy_snapshot.return_value = (types.SimpleNamespace(run_id=POLICY), PRIVATE)
        self.s.memory._eligible.return_value = True
        self.s.memory.run.return_value = service_result("success", evidence=[PRIVATE])
        self.s.memory.run.return_value.run.search_engine = "FAISS IndexFlatIP"
        self.s.duplicates.scan.return_value = service_result("no_match")
        self.s.duplicates.scan.return_value.run.compared = 4
        self.s.predictive.predict_ticket.return_value = service_result("predicted")
        self.s.predictive.predict_ticket.return_value.run.alert_band = "high_risk"
        self.s.actions.state.return_value = types.SimpleNamespace(representative_id=None)
        self.s.actions.execute.return_value = types.SimpleNamespace(
            runs=[types.SimpleNamespace(status="success", run_id=PRIVATE + "_action")],
            state=types.SimpleNamespace(
                ticket_status="Awaiting confirmation",
                order=types.SimpleNamespace(state="completed", department_name=PRIVATE),
                shared_order=None,
            ),
        )

    def execute(self, mock=False):
        self.o.enqueue(self.path, TICKET, execute_mock=mock, source=PRIVATE)
        return self.o.process_next(self.path)

    def assert_workflow(self, run, expected):
        self.assertEqual(tuple(s["agent"] for s in run["steps"]), STAGES)
        self.assertEqual([s["status"] for s in run["steps"]], expected)
        exported = self.l.payload(run)
        self.assertNotIn(PRIVATE, json.dumps(exported))
        observations = spans(exported)
        self.assertEqual(len(observations), 7)
        root = observations[0]
        self.assertEqual(attributes(root)["langfuse.observation.type"], "span")
        self.assertEqual(io(root, "output")["status"], run["state"])
        self.assertEqual(len({s["spanId"] for s in observations}), 7)
        for n, child in enumerate(observations[1:], 1):
            self.assertEqual(child["traceId"], root["traceId"])
            self.assertEqual(child["parentSpanId"], root["spanId"])
            self.assertEqual(attributes(child)["langfuse.observation.type"], "agent")
            self.assertEqual(io(child, "output")["status"], expected[n - 1])
            self.assertNotIn("summary_status", io(child, "output"))
            self.assertIn("processing", io(child, "input"))
            self.assertGreaterEqual(int(child["endTimeUnixNano"]), int(child["startTimeUnixNano"]))
        return observations

    def test_advisory_waiting(self):
        run = self.execute()
        obs = self.assert_workflow(run, ["complete"] * 5 + ["waiting"])
        self.assertEqual(run["state"], "completed")
        self.assertFalse(io(obs[1], "output")["new_llm_call"])
        self.assertTrue(io(obs[2], "output")["routine_processing_permitted"])
        self.assertEqual(io(obs[3], "output")["evidence_count"], 1)
        self.assertEqual(io(obs[3], "output")["search_engine"], "FAISS IndexFlatIP")
        self.assertFalse(io(obs[3], "input")["generate_brief_requested"])
        self.assertEqual(io(obs[4], "output")["candidate_count"], 0)
        self.assertEqual(io(obs[4], "output")["records_compared"], 4)
        self.assertEqual(io(obs[5], "output")["prediction_mode"], "predicted")
        self.assertEqual(io(obs[5], "output")["sla_alert_band"], "high_risk")
        self.assertEqual(io(obs[6], "output")["reason"], "officer_authorization_required")
        self.assertFalse(io(obs[6], "output")["mock_execution_attempted"])
        self.s.actions.execute.assert_not_called()

    def test_policy_blocked_and_skipped(self):
        self.s.memory._eligible.return_value = False
        run = self.execute(True)
        obs = self.assert_workflow(run, ["complete", "blocked"] + ["skipped"] * 4)
        self.assertEqual(run["state"], "review")
        for child in obs[3:]:
            self.assertEqual(io(child, "input")["processing"], "not_run")
            self.assertEqual(io(child, "output")["reason"], "policy_review_required")
        self.s.memory.run.assert_not_called()
        self.s.actions.execute.assert_not_called()

    def test_dataset_unavailable(self):
        self.s.datasets.load_datasets.side_effect = self.s.datasets.DatasetError(PRIVATE)
        obs = self.assert_workflow(self.execute(True), ["complete", "blocked"] + ["skipped"] * 4)
        self.assertFalse(io(obs[2], "output")["policy_dataset_available"])
        self.s.actions.execute.assert_not_called()

    def test_inactive_ticket(self):
        self.s.grievances.get.return_value = {"status": "Closed"}
        obs = self.assert_workflow(self.execute(True), ["complete"] * 2 + ["skipped"] * 4)
        self.assertEqual(io(obs[3], "output")["reason"], "ticket_not_awaiting_action")
        self.s.actions.execute.assert_not_called()

    def test_deadline_only_and_no_match(self):
        self.s.memory.run.return_value = service_result("no_match")
        self.s.predictive.predict_ticket.return_value = service_result("deadline_only")
        obs = self.assert_workflow(self.execute(), ["complete"] * 5 + ["waiting"])
        self.assertEqual(io(obs[3], "output")["retrieval_result"], "no_match")
        self.assertEqual(io(obs[3], "output")["evidence_count"], 0)
        self.assertTrue(io(obs[5], "output")["deadline_evaluated"])
        self.assertFalse(io(obs[5], "output")["ml_prediction_available"])

    def test_duplicate_review(self):
        self.s.duplicates.scan.return_value = service_result("matches", candidates=[PRIVATE, PRIVATE])
        obs = self.assert_workflow(self.execute(True), ["complete"] * 3 + ["review", "complete", "blocked"])
        self.assertEqual(io(obs[4], "output")["candidate_count"], 2)
        self.assertEqual(io(obs[6], "output")["reason"], "duplicate_review_required")
        self.s.actions.execute.assert_not_called()

    def test_service_failures(self):
        self.s.memory.run.return_value = service_result("error", evidence=[PRIVATE])
        self.s.duplicates.scan.return_value = service_result("blocked", candidates=[PRIVATE])
        self.s.predictive.predict_ticket.return_value = service_result("error")
        obs = self.assert_workflow(self.execute(True), ["complete", "complete", "error", "blocked", "blocked", "blocked"])
        self.assertEqual(io(obs[3], "output")["retrieval_result"], "error")
        self.assertNotIn("evidence_count", io(obs[3], "output"))
        self.assertNotIn("candidate_count", io(obs[4], "output"))
        self.assertEqual(io(obs[5], "output")["prediction_mode"], "unavailable")
        self.assertEqual(io(obs[6], "output")["reason"], "required_analysis_incomplete")
        self.assertEqual(obs[3]["status"]["code"], 2)
        self.s.actions.execute.assert_not_called()

    def test_policy_changed(self):
        self.s.predictive.predict_ticket.return_value = service_result("predicted", policy=PRIVATE + "_changed")
        obs = self.assert_workflow(self.execute(True), ["complete"] * 5 + ["blocked"])
        self.assertFalse(io(obs[6], "input")["policy_snapshot_consistent"])
        self.assertEqual(io(obs[6], "output")["reason"], "policy_changed")
        self.s.actions.execute.assert_not_called()

    def test_mock_success(self):
        run = self.execute(True)
        obs = self.assert_workflow(run, ["complete"] * 6)
        self.assertEqual(run["state"], "completed")
        self.assertEqual(io(obs[6], "input")["mock_action_mode"], "automate")
        self.assertTrue(io(obs[6], "output")["mock_execution_attempted"])
        self.assertTrue(io(obs[6], "output")["citizen_confirmation_required"])
        self.assertEqual(io(obs[6], "output")["mock_work_order_state"], "completed")
        request = self.s.actions.execute.call_args.args[2]
        self.assertTrue(request.confirm)
        self.assertFalse(request.duplicate_reviewed_as_separate)
        self.assertEqual(self.s.actions.execute.call_args.kwargs["expected_policy_run_id"], POLICY)

    def test_shared_action_and_gate_block(self):
        self.s.actions.state.return_value = types.SimpleNamespace(representative_id=PRIVATE + "_other")
        self.s.actions.execute.return_value = types.SimpleNamespace(
            runs=[types.SimpleNamespace(status="blocked", run_id=PRIVATE)]
        )
        obs = self.assert_workflow(self.execute(True), ["complete"] * 5 + ["blocked"])
        self.assertEqual(io(obs[6], "input")["mock_action_mode"], "apply_shared")
        self.assertTrue(io(obs[6], "output")["execution_gate_blocked"])
        self.assertNotIn("citizen_confirmation_required", io(obs[6], "output"))

    def test_unexpected_error_at_each_agent(self):
        methods = [
            self.s.grievances.get, self.s.memory._policy_snapshot, self.s.memory.run,
            self.s.duplicates.scan, self.s.predictive.predict_ticket, self.s.actions.execute,
        ]
        for number, method in enumerate(methods, 1):
            with self.subTest(agent=number):
                self.o.enqueue(self.path, TICKET, execute_mock=True)
                method.side_effect = RuntimeError(PRIVATE)
                try:
                    run = self.o.process_next(self.path)
                finally:
                    method.side_effect = None
                expected = ["complete"] * (number - 1) + ["error"] + ["skipped"] * (6 - number)
                obs = self.assert_workflow(run, expected)
                self.assertEqual(run["state"], "error")
                self.assertEqual(io(obs[number], "output")["reason"], "workflow_error")
                if number == 6:
                    self.assertTrue(io(obs[number], "output")["mock_execution_attempted"])

    def test_interrupted_recovery_never_executes(self):
        self.o.enqueue(self.path, TICKET, execute_mock=True)
        run = self.o._claim(self.path)
        self.o._step(run, 1, "complete", PRIVATE,
                     input_summary={"source_kind": "persisted_complaint"},
                     output_summary={"persisted_complaint_found": True})
        self.o._progress(self.path, run)
        with transaction(self.path, write=True) as db:
            db.execute("UPDATE workflow_runs SET updated_at=?", (time.time() - 1900,))
        self.assertIsNone(self.o.process_next(self.path))
        recovered = self.o.latest(self.path, TICKET)
        obs = self.assert_workflow(recovered, ["complete", "interrupted"] + ["skipped"] * 4)
        self.assertEqual(recovered["state"], "interrupted")
        self.assertEqual(io(obs[2], "input")["processing"], "unknown")
        self.assertEqual(io(obs[2], "output")["reason"], "worker_interrupted")
        self.s.actions.execute.assert_not_called()

    def test_legacy_and_malicious_fields(self):
        run = self.execute(True)
        bad_run = copy.deepcopy(run)
        step = bad_run["steps"][2]
        step["name"] = PRIVATE
        step["detail"] = PRIVATE
        step["refs"] = [PRIVATE]
        step["input_summary"].update({
            "phone": PRIVATE,
            "retrieval_mode": PRIVATE,
            "policy_permitted": "True",
        })
        step["output_summary"].update({
            "response": {"citizen": PRIVATE},
            "evidence_count": PRIVATE,
            "retrieval_result": PRIVATE,
            "reason": PRIVATE,
            "status": PRIVATE,
        })
        bad_run["steps"][3].pop("input_summary")
        bad_run["steps"][3].pop("output_summary")
        exported = self.l.payload(bad_run)
        self.assertNotIn(PRIVATE, json.dumps(exported))
        obs = spans(exported)
        self.assertEqual(io(obs[3], "output")["status"], "complete")
        self.assertNotIn("evidence_count", io(obs[3], "output"))
        self.assertNotIn("retrieval_mode", io(obs[3], "input"))
        self.assertNotIn("policy_permitted", io(obs[3], "input"))
        self.assertEqual(io(obs[4], "input")["summary_status"], "not_recorded")
        self.assertEqual(io(obs[4], "output")["summary_status"], "not_recorded")
        self.assertEqual(obs[3]["name"], "Agent 03 · Case memory")

    def test_validation_rejects_invalid_identifiers(self):
        run = self.execute()
        bad_run = copy.deepcopy(run)
        bad_run["trace_id"] = PRIVATE
        with self.assertRaises(ValueError):
            self.l.payload(bad_run)
        bad_run = copy.deepcopy(run)
        bad_run["steps"][0]["started_ns"] = PRIVATE
        with self.assertRaises(ValueError):
            self.l.payload(bad_run)
        bad_run = copy.deepcopy(run)
        bad_run["steps"].append(bad_run["steps"][0])
        with self.assertRaises(ValueError):
            self.l.payload(bad_run)

    def test_export_next_uses_existing_otlp_endpoint_and_marks_sent(self):
        run = self.execute()
        response = Mock(content=b"{}", **{"json.return_value": {}})
        with patch.object(self.l, "config", return_value=("https://example.invalid", "test-key", "test-project")), \
             patch.object(self.l.httpx, "post", return_value=response) as post:
            self.assertTrue(self.l.export_next(self.path))
            self.assertEqual(post.call_args.args[0], "https://example.invalid/api/public/otel/v1/traces")
            kwargs = post.call_args.kwargs
            self.assertEqual(kwargs["headers"]["x-langfuse-ingestion-version"], "4")
            self.assertEqual(len(spans(kwargs["json"])), 7)
            self.assertNotIn(PRIVATE, json.dumps(kwargs["json"]))
        self.assertEqual(self.o.latest(self.path, TICKET)["export_state"], "sent")
        self.assertEqual(self.o.latest(self.path, TICKET)["trace_id"], run["trace_id"])

    def test_export_disabled_never_posts(self):
        self.execute()
        with patch.object(self.l, "config", return_value=None), \
             patch.object(self.l.httpx, "post") as post:
            self.assertFalse(self.l.export_next(self.path))
            post.assert_not_called()
        self.assertEqual(self.o.latest(self.path, TICKET)["export_state"], "not_sent")

    def test_partial_rejection_marks_failed(self):
        self.execute()
        response = Mock(content=b"{}", **{"json.return_value": {
            "partialSuccess": {"rejectedSpans": "1", "errorMessage": PRIVATE}
        }})
        with patch.object(self.l, "config", return_value=("https://example.invalid", "test-key", "test-project")), \
             patch.object(self.l.httpx, "post", return_value=response), \
             self.assertLogs("jansetu.langfuse", level="WARNING") as logs:
            self.assertFalse(self.l.export_next(self.path))
        self.assertNotIn(PRIVATE, " ".join(logs.output))
        self.assertEqual(self.o.latest(self.path, TICKET)["export_state"], "failed")


if __name__ == "__main__":
    unittest.main()
